# FET timetable import service.
#
# Two public entry points:
#   build_fet_plan(parsed, params)   → returns a dict-shaped plan (the
#                                       preview report). No DB writes.
#   apply_fet_plan(plan, run, force) → applies the plan inside a single
#                                       transaction. Re-imports are
#                                       blocked unless force=True when
#                                       attendance has been submitted in
#                                       the affected window.
#
# The plan structure is JSON-serialisable so it can be stored on
# ImportRun.summary_json and shown in the preview UI verbatim.

from __future__ import annotations

import datetime
from collections import defaultdict
from typing import Any, Optional

from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.academics.models import Course, Cycle, Level, Section, Group, Specialty, LEVEL_SEMESTER_MAP
from apps.accounts.models import CustomUser, Department, Role, TeacherProfile
from apps.attendance.models import AttendanceRecord
from apps.scheduling.models import Classroom, Session, SessionType, Timetable

from ..parsers.fet import FetActivity, FetPlacement, ParsedFet
from .common import (
    map_fet_year_name,
    slugify_username,
    strip_accents,
)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# The dean's office's six fixed séance slots (HH:MM).
SEANCE_SLOTS = {
    "08:00-09:30": (datetime.time(8, 0),  datetime.time(9, 30)),
    "09:45-11:15": (datetime.time(9, 45), datetime.time(11, 15)),
    "11:30-13:00": (datetime.time(11, 30), datetime.time(13, 0)),
    "13:00-14:30": (datetime.time(13, 0),  datetime.time(14, 30)),
    "14:45-16:15": (datetime.time(14, 45), datetime.time(16, 15)),
    "16:30-18:00": (datetime.time(16, 30), datetime.time(18, 0)),
}


# Some FET files omit groups or subgroups for certain years.
# This table overrides the section/group layout derived from the XML.
#
# Format:  fet_year_name → list of (section_name, group_count_in_section)
# The global group counter runs across all sections in order, so
# Section 1 gets Group 1..N and Section 2 gets Group N+1..M, matching
# the convention used by student_import.
SECTION_GROUP_OVERRIDES: dict[str, list[tuple[str, int]]] = {
    # ISIL has 1 group in XML but the real timetable has 1 section with
    # 2 groups (Group 1 and Group 2 both in Section 1).
    "3° Année Informatique ISIL": [("Section 1", 2)],
    # Master cohorts have 0 XML groups; each has exactly 1 group in Sec 1.
    "Master 1 SI":  [("Section 1", 1)],
    "Master 1 RSI": [("Section 1", 1)],
    "Master 1 SYM": [("Section 1", 1)],
    "Master 2 SI":  [("Section 1", 1)],
    "Master 2 SYM": [("Section 1", 1)],
    "Master 2 RSI": [("Section 1", 1)],
}

# Total group count per year, derived from SECTION_GROUP_OVERRIDES for
# quick comparison (used to detect when the XML already matches).
GROUP_COUNT_OVERRIDES: dict[str, int] = {
    year: sum(n for _, n in layout)
    for year, layout in SECTION_GROUP_OVERRIDES.items()
}

# FET activity-tag → SessionType normalisation map.
#
# The FET file uses many tag variants for the three session types.
# The parser maps the ones it knows; this table is the fallback for any
# tag the parser left as None. Keys are lowercased and stripped before
# lookup so new variants with different capitalisation are covered
# automatically.
ACTIVITY_TAG_MAP: dict[str, str] = {
    # Cours / Lecture variants
    "(c)":              "COURS",
    "(cours)":          "COURS",
    "cours":            "COURS",
    "cours à distance": "COURS",
    "cours_seminaire":  "COURS",
    "seminaire":        "COURS",
    # TD variants
    "(td)":             "TD",
    "td":               "TD",
    "td à distance":    "TD",
    "td a distance":    "TD",
    # TP variants
    "(tp)":             "TP",
    "tp":               "TP",
    "tp salle":         "TP",
    "tp à distance":    "TP",
    "tp a distance":    "TP",
    "tp m":             "TP",
}


# Map S1/S2 (academic year half) + level code → the absolute semester
# number used by Course.semester. Per academics.LEVEL_SEMESTER_MAP:
#   L1 → (1,2), L2 → (3,4), L3 → (5,6), M1 → (1,2), M2 → (3,4)
def _semester_for(level_code: str, half: str) -> Optional[int]:
    """``half`` is 'S1' (first sem of the year) or 'S2' (second)."""
    pair = LEVEL_SEMESTER_MAP.get(level_code)
    if not pair:
        return None
    return pair[0] if half == "S1" else pair[1]


# ---------------------------------------------------------------------------
# Plan builder (preview)
# ---------------------------------------------------------------------------

def build_fet_plan(parsed: ParsedFet, params: dict[str, Any]) -> dict[str, Any]:
    """
    Compute everything the commit step needs to know without touching the DB
    apart from read-only lookups against existing rows.

    ``params`` keys:
      department_id          — int, required.
      semester_half          — 'S1' or 'S2'.
      semester_start_date    — ISO date string (operator-entered Sunday).
      n_weeks                — int, default 14.
      holiday_weeks          — list[int] of 1-based week numbers to skip.
      year_overrides         — dict[fet_year_name → {level_code, specialty_name}]
                               for cohorts the auto-mapper got wrong.
    """
    # --- Validate params ---
    department_id = params.get("department_id")
    if not department_id:
        raise ValidationError({"department_id": "Department is required."})
    half = params.get("semester_half", "S1")
    if half not in ("S1", "S2"):
        raise ValidationError({"semester_half": "Must be 'S1' or 'S2'."})
    try:
        sem_start = datetime.date.fromisoformat(params["semester_start_date"])
    except (KeyError, TypeError, ValueError):
        raise ValidationError({"semester_start_date": "Required, ISO date (YYYY-MM-DD)."})
    n_weeks = int(params.get("n_weeks") or 14)
    if n_weeks < 1 or n_weeks > 30:
        raise ValidationError({"n_weeks": "Must be between 1 and 30."})
    holiday_weeks = set(int(w) for w in (params.get("holiday_weeks") or []))
    year_overrides = params.get("year_overrides") or {}

    department = Department.objects.filter(pk=department_id).first()
    if department is None:
        raise ValidationError({"department_id": f"Unknown department {department_id}."})

    # ---------- Teachers ----------
    teachers_plan = []
    teacher_existing_by_name: dict[str, int] = {}
    for t in parsed.teachers:
        existing = (
            CustomUser.objects
            .filter(role=Role.TEACHER, last_name=t.name)
            .values("id", "username")
            .first()
        )
        if existing:
            teacher_existing_by_name[t.name] = existing["id"]
            teachers_plan.append({"action": "match", "fet_name": t.name, "username": existing["username"], "user_id": existing["id"]})
        else:
            teachers_plan.append({"action": "create", "fet_name": t.name, "username": slugify_username(t.name, "fet")})

    # ---------- Rooms ----------
    rooms_plan = []
    room_existing_by_name: dict[str, int] = {}
    for r in parsed.rooms:
        existing = Classroom.objects.filter(name=r.name).values("id").first()
        if existing:
            room_existing_by_name[r.name] = existing["id"]
            rooms_plan.append({"action": "match", "name": r.name, "classroom_id": existing["id"]})
        else:
            rooms_plan.append({"action": "create", "name": r.name, "capacity": r.capacity, "building": r.building})

    # ---------- Cohorts (FET Year → Level/Specialty) ----------
    cohorts_plan = []
    # Map: fet_year_name → resolved {level_code, specialty_name}
    year_resolution: dict[str, dict] = {}
    for y in parsed.years:
        override = year_overrides.get(y.name) or {}
        if override:
            level_code = override.get("level_code")
            specialty_name = override.get("specialty_name")
        else:
            level_code, specialty_name = map_fet_year_name(y.name)
        if not level_code:
            cohorts_plan.append({"action": "unmapped", "fet_year": y.name, "reason": "Could not map to a Level."})
            continue
        year_resolution[y.name] = {"level_code": level_code, "specialty_name": specialty_name}
        cohorts_plan.append({
            "action": "resolved",
            "fet_year": y.name,
            "level_code": level_code,
            "specialty_name": specialty_name,
            "students": y.students,
        })

    # ---------- Activities → patterns ----------
    # Filter out unplaced or unmapped activities first; report skips.
    placed_acts: list[FetActivity] = []
    skipped_unplaced: list[dict] = []
    skipped_unmapped: list[dict] = []
    for act in parsed.activities:
        if act.session_type is None:
            # The parser did not recognise the tag — try the local fallback
            # map which covers all variants seen in Algerian FET exports
            # (e.g. "(C)", "(Cours)", "Cours \u00e0 distance", "TP Salle", ...).
            fallback = ACTIVITY_TAG_MAP.get(
                strip_accents(act.activity_tag or "").strip().lower()
            )
            if fallback:
                act.session_type = fallback
            else:
                skipped_unmapped.append({"activity_id": act.activity_id, "tag": act.activity_tag})
                continue
        place = parsed.placements.get(act.activity_id)
        if not place or place.weekday is None or not place.hour_label or not place.room_name:
            skipped_unplaced.append({
                "activity_id": act.activity_id,
                "subject": act.subject_name,
                "type": act.session_type,
                "reason": "missing day/hour/room",
            })
            continue
        if place.hour_label not in SEANCE_SLOTS:
            skipped_unplaced.append({
                "activity_id": act.activity_id,
                "subject": act.subject_name,
                "type": act.session_type,
                "reason": f"unknown hour slot '{place.hour_label}'",
            })
            continue
        placed_acts.append(act)

    # Identify the cohort each activity targets.
    # Activities point at one of: a Year name, a Group name, or a Subgroup name.
    #
    # Final mapping:
    #   FET Year     -> Level/Specialty -> Section 1 (always one section)
    #   FET Group    -> Group N inside Section 1
    #   FET Subgroup -> same Group N as its parent (subgroups are TP splits)
    #
    # Two XML shapes exist:
    #   Flat  : Year -> Group (no subgroups)  -- groups are the real groups
    #   Nested: Year -> Group -> Subgroup     -- subgroups are the real groups,
    #                                            top-level Groups are containers
    #
    # Build position index: fet_name -> "Group N"
    # Also build year_group_count: fet_year_name -> total number of DB groups,
    # applying GROUP_COUNT_OVERRIDES for years whose XML is incomplete.
    # group_to_group_label: subgroup/group FET name -> "Group N" (within its section)
    # group_to_section:     subgroup/group FET name -> section name (e.g. "Section 1")
    # year_section_structure: year_name -> list of (section_name, group_count_in_section)
    #   used by the GROUP_COUNT_OVERRIDES fallback to place groups correctly.
    group_to_group_label: dict[str, str] = {}
    group_to_section:     dict[str, str] = {}
    year_group_count: dict[str, int] = {}
    year_section_structure: dict[str, list] = {}  # year -> [(section_name, n_groups), ...]
    years_with_nested_structure: set[str] = set()  # years parsed via subgroup branch
    for y in parsed.years:
        has_subgroups = any(g.subgroups for g in y.groups)
        if has_subgroups:
            # Nested: Year -> Group (section container) -> Subgroup (real DB group).
            # Use a GLOBAL counter across all sections so group labels match
            # the xlsx (groups 1-7 in Section 1, groups 8-14 in Section 2).
            xml_count = 0
            global_counter = 0
            sec_structure = []
            for g in y.groups:
                section_name = g.name
                n_in_sec = 0
                for sg in g.subgroups:
                    global_counter += 1
                    group_to_group_label[sg.name] = f"Group {global_counter}"
                    group_to_section[sg.name]     = section_name
                    xml_count += 1
                    n_in_sec += 1
                sec_structure.append((section_name, n_in_sec))
            year_section_structure[y.name] = sec_structure
            years_with_nested_structure.add(y.name)
        else:
            # Flat: each top-level group is a DB group, all in Section 1.
            for i, g in enumerate(y.groups, 1):
                group_to_group_label[g.name] = f"Group {i}"
                group_to_section[g.name]     = "Section 1"
            xml_count = len(y.groups)
            # Only record the section structure when there are actual XML
            # groups.  Leaving it absent lets the override fill-in loop
            # below use its own default (["Section 1", override_count]).
            if xml_count > 0:
                year_section_structure[y.name] = [("Section 1", xml_count)]
            # else: leave year_section_structure[y.name] unset so the
            # override loop's .get() default applies correctly.
        # A year with no groups in the XML (all Master cohorts) still needs one
        # default group: Timetable.clean() rejects TD/TP rows without a group,
        # so without it every Master TD/TP would be dropped at commit.
        # Explicit overrides still win; years that do have groups are untouched.
        year_group_count[y.name] = GROUP_COUNT_OVERRIDES.get(y.name, xml_count or 1)

    target_index: dict[str, dict] = {}
    for y in parsed.years:
        # Year-level target: no section, no group (whole cohort — COURS to all sections).
        target_index[y.name] = {"year": y.name, "section": None, "group": None}
        has_subgroups = any(g.subgroups for g in y.groups)
        if has_subgroups:
            # Container group names (e.g. "Section 1", "Section 2"):
            # these are section-level targets — COURS for that section only.
            for g in y.groups:
                target_index[g.name] = {"year": y.name, "section": g.name, "group": None}
                # Subgroup names (G1 M … G14) are the real TD/TP groups.
                for sg in g.subgroups:
                    target_index[sg.name] = {
                        "year":    y.name,
                        "section": g.name,
                        "group":   sg.name,
                    }
        else:
            for g in y.groups:
                target_index[g.name] = {"year": y.name, "section": "Section 1", "group": g.name}

    # Dedupe activities into weekly recurrence patterns:
    #   key = (subject, fet_year, type, weekday, hour_label, target_label, teacher)
    # The first activity_id seen for each pattern is treated as canonical.
    patterns: dict[tuple, dict] = {}
    for act in placed_acts:
        target = target_index.get(act.students_target)
        if target is None:
            skipped_unplaced.append({
                "activity_id": act.activity_id,
                "subject": act.subject_name,
                "type": act.session_type,
                "reason": f"unknown students target '{act.students_target}'",
            })
            continue
        if target["year"] not in year_resolution:
            skipped_unplaced.append({
                "activity_id": act.activity_id,
                "subject": act.subject_name,
                "type": act.session_type,
                "reason": f"cohort '{target['year']}' was not resolved to a Level.",
            })
            continue

        place = parsed.placements[act.activity_id]
        key = (
            act.subject_name,
            target["year"],
            act.session_type,
            place.weekday,
            place.hour_label,
            act.students_target,
            act.teacher_name,
            place.room_name,
        )
        if key not in patterns:
            patterns[key] = {
                "activity_ids":    [act.activity_id],
                "subject":         act.subject_name,
                "fet_year":        target["year"],
                "fet_section":     target["section"],   # "Section 1" / "Section 2" / None
                "fet_group":       target["group"],
                "session_type":    act.session_type,
                "weekday":         place.weekday,
                "hour_label":      place.hour_label,
                "students_target": act.students_target,
                "teacher_name":    act.teacher_name,
                "room_name":       place.room_name,
            }
        else:
            patterns[key]["activity_ids"].append(act.activity_id)

    # ---------- Sections / Groups ----------
    #
    #   FET Year       -> one or more sections (Section 1, Section 2 …)
    #   FET Group (top-level container) -> a Section by name
    #   FET Subgroup   -> Group N *within* its section (numbered per-section)
    #   FET Group (flat) -> Group N in Section 1
    #
    # sections_needed: (fet_year, section_name) -> year_info
    # groups_needed:   (fet_year, section_name, group_label) -> year_info
    sections_needed: dict[tuple[str, str], dict] = {}
    groups_needed: dict[tuple[str, str, str], dict] = {}
    for p in patterns.values():
        year_info = year_resolution[p["fet_year"]]
        # Determine which section(s) this pattern touches.
        if p["fet_section"]:
            # Section-specific target (section COURS or TD/TP group).
            sec_name = p["fet_section"]
            sections_needed[(p["fet_year"], sec_name)] = year_info
        else:
            # Whole-year target (COURS to entire cohort) — create Section 1
            # as the default; real per-section COURS will add their own entries.
            sections_needed[(p["fet_year"], "Section 1")] = year_info

        if p["session_type"] not in ("TD", "TP"):
            continue

        if p["fet_group"] and p["fet_group"] in group_to_group_label:
            group_label = group_to_group_label[p["fet_group"]]
            sec_name    = group_to_section.get(p["fet_group"], p["fet_section"] or "Section 1")
            sections_needed[(p["fet_year"], sec_name)] = year_info
            groups_needed[(p["fet_year"], sec_name, group_label)] = year_info

    # Fill in groups for years whose count was overridden OR whose XML
    # groups were absent / insufficient.
    #
    # Rules:
    #  • If the override count exactly matches the number of groups already
    #    registered by the activity scan, there is nothing to add.
    #  • If the year has a nested structure (year_section_structure was set
    #    by the subgroup branch), honour that layout but cap/extend the
    #    global counter to match the override count.
    #  • For flat years with an override:
    #      – If year_section_structure was NOT set (zero XML groups), derive
    #        the section layout purely from the override count, applying the
    #        same ≤7 / ≥8 rule used by student_import (groups 1-7 → Sec 1,
    #        8-14 → Sec 2).
    #      – If year_section_structure WAS set (some XML groups exist), the
    #        XML count is wrong; replace all groups for this year from
    #        scratch using the override count.
    for year_name, count in year_group_count.items():
        if year_name not in year_resolution:
            continue
        # How many groups did the activity scan already register for this year?
        existing_for_year = [
            k for k in groups_needed if k[0] == year_name
        ]
        if len(existing_for_year) == count:
            # Already correct — nothing to do.
            continue

        year_info = year_resolution[year_name]

        # Remove stale entries so we can lay them out fresh.
        for k in existing_for_year:
            del groups_needed[k]
        # Also remove stale sections for this year so we rebuild them.
        for k in [k for k in sections_needed if k[0] == year_name]:
            del sections_needed[k]

        if count == 0:
            continue

        # Determine section layout.
        xml_structure = year_section_structure.get(year_name)  # None if absent
        # Priority order for determining the section/group layout:
        # 1. An explicit SECTION_GROUP_OVERRIDES entry (most authoritative).
        # 2. The nested XML structure (subgroup branch — FET Groups are
        #    Section containers so the layout is reliable).
        # 3. Derived from count using the 1-7/8-14 boundary (fallback).
        override_layout = SECTION_GROUP_OVERRIDES.get(year_name)
        if override_layout:
            sec_structure = override_layout
        elif year_name in years_with_nested_structure and xml_structure:
            sec_structure = xml_structure
        else:
            # Flat or empty XML with no explicit override: derive sections
            # from the override count using the same boundary as
            # student_import (groups 1-7 → Section 1, 8-14 → Section 2).
            n_sec1 = min(count, 7)
            n_sec2 = count - n_sec1
            sec_structure = [("Section 1", n_sec1)]
            if n_sec2 > 0:
                sec_structure.append(("Section 2", n_sec2))

        # Ensure sections exist.
        for sec_name, _ in sec_structure:
            sections_needed[(year_name, sec_name)] = year_info

        # Distribute groups with a global counter.
        group_n = 0
        for sec_name, n_in_sec in sec_structure:
            for _ in range(n_in_sec):
                group_n += 1
                if group_n <= count:
                    groups_needed[(year_name, sec_name, f"Group {group_n}")] = year_info

    sections_plan = []
    for (year_name, section_name), info in sorted(sections_needed.items()):
        sections_plan.append({
            "fet_year":      year_name,
            "level_code":    info["level_code"],
            "specialty_name": info["specialty_name"],
            "section":       section_name,
        })

    groups_plan = []
    for (year_name, section_name, group_label), info in sorted(groups_needed.items()):
        groups_plan.append({
            "fet_year":      year_name,
            "level_code":    info["level_code"],
            "specialty_name": info["specialty_name"],
            "section":       section_name,
            "group":         group_label,
        })

    # ---------- Courses ----------
    # One Course per (subject, fet_year). has_td/has_tp computed from the
    # set of patterns for that (subject, year). Course.teacher = first
    # COURS-pattern teacher seen, falling back to first teacher of any kind.
    course_keys: dict[tuple[str, str], dict] = {}
    for p in patterns.values():
        ck = (p["subject"], p["fet_year"])
        rec = course_keys.setdefault(ck, {
            "subject": p["subject"],
            "fet_year": p["fet_year"],
            "has_td": False,
            "has_tp": False,
            "cours_teacher": None,
            "any_teacher": p["teacher_name"],
        })
        if p["session_type"] == "TD":
            rec["has_td"] = True
        elif p["session_type"] == "TP":
            rec["has_tp"] = True
        elif p["session_type"] == "COURS" and rec["cours_teacher"] is None:
            rec["cours_teacher"] = p["teacher_name"]

    courses_plan = []
    for (subject, year_name), rec in sorted(course_keys.items()):
        info = year_resolution[year_name]
        sem = _semester_for(info["level_code"], half)
        teacher_name = rec["cours_teacher"] or rec["any_teacher"]
        courses_plan.append({
            "subject":       subject,
            "fet_year":      year_name,
            "level_code":    info["level_code"],
            "specialty_name": info["specialty_name"],
            "semester":      sem,
            "has_td":        rec["has_td"],
            "has_tp":        rec["has_tp"],
            "teacher_name":  teacher_name,
        })

    # ---------- Timetable rows (weekly explosion) ----------
    # For each pattern, materialise one Timetable row per teaching week
    # (skipping holiday_weeks). Date computed by weekday-offset from
    # semester_start_date (which the operator confirmed is a Sunday).
    timetable_rows: list[dict] = []
    sun_offset = {6: 0, 0: 1, 1: 2, 2: 3, 3: 4, 5: 6}  # Sun→0, Mon→1 … Sat→6

    for p in patterns.values():
        offset = sun_offset.get(p["weekday"])
        if offset is None:
            skipped_unplaced.append({
                "activity_ids": p["activity_ids"],
                "subject": p["subject"],
                "type": p["session_type"],
                "reason": "weekday is Friday (rest day) — pattern dropped.",
            })
            continue
        canonical_id = sorted(p["activity_ids"])[0]
        # Determine section and group for this pattern.
        # - COURS targeting a specific section (fet_section set, fet_group=None):
        #   section = that section, group = None.  This is the L1 case: its COURS
        #   activities target the section-container groups ("Section 1"/"Section 2")
        #   directly, so fet_section is already populated.
        # - COURS targeting a whole year (fet_section=None): flat-structure years
        #   (L2, L3, Masters…) point their COURS at the year name itself, leaving
        #   fet_section=None.  These cohorts only ever have one section ("Section 1"),
        #   so default to that value — section_id must never be NULL on a Timetable row.
        # - TD/TP: section = the group's parent section, group = per-section label.
        if p["session_type"] == "COURS":
            row_section = p["fet_section"] or "Section 1"
            row_group   = None
        else:
            if p["fet_group"] and p["fet_group"] in group_to_group_label:
                row_section = group_to_section.get(p["fet_group"], p["fet_section"] or "Section 1")
                row_group   = group_to_group_label[p["fet_group"]]
            else:
                # TD/TP whose students_target is the year name itself — this happens
                # for cohorts with zero XML groups (e.g. Master 1 RSI, Master 1 SYM).
                # GROUP_COUNT_OVERRIDES guarantees exactly 1 group in Section 1 for
                # these years, so we assign directly to that group.
                year_name   = p["fet_year"]
                n_groups    = year_group_count.get(year_name, 0)
                row_section = p["fet_section"] or "Section 1"
                row_group   = "Group 1" if n_groups == 1 else None
        for week_n in range(1, n_weeks + 1):
            if week_n in holiday_weeks:
                continue
            date = sem_start + datetime.timedelta(days=(week_n - 1) * 7 + offset)
            start_t, end_t = SEANCE_SLOTS[p["hour_label"]]
            timetable_rows.append({
                "fet_activity_id": f"{canonical_id}:w{week_n}",
                "canonical_activity_id": canonical_id,
                "session_type":  p["session_type"],
                "subject":       p["subject"],
                "fet_year":      p["fet_year"],
                "section":       row_section,
                "group":         row_group,
                "teacher_name":  p["teacher_name"],
                "room_name":     p["room_name"],
                "session_date":  date.isoformat(),
                "start_time":    start_t.strftime("%H:%M"),
                "end_time":      end_t.strftime("%H:%M"),
            })

    end_date = sem_start + datetime.timedelta(days=n_weeks * 7 - 1)

    return {
        "kind": "FET_TIMETABLE",
        "params": {
            "department_id":        department_id,
            "department_name":      department.name,
            "semester_half":        half,
            "semester_start_date":  sem_start.isoformat(),
            "semester_end_date":    end_date.isoformat(),
            "n_weeks":              n_weeks,
            "holiday_weeks":        sorted(holiday_weeks),
            "year_overrides":       year_overrides,
        },
        "counts": {
            "teachers":   len(teachers_plan),
            "rooms":      len(rooms_plan),
            "cohorts":    len(cohorts_plan),
            "sections":   len(sections_plan),
            "groups":     len(groups_plan),
            "courses":    len(courses_plan),
            "timetables": len(timetable_rows),
            "skipped":    len(skipped_unplaced) + len(skipped_unmapped),
            "patterns":   len(patterns),
        },
        "teachers":   teachers_plan,
        "rooms":      rooms_plan,
        "cohorts":    cohorts_plan,
        "sections":   sections_plan,
        "groups":     groups_plan,
        "courses":    courses_plan,
        "timetables": timetable_rows,
        "skipped": {
            "unplaced":   skipped_unplaced,
            "unmapped_tag": skipped_unmapped,
        },
        "parser_warnings": parsed.parser_warnings,
    }


# ---------------------------------------------------------------------------
# Plan applier (commit)
# ---------------------------------------------------------------------------

@transaction.atomic
def apply_fet_plan(plan: dict[str, Any], run, force: bool = False) -> dict[str, Any]:
    """
    Apply the plan inside a single transaction.

    Re-import safety: any existing FET-sourced Timetable in the affected
    date range whose Session has ``attendance_submitted=True`` (or any
    AttendanceRecord at all) blocks the import unless ``force=True``.

    Returns a diff summary: counts of created / updated / deleted /
    blocked rows per entity.
    """
    p = plan["params"]
    department = Department.objects.get(pk=p["department_id"])
    sem_start = datetime.date.fromisoformat(p["semester_start_date"])
    sem_end   = datetime.date.fromisoformat(p["semester_end_date"])

    # ----- 1. Re-import safety guard -----
    in_window = Timetable.objects.filter(
        fet_activity_id__isnull=False,
        session_date__gte=sem_start,
        session_date__lte=sem_end,
    )
    locked = (
        Session.objects
        .filter(timetable__in=in_window, attendance_submitted=True)
        .count()
    )
    has_records = AttendanceRecord.objects.filter(session__timetable__in=in_window).exists()
    if (locked or has_records) and not force:
        raise ValidationError({
            "non_field_errors": (
                f"{locked} session(s) already have attendance submitted in this "
                f"window, and there are existing attendance records. Pass "
                f"force=true to overwrite (will delete those attendance rows)."
            )
        })

    # ----- 2. Teachers -----
    teacher_id_by_name: dict[str, int] = {}
    for t in plan["teachers"]:
        if t["action"] == "match":
            teacher_id_by_name[t["fet_name"]] = t["user_id"]
            continue
        username = t["username"]
        # Disambiguate if a username collision exists (different person, same login).
        base = username
        n = 2
        while CustomUser.objects.filter(username=username).exists():
            username = f"{base}{n}"
            n += 1
        user = CustomUser.objects.create(
            username=username,
            last_name=t["fet_name"],
            first_name="",
            role=Role.TEACHER,
            is_active=False,
            password=make_password(None),  # unusable until claim
        )
        TeacherProfile.objects.get_or_create(user=user, defaults={"department": department})
        teacher_id_by_name[t["fet_name"]] = user.id

    # ----- 3. Rooms (Classrooms) -----
    classroom_id_by_name: dict[str, int] = {}
    for r in plan["rooms"]:
        if r["action"] == "match":
            classroom_id_by_name[r["name"]] = r["classroom_id"]
            continue
        room = Classroom.objects.create(
            name=r["name"],
            capacity=r["capacity"] or 30,
            building=r.get("building") or "",
            department=department,
        )
        classroom_id_by_name[r["name"]] = room.id

    # ----- 4. Levels + Specialties -----
    level_cache: dict[str, Level] = {}
    specialty_cache: dict[tuple[str, str], Specialty] = {}

    def get_level(code: str, has_specialties: bool) -> Level:
        if code in level_cache:
            return level_cache[code]
        cycle = Cycle.LICENCE if code.startswith("L") else Cycle.MASTER
        order_map = {"L1": 1, "L2": 2, "L3": 3, "M1": 4, "M2": 5}
        lev, _ = Level.objects.get_or_create(
            department=department,
            code=code,
            defaults={"cycle": cycle, "order": order_map[code], "has_specialties": has_specialties},
        )
        # If the existing level disagrees with our needs, reconcile in the
        # direction of "make has_specialties=True if any cohort needs one".
        if has_specialties and not lev.has_specialties:
            lev.has_specialties = True
            lev.save(update_fields=["has_specialties"])
        level_cache[code] = lev
        return lev

    def get_specialty(code: str, name: Optional[str]) -> Optional[Specialty]:
        if not name:
            return None
        key = (code, name)
        if key in specialty_cache:
            return specialty_cache[key]
        lev = get_level(code, has_specialties=True)
        spec, created = Specialty.objects.get_or_create(department=department, name=name)
        if created or not spec.levels.filter(pk=lev.pk).exists():
            spec.levels.add(lev)
        specialty_cache[key] = spec
        return spec

    # Resolve every cohort the plan mentions.
    year_resolved: dict[str, dict] = {}
    for c in plan["cohorts"]:
        if c["action"] != "resolved":
            continue
        code = c["level_code"]
        spec_name = c["specialty_name"]
        spec = get_specialty(code, spec_name) if spec_name else None
        # Always obtain the level through get_level so it is cached and
        # consistent.  get_specialty already called get_level(code,
        # has_specialties=True) internally, so this is a cache hit for
        # specialty years and a fresh lookup for non-specialty ones.
        lev = get_level(code, has_specialties=bool(spec_name))
        year_resolved[c["fet_year"]] = {"level": lev, "specialty": spec}

    # ----- 5. Sections + Groups -----
    section_id_cache: dict[tuple[str, str], int] = {}
    for s in plan["sections"]:
        info = year_resolved.get(s["fet_year"])
        if info is None:
            continue
        spec = info["specialty"]
        lev  = info["level"]
        if spec is not None:
            section, _ = Section.objects.get_or_create(
                level=lev, specialty=spec, name=s["section"],
                defaults={"capacity": 40},
            )
        else:
            section, _ = Section.objects.get_or_create(
                level=lev, name=s["section"],
                defaults={"capacity": 40},
            )
        section_id_cache[(s["fet_year"], s["section"])] = section.id

    group_id_cache: dict[tuple[str, str, str], int] = {}
    for g in plan["groups"]:
        sec_id = section_id_cache.get((g["fet_year"], g["section"]))
        if sec_id is None:
            # Section wasn't planned (TD-less course); create the implicit
            # Section 1 now.
            info = year_resolved.get(g["fet_year"])
            if info is None:
                continue
            spec = info["specialty"]
            lev  = info["level"]
            if spec is not None:
                section, _ = Section.objects.get_or_create(
                    level=lev, specialty=spec, name=g["section"],
                    defaults={"capacity": 40},
                )
            else:
                section, _ = Section.objects.get_or_create(
                    level=lev, name=g["section"],
                    defaults={"capacity": 40},
                )
            section_id_cache[(g["fet_year"], g["section"])] = section.id
            sec_id = section.id
        group, _ = Group.objects.get_or_create(
            section_id=sec_id, name=g["group"], defaults={"capacity": 15},
        )
        group_id_cache[(g["fet_year"], g["section"], g["group"])] = group.id

    # ----- 6. Courses -----
    course_id_by_key: dict[tuple[str, str], int] = {}
    for c in plan["courses"]:
        info = year_resolved.get(c["fet_year"])
        if info is None:
            continue
        teacher_id = teacher_id_by_name.get(c["teacher_name"])
        if teacher_id is None:
            # Teacher was meant to exist by now — abort loudly.
            raise ValidationError({
                "courses": f"Teacher '{c['teacher_name']}' is missing for course '{c['subject']}'."
            })
        spec = info["specialty"]
        lev  = info["level"]
        defaults = {
            "teacher_id": teacher_id,
            "semester":   c["semester"],
            "has_td":     c["has_td"],
            "has_tp":     c["has_tp"],
        }
        if spec is not None:
            course, created = Course.objects.get_or_create(
                name=c["subject"], level=lev, specialty=spec, semester=c["semester"],
                defaults=defaults,
            )
        else:
            course, created = Course.objects.get_or_create(
                name=c["subject"], level=lev, semester=c["semester"],
                defaults=defaults,
            )
        # Refresh has_td/has_tp on re-imports — the rest stays as-is.
        if not created:
            updated = False
            if course.has_td != c["has_td"]:
                course.has_td = c["has_td"]; updated = True
            if course.has_tp != c["has_tp"]:
                course.has_tp = c["has_tp"]; updated = True
            if updated:
                course.save(update_fields=["has_td", "has_tp"])
        course_id_by_key[(c["subject"], c["fet_year"])] = course.id

    # ----- 7. Wipe + replay Timetable rows in the window -----
    # Within the FET-sourced scope only (manual entries with
    # fet_activity_id IS NULL are preserved).
    in_window.delete()

    created_tt = 0
    errors: list[dict] = []
    for row in plan["timetables"]:
        course_id = course_id_by_key.get((row["subject"], row["fet_year"]))
        teacher_id = teacher_id_by_name.get(row["teacher_name"])
        classroom_id = classroom_id_by_name.get(row["room_name"])
        if not (course_id and teacher_id and classroom_id):
            errors.append({"row": row, "reason": "missing course / teacher / classroom"})
            continue

        section_id = None
        group_id = None
        if row["section"]:
            section_id = section_id_cache.get((row["fet_year"], row["section"]))
        if row["group"]:
            group_id = group_id_cache.get((row["fet_year"], row["section"] or "Section 1", row["group"]))

        # COURS sessions carry section but never group.
        if row["session_type"] == SessionType.COURS:
            group_id = None

        try:
            tt = Timetable(
                course_id=course_id,
                session_type=row["session_type"],
                section_id=section_id,
                group_id=group_id,
                classroom_id=classroom_id,
                teacher_id=teacher_id,
                session_date=datetime.date.fromisoformat(row["session_date"]),
                start_time=datetime.datetime.strptime(row["start_time"], "%H:%M").time(),
                end_time=datetime.datetime.strptime(row["end_time"], "%H:%M").time(),
                fet_activity_id=row["fet_activity_id"],
            )
            tt.full_clean()
            tt.save()
            Session.objects.create(timetable=tt)
            created_tt += 1
        except ValidationError as e:
            errors.append({"row": row, "reason": str(e.message_dict if hasattr(e, "message_dict") else e)})

    run.committed_at = timezone.now()
    run.status = "COMMITTED"
    run.save(update_fields=["committed_at", "status"])

    return {
        "created_timetables": created_tt,
        "errors":             errors,
        "blocked_attendance": locked,
    }
