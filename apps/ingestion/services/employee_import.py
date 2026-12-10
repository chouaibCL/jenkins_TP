# Employee-roster import service.
#
# build_employee_plan(parsed, params)   → preview report (no DB writes)
# apply_employee_plan(plan, run, force) → commit inside one transaction
#
# Identity model:
#   Synthetic key = slugify(nom, prenom).
#   If a matricule is provided it takes precedence as the match key.
#   Username = "emp.<slugified_nom>.<slugified_prenom>" (or "emp.<matricule>"
#   if matricule is provided).
#
# Re-import policy (consistent with student import):
#   - Employees in the upload that already exist (same key) →
#     profile data updated, user reactivated.
#   - Employees absent from the current upload are NOT deactivated
#     (employees are not scoped to a semester/level, so the upload is
#     additive by design; deactivation is done manually via the UI).
#   - Force flag is unused here (kept for API symmetry).
#
# Duplicate handling:
#   Within-file duplicates (same key seen twice) → second occurrence skipped,
#   added to plan["duplicates"] with reason — identical to student import.

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import CustomUser, Role
from apps.employees.models import EmployeeProfile

from ..parsers.employees_xlsx import ParsedEmployeeRoster
from .common import slugify_username


# ---------------------------------------------------------------------------
# Identity helpers
# ---------------------------------------------------------------------------

def _employee_base_username(nom: str, prenom: str, matricule: str) -> str:
    """Return a deterministic base username for the employee."""
    if matricule:
        slug = re.sub(r"[^a-z0-9.\-]", "-", matricule.lower()).strip("-.")
        return f"emp.{slug}" if slug else slugify_username("emp", nom, prenom)
    return slugify_username("emp", nom, prenom)


def _parse_salary(raw: str) -> Decimal:
    """Parse a salary string to Decimal; return 0 on failure."""
    if not raw:
        return Decimal("0")
    # Strip non-numeric chars except dot/comma, normalise comma → dot
    cleaned = re.sub(r"[^\d.,]", "", raw).replace(",", ".")
    # If multiple dots, keep only the last (e.g. "1.200.000" → "1200.000" → "1200000")
    parts = cleaned.split(".")
    if len(parts) > 2:
        cleaned = "".join(parts[:-1]) + "." + parts[-1]
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return Decimal("0")


# ---------------------------------------------------------------------------
# Plan builder  (pure — no DB writes)
# ---------------------------------------------------------------------------

def build_employee_plan(parsed: ParsedEmployeeRoster, params: dict[str, Any]) -> dict[str, Any]:
    """
    Build a preview plan for the employee import.

    ``params`` is currently empty (no scope params needed for employees),
    but accepted for API symmetry with build_student_plan.

    Returns a dict with the same shape structure as the student plan so the
    preview.html template renders without modification.
    """
    # Load all existing EMPLOYEE users to check for matches
    existing_qs = (
        CustomUser.objects
        .filter(role=Role.EMPLOYEE)
        .select_related("employee_profile")
    )
    # Build two lookup dicts: by base_username and by matricule
    existing_by_username: dict[str, dict] = {}
    existing_by_matricule: dict[str, dict] = {}
    for u in existing_qs:
        prof = getattr(u, "employee_profile", None)
        fingerprint_id = (prof.fingerprint_id or "") if prof else ""
        job_title      = (prof.job_title      or "") if prof else ""
        base = re.sub(r"\d+$", "", u.username) or u.username
        info = {
            "user_id":       u.id,
            "username":      u.username,
            "is_active":     u.is_active,
            "job_title":     job_title,
            "fingerprint_id": fingerprint_id,
        }
        existing_by_username[base] = info
        if fingerprint_id:
            existing_by_matricule[fingerprint_id] = info

    creates: list[dict] = []
    updates: list[dict] = []
    duplicates: list[dict] = []
    bases_seen: set[str] = set()

    for emp in parsed.employees:
        base_username = _employee_base_username(emp.nom, emp.prenom, emp.matricule)

        if base_username in bases_seen:
            duplicates.append({
                "row":    emp.row_number,
                "reason": f"duplicate within file: {emp.nom} {emp.prenom}"
                           + (f" [{emp.matricule}]" if emp.matricule else ""),
            })
            continue
        bases_seen.add(base_username)

        salary_dec = _parse_salary(emp.monthly_salary)

        record = {
            "row":            emp.row_number,
            "nom":            emp.nom,
            "prenom":         emp.prenom,
            "job_title":      emp.job_title,
            "matricule":      emp.matricule,
            "is_guard":       emp.is_guard,
            "monthly_salary": str(salary_dec),
            "fingerprint_id": emp.fingerprint_id,
            "username":       base_username,
        }

        # Match: prefer matricule if provided, fall back to username slug
        existing = (
            existing_by_matricule.get(emp.matricule)
            if emp.matricule
            else None
        ) or existing_by_username.get(base_username)

        if existing:
            record["existing_user_id"] = existing["user_id"]
            updates.append(record)
        else:
            creates.append(record)

    return {
        "kind": "EMPLOYEE_ROSTER",
        "params": {},
        "counts": {
            "create":     len(creates),
            "update":     len(updates),
            "duplicates": len(duplicates),
        },
        "creates":    creates,
        "updates":    updates,
        "duplicates": duplicates,
        "parser_warnings": parsed.parser_warnings,
    }


# ---------------------------------------------------------------------------
# Apply plan  (DB writes — wrapped in transaction)
# ---------------------------------------------------------------------------

@transaction.atomic
def apply_employee_plan(plan: dict[str, Any], run, force: bool = False) -> dict[str, Any]:
    """
    Apply the employee plan to the database.

    Creates new CustomUser + EmployeeProfile rows for "creates".
    Updates existing users + profiles for "updates".
    """
    created_count = 0
    updated_count = 0

    # --- Updates ---
    for u in plan["updates"]:
        user = CustomUser.objects.get(pk=u["existing_user_id"])
        user.is_active  = True
        user.last_name  = u["nom"]
        user.first_name = u["prenom"]
        user.save(update_fields=["is_active", "last_name", "first_name"])

        profile_defaults = {
            "job_title":       u["job_title"],
            "is_guard":        u["is_guard"],
            "monthly_salary":  Decimal(u["monthly_salary"]),
        }
        # Only update fingerprint_id if non-empty (avoid clobbering an existing device enrolment)
        if u["fingerprint_id"]:
            profile_defaults["fingerprint_id"] = u["fingerprint_id"]

        EmployeeProfile.objects.update_or_create(
            user=user,
            defaults=profile_defaults,
        )
        updated_count += 1

    # --- Creates ---
    for c in plan["creates"]:
        username = c["username"]
        base, n = username, 2
        while CustomUser.objects.filter(username=username).exists():
            username = f"{base}{n}"
            n += 1

        user = CustomUser.objects.create(
            username=username,
            last_name=c["nom"],
            first_name=c["prenom"],
            role=Role.EMPLOYEE,
            is_active=True,
            password=make_password(None),  # unusable password — admin sets it later
        )

        fingerprint_id = c["fingerprint_id"] or None

        EmployeeProfile.objects.create(
            user=user,
            job_title=c["job_title"],
            is_guard=c["is_guard"],
            monthly_salary=Decimal(c["monthly_salary"]),
            fingerprint_id=fingerprint_id,
        )
        created_count += 1

    run.committed_at = timezone.now()
    run.status = "COMMITTED"
    run.save(update_fields=["committed_at", "status"])

    return {
        "created": created_count,
        "updated": updated_count,
    }
