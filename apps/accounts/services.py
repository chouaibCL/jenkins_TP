# accounts/services.py
#
# Handles everything related to users and departments as data.
# No HTTP context (request/response) ever enters here.
# Callers extract request.user before calling these functions.

from __future__ import annotations

from typing import Optional

from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, QuerySet

from .models import (
    CustomUser,
    Department,
    Role,
    StudentProfile,
    TeacherProfile,
)


# ---------------------------------------------------------------------------
# User CRUD
# ---------------------------------------------------------------------------

@transaction.atomic
def create_user(
    *,
    username: str,
    email: str,
    password: str,
    first_name: str = "",
    last_name: str = "",
    role: str = Role.STUDENT,
    department: Optional[Department] = None,
    extra_profile_data: Optional[dict] = None,
) -> CustomUser:
    extra_profile_data = extra_profile_data or {}

    if CustomUser.objects.filter(email=email).exists():
        raise ValidationError({"email": "A user with this email already exists."})

    if role in {Role.STUDENT, Role.TEACHER} and not department:
        raise ValidationError({"department": "This role requires a department."})

    user = CustomUser(
        username=username,
        email=email,
        first_name=first_name,
        last_name=last_name,
        role=role,
        is_active=True,
    )
    user.set_password(password)
    user.full_clean()
    user.save()

    _create_profile(user=user, department=department, extra=extra_profile_data)
    return user


@transaction.atomic
def update_user(
    user: CustomUser,
    *,
    first_name: Optional[str] = None,
    last_name: Optional[str] = None,
    email: Optional[str] = None,
    role: Optional[str] = None,
    password: Optional[str] = None,
    department: Optional[Department] = None,
    extra_profile_data: Optional[dict] = None,
) -> CustomUser:
    extra_profile_data = extra_profile_data or {}

    role_changed = role is not None and role != user.role

    if first_name is not None:
        user.first_name = first_name
    if last_name is not None:
        user.last_name = last_name
    if email is not None and email != user.email:
        if CustomUser.objects.filter(email=email).exclude(pk=user.pk).exists():
            raise ValidationError({"email": "This email is already in use."})
        user.email = email
        user.username = email
    if role_changed:
        _delete_existing_profiles(user)
        user.role = role
    if password:
        user.set_password(password)

    user.full_clean()
    user.save()

    if department is not None or role_changed:
        _update_profile(
            user=user,
            department=department,
            extra=extra_profile_data,
        )

    return user


@transaction.atomic
def deactivate_user(user: CustomUser) -> CustomUser:
    user.is_active = False
    user.save(update_fields=["is_active"])
    return user


# ---------------------------------------------------------------------------
# Department head assignment
# ---------------------------------------------------------------------------

@transaction.atomic
def assign_department_head(department: Department, new_head: CustomUser) -> Department:
    if new_head.role != Role.DEPT_HEAD:
        raise ValidationError(
            {"head": f"User {new_head} does not have the DEPT_HEAD role."}
        )
    department.head = new_head
    department.full_clean()
    department.save(update_fields=["head", "updated_at"])
    return department


# ---------------------------------------------------------------------------
# User list queries
# ---------------------------------------------------------------------------

def get_paginated_users(
    *,
    role: Optional[str] = None,
    department: Optional[Department] = None,
    is_active: Optional[bool] = None,
    search: Optional[str] = None,
    page: int = 1,
    per_page: int = 10,
) -> dict:
    qs: QuerySet = CustomUser.objects.order_by("-date_joined")

    if role:
        qs = qs.filter(role=role)
    else:
        # Employees are managed in the dedicated Employees section — never
        # show them in the general Users list unless explicitly requested.
        qs = qs.exclude(role="EMPLOYEE")
    if department:
        qs = qs.filter(
            Q(student_profile__department=department)
            | Q(teacher_profile__department=department)
            | Q(headed_department=department)
        ).distinct()
    if is_active is not None:
        qs = qs.filter(is_active=is_active)
    if search:
        qs = qs.filter(
            Q(first_name__icontains=search)
            | Q(last_name__icontains=search)
            | Q(email__icontains=search)
            | Q(username__icontains=search)
        )

    paginator = Paginator(qs, per_page)
    page_obj = paginator.get_page(page)

    return {
        "users": list(page_obj.object_list),
        "total": paginator.count,
        "total_pages": paginator.num_pages,
        "current_page": page_obj.number,
        "has_next": page_obj.has_next(),
        "has_previous": page_obj.has_previous(),
    }


# ---------------------------------------------------------------------------
# Bulk user import
# ---------------------------------------------------------------------------

def bulk_create_users(rows: list[dict]) -> dict:
    created = updated = skipped = 0
    errors: list[dict] = []

    for idx, row in enumerate(rows, start=2):
        try:
            with transaction.atomic():
                email = (row.get("email") or "").strip()
                if not email:
                    errors.append({"row": idx, "col": "email", "msg": "Email is required."})
                    continue

                password = row.get("password", "")
                if not password:
                    errors.append({"row": idx, "col": "password", "msg": "Password is required."})
                    continue

                role = (row.get("role") or "").upper()
                if role not in Role.values:
                    errors.append({"row": idx, "col": "role", "msg": f"Invalid role: {role}."})
                    continue

                department_name = (row.get("department_name") or "").strip()
                if not department_name:
                    errors.append({"row": idx, "col": "department_name", "msg": "Department name is required."})
                    continue

                department, _ = Department.objects.get_or_create(name=department_name)

                if role in {Role.STUDENT, Role.TEACHER} and not department:
                    raise ValidationError({"department": "This role requires a department."})

                username = email
                if CustomUser.objects.filter(username=username).exclude(email=email).exists():
                    username = f"{email.split('@')[0]}_{idx}"

                user, was_created = CustomUser.objects.update_or_create(
                    email=email,
                    defaults={
                        "username": username,
                        "first_name": row.get("first_name", ""),
                        "last_name": row.get("last_name", ""),
                        "role": role,
                        "is_active": True,
                    },
                )
                user.set_password(password)
                user.save(update_fields=["password"])

                _create_profile(user=user, department=department, extra={})

                if was_created:
                    created += 1
                else:
                    updated += 1

        except (ValidationError, Exception) as exc:
            errors.append({"row": idx, "col": "general", "msg": str(exc)})
            skipped += 1

    return {"created": created, "updated": updated, "skipped": skipped, "errors": errors}


# ---------------------------------------------------------------------------
# Department CRUD
# ---------------------------------------------------------------------------

@transaction.atomic
def create_department(*, name: str, head: Optional[CustomUser] = None) -> Department:
    if Department.objects.filter(name=name).exists():
        raise ValidationError({"name": "A department with this name already exists."})
    department = Department(name=name, head=head)
    department.full_clean()
    department.save()
    return department


@transaction.atomic
def update_department(
    department: Department,
    *,
    name: Optional[str] = None,
    head: Optional[CustomUser] = None,
    clear_head: bool = False,
) -> Department:
    if name:
        if Department.objects.filter(name=name).exclude(pk=department.pk).exists():
            raise ValidationError({"name": "A department with this name already exists."})
        department.name = name
    if clear_head:
        department.head = None
    elif head is not None:
        department.head = head
    department.full_clean()
    department.save()
    return department


@transaction.atomic
def delete_department(department: Department) -> None:
    students_count = department.students.count()
    teachers_count = department.teachers.count()

    courses_count = 0
    if hasattr(department, "courses"):
        courses_count = department.courses.count()

    if students_count or teachers_count or courses_count:
        raise ValidationError(
            f"Cannot delete '{department.name}': "
            f"{students_count} student(s), {teachers_count} teacher(s), "
            f"{courses_count} course(s) still attached."
        )
    department.delete()


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _delete_existing_profiles(user: CustomUser) -> None:
    StudentProfile.objects.filter(user=user).delete()
    TeacherProfile.objects.filter(user=user).delete()
    # EmployeeProfile lives in a separate app — import lazily to avoid circular deps
    try:
        from apps.employees.models import EmployeeProfile
        EmployeeProfile.objects.filter(user=user).delete()
    except ImportError:
        pass


def _create_profile(
    *,
    user: CustomUser,
    department: Optional[Department],
    extra: dict,
) -> None:
    # Department is required for student/teacher; optional for others
    if user.role in {Role.STUDENT, Role.TEACHER} and not department:
        raise ValidationError("Department is required for this role.")

    if user.role == Role.STUDENT:
        StudentProfile.objects.update_or_create(
            user=user,
            defaults={
                "department": department,
                "year_of_study": extra.get("year_of_study", 1),
                **{
                    k: v
                    for k, v in extra.items()
                    if k not in ("year_of_study",) and k in ("level", "specialty")
                },
            },
        )
    elif user.role == Role.TEACHER:
        TeacherProfile.objects.update_or_create(
            user=user,
            defaults={
                "department": department,
                "speciality": extra.get("speciality", ""),
            },
        )
    elif user.role == Role.DEPT_HEAD and department:
        if department.head != user:
            department.head = user
            department.save(update_fields=["head", "updated_at"])
    elif user.role == Role.EMPLOYEE:
        # Create/update EmployeeProfile with optional extra fields
        try:
            from apps.employees.models import EmployeeProfile
            from decimal import Decimal
            defaults = {
                "job_title":      extra.get("job_title", ""),
                "is_guard":       bool(extra.get("is_guard", False)),
            }
            salary_raw = extra.get("monthly_salary")
            if salary_raw is not None:
                try:
                    defaults["monthly_salary"] = Decimal(str(salary_raw))
                except Exception:
                    pass
            fingerprint_id = extra.get("fingerprint_id") or None
            if fingerprint_id:
                defaults["fingerprint_id"] = fingerprint_id
            EmployeeProfile.objects.update_or_create(user=user, defaults=defaults)
        except ImportError:
            pass  # employees app not installed — profile creation skipped


def _update_profile(
    *,
    user: CustomUser,
    department: Optional[Department],
    extra: dict,
) -> None:
    _create_profile(user=user, department=department, extra=extra)
