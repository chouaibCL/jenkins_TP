# Student-roster import service.
#
# build_student_plan(parsed, params)   → preview report (no DB writes)
# apply_student_plan(plan, run, force) → commit inside one transaction
#
# Identity model:
#   Synthetic key = (level, specialty, normalised_nom, normalised_prenom,
#                    annee_bac). The username is derived from this key,
#                    of the form "<nom>.<prenom>.<annee_bac>" (slugified).
#
# Re-import policy:
#   - Students present in the upload that already exist (same key) →
#     reactivated and section/group updated.
#   - Students present in the DB for the same (level, specialty) but
#     missing from the upload → soft-deactivated (is_active=False on
#     CustomUser). Their attendance history is preserved.
#   - Force flag is irrelevant here (no destructive op).

from __future__ import annotations

import re
from typing import Any

from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.academics.models import Group, Level, Section, Specialty
from apps.accounts.models import CustomUser, Department, Role, StudentProfile

from ..parsers.students_xlsx import ParsedRoster
from .common import (
    normalise_group_label,
    slugify_username,
)


def build_student_plan(parsed: ParsedRoster, params: dict[str, Any]) -> dict[str, Any]:
    """
    ``params`` keys:
      department_id  — int, required.
      level_id       — int, required.
      specialty_id   — int or null. Required iff the level has specialties.
      year_of_study  — int, default 1.
    """
    department_id = params.get("department_id")
    level_id      = params.get("level_id")
    specialty_id  = params.get("specialty_id") or None
    year_of_study = int(params.get("year_of_study") or 1)

    if not department_id:
        raise ValidationError({"department_id": "Required."})
    if not level_id:
        raise ValidationError({"level_id": "Required."})
    department = Department.objects.filter(pk=department_id).first()
    if department is None:
        raise ValidationError({"department_id": f"Unknown department {department_id}."})
    level = Level.objects.filter(pk=level_id).first()
    if level is None:
        raise ValidationError({"level_id": f"Unknown level {level_id}."})
    if level.has_specialties and not specialty_id:
        raise ValidationError({"specialty_id": "This level requires a specialty."})
    if not level.has_specialties and specialty_id:
        raise ValidationError({"specialty_id": "This level has no specialties — leave blank."})
    specialty = (
        Specialty.objects.filter(pk=specialty_id).first()
        if specialty_id else None
    )
    if specialty_id and specialty is None:
        raise ValidationError({"specialty_id": f"Unknown specialty {specialty_id}."})

    # Match strategy: the username is a deterministic slug of
    # (nom, prenom, annee_bac), so two students from different uploads
    # with the same identity collide on the same username. We compare on
    # the *base* username (before any "-2" / "-3" disambiguation suffix
    # added on collision); this lets us catch returning students even
    # when their original record was created under a different scope.
    existing_qs = (
        StudentProfile.objects
        .filter(level_id=level_id, specialty_id=specialty_id)
        .select_related("user")
    )
    existing_by_base_username: dict[str, dict] = {}
    for sp in existing_qs:
        u = sp.user
        # Strip any numeric collision suffix to recover the base.
        base = re.sub(r"\d+$", "", u.username) or u.username
        existing_by_base_username[base] = {
            "profile_id": sp.id,
            "user_id":    u.id,
            "is_active":  u.is_active,
            "username":   u.username,
        }

    creates: list[dict] = []
    updates: list[dict] = []
    duplicates: list[dict] = []
    sections_needed: set[str] = set()
    groups_needed: set[tuple[str, str]] = set()
    bases_seen: set[str] = set()

    for s in parsed.students:
        base_username = slugify_username(s.nom, s.prenom, s.annee_bac)
        if base_username in bases_seen:
            duplicates.append({
                "row": s.row_number,
                "reason": f"duplicate within file: {s.nom} {s.prenom} {s.annee_bac}",
            })
            continue
        bases_seen.add(base_username)

        group_label   = normalise_group_label(s.groupe_label)
        # Derive section from group number — ignore the section column in
        # the spreadsheet (students may all be listed as "Section 01" even
        # when they span two sections).
        # Groups 1-7  → Section 1
        # Groups 8-14 → Section 2
        _m = re.search(r'\d+', group_label)
        _gnum = int(_m.group()) if _m else 0
        section_label = "Section 2" if _gnum >= 8 else "Section 1"
        sections_needed.add(section_label)
        groups_needed.add((section_label, group_label))

        record = {
            "row":         s.row_number,
            "nom":         s.nom,
            "prenom":      s.prenom,
            "annee_bac":   s.annee_bac,
            "section":     section_label,
            "group":       group_label,
            "username":    base_username,
        }
        existing = existing_by_base_username.get(base_username)
        if existing:
            record["existing_user_id"] = existing["user_id"]
            updates.append(record)
        else:
            creates.append(record)

    # Soft-deactivate set: existing students whose base-username wasn't
    # seen in this upload.
    deactivate = []
    for base, info in existing_by_base_username.items():
        if base not in bases_seen and info["is_active"]:
            deactivate.append(info)

    return {
        "kind": "STUDENT_ROSTER",
        "params": {
            "department_id": department_id,
            "department_name": department.name,
            "level_id":      level_id,
            "level_code":    level.code,
            "specialty_id":  specialty_id,
            "specialty_name": specialty.name if specialty else None,
            "year_of_study": year_of_study,
            "offre_de_formation": parsed.offre_de_formation,
            "semester_label":     parsed.semester_label,
            "academic_year":      parsed.academic_year,
        },
        "counts": {
            "create":     len(creates),
            "update":     len(updates),
            "deactivate": len(deactivate),
            "duplicates": len(duplicates),
            "sections":   len(sections_needed),
            "groups":     len(groups_needed),
        },
        "creates":    creates,
        "updates":    updates,
        "deactivate": deactivate,
        "duplicates": duplicates,
        "sections":   sorted(sections_needed),
        "groups":     sorted([{"section": s, "group": g} for (s, g) in groups_needed],
                              key=lambda x: (x["section"], x["group"])),
        "parser_warnings": parsed.parser_warnings,
    }


@transaction.atomic
def apply_student_plan(plan: dict[str, Any], run, force: bool = False) -> dict[str, Any]:
    p = plan["params"]
    department = Department.objects.get(pk=p["department_id"])
    level      = Level.objects.get(pk=p["level_id"])
    specialty  = Specialty.objects.get(pk=p["specialty_id"]) if p["specialty_id"] else None
    year_of_study = p["year_of_study"]

    # --- Sections ---
    section_id_by_label: dict[str, int] = {}
    for label in plan["sections"]:
        if specialty is not None:
            section, _ = Section.objects.get_or_create(
                level=level, specialty=specialty, name=label,
                defaults={"capacity": 40},
            )
        else:
            section, _ = Section.objects.get_or_create(
                level=level, name=label,
                defaults={"capacity": 40},
            )
        section_id_by_label[label] = section.id

    # --- Groups ---
    group_id_by_pair: dict[tuple[str, str], int] = {}
    for entry in plan["groups"]:
        sec_id = section_id_by_label[entry["section"]]
        grp, _ = Group.objects.get_or_create(section_id=sec_id, name=entry["group"])
        group_id_by_pair[(entry["section"], entry["group"])] = grp.id

    # --- Updates (existing users) ---
    updated_count = 0
    for u in plan["updates"]:
        user = CustomUser.objects.get(pk=u["existing_user_id"])
        user.is_active = True
        user.last_name = u["nom"]
        user.first_name = u["prenom"]
        user.save(update_fields=["is_active", "last_name", "first_name"])
        sp, _ = StudentProfile.objects.get_or_create(
            user=user,
            defaults={"department": department, "level": level, "specialty": specialty,
                      "year_of_study": year_of_study},
        )
        sp.department = department
        sp.level      = level
        sp.specialty  = specialty
        sp.section_id = section_id_by_label.get(u["section"])
        sp.group_id   = group_id_by_pair.get((u["section"], u["group"]))
        sp.year_of_study = year_of_study
        sp.full_clean()
        sp.save()
        updated_count += 1

    # --- Creates ---
    created_count = 0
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
            role=Role.STUDENT,
            is_active=False,        # students don't log in this round
            password=make_password(None),
        )
        sp = StudentProfile(
            user=user,
            department=department,
            level=level,
            specialty=specialty,
            section_id=section_id_by_label.get(c["section"]),
            group_id=group_id_by_pair.get((c["section"], c["group"])),
            year_of_study=year_of_study,
        )
        sp.full_clean()
        sp.save()
        created_count += 1

    # --- Soft-deactivate ---
    deact_count = 0
    for d in plan["deactivate"]:
        CustomUser.objects.filter(pk=d["user_id"]).update(is_active=False)
        deact_count += 1

    run.committed_at = timezone.now()
    run.status = "COMMITTED"
    run.save(update_fields=["committed_at", "status"])

    return {
        "created":     created_count,
        "updated":     updated_count,
        "deactivated": deact_count,
    }
