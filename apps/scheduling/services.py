# scheduling/services.py
#
# Owns the timetable and session lifecycle.
# No HTTP context (request/response) ever enters here.
#
# Cohort math
# -----------
# Every Timetable entry has a session_type and an associated cohort:
#   COURS → whole cohort (course's level/specialty, no section/group)
#   TD    → one section (Section)
#   TP    → one group (Group); the section is derived from group.section
#
# Conflict detection (handled by Timetable.clean()) layers three checks:
#   1. classroom occupancy (room can host one entry at a time)
#   2. teacher availability (teacher teaches one entry at a time)
#   3. cohort overlap (no student should be expected in two places at once)
#
# Weekly response shape
# ---------------------
# Old design returned a rigid {day → {slot → session}} dict — incompatible
# with non-90-minute sessions and with the Algerian Sat–Thu work week.
# The new shape is a flat list of session dicts; the frontend computes
# day/position from the absolute date/time. This also makes mobile and
# print rendering simpler.

from __future__ import annotations

import datetime
from typing import Optional

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from .models import Classroom, Session, Timetable


# ---------------------------------------------------------------------------
# Algerian week math
# ---------------------------------------------------------------------------
# Python's weekday(): Mon=0, Tue=1, Wed=2, Thu=3, Fri=4, Sat=5, Sun=6.
# Tebessa academic week: Sun, Mon, Tue, Wed, Thu, [Fri off], Sat (mostly online).
# Six teaching days; Friday is the only off day. Week starts Sunday and ends
# the following Saturday — a 7-day calendar span with Friday skipped at
# render time.
# To find the Sunday of the week containing `ref`:
#     days_back = (ref.weekday() + 1) % 7      # Sun=6 → 0, Mon=0 → 1, …
WEEK_SPAN_DAYS = 7  # calendar-day span Sun..Sat
TEACHING_DAYS_OFFSETS = (0, 1, 2, 3, 4, 6)  # Sun, Mon, Tue, Wed, Thu, Sat (skip Fri)


def algerian_week_start(ref: datetime.date) -> datetime.date:
    """Return the Sunday of the academic week containing ``ref``."""
    return ref - datetime.timedelta(days=(ref.weekday() + 1) % 7)


def algerian_week_end(ref: datetime.date) -> datetime.date:
    """Return the Saturday that closes the academic week containing ``ref``."""
    return algerian_week_start(ref) + datetime.timedelta(days=WEEK_SPAN_DAYS - 1)


# ---------------------------------------------------------------------------
# Timetable CRUD
# ---------------------------------------------------------------------------

@transaction.atomic
def create_timetable_entry(
    *,
    course,
    teacher,
    classroom,
    session_date: datetime.date,
    start_time: datetime.time,
    end_time: datetime.time,
    session_type: str = "COURS",
    section=None,
    group=None,
) -> tuple:
    """
    Create a Timetable entry and its corresponding Session.

    All conflict and consistency rules live in Timetable.clean(); the
    service just invokes it through full_clean() so the model is the single
    source of truth. The matching Session is created in the same transaction.
    """
    timetable = Timetable(
        course=course,
        teacher=teacher,
        classroom=classroom,
        session_date=session_date,
        start_time=start_time,
        end_time=end_time,
        session_type=session_type,
        section=section,
        group=group,
    )
    timetable.full_clean()
    timetable.save()
    session, created = generate_session(timetable)
    return timetable, session, created


@transaction.atomic
def update_timetable_entry(
    timetable,
    *,
    teacher=None,
    classroom=None,
    session_date: Optional[datetime.date] = None,
    start_time: Optional[datetime.time] = None,
    end_time: Optional[datetime.time] = None,
    session_type: Optional[str] = None,
    section=None,
    group=None,
    clear_section: bool = False,
    clear_group: bool = False,
):
    """Update a Timetable entry, re-running clean() on the resulting state."""
    if teacher is not None:
        timetable.teacher = teacher
    if classroom is not None:
        timetable.classroom = classroom
    if session_date is not None:
        timetable.session_date = session_date
    if start_time is not None:
        timetable.start_time = start_time
    if end_time is not None:
        timetable.end_time = end_time
    if session_type is not None:
        timetable.session_type = session_type
    if section is not None:
        timetable.section = section
    elif clear_section:
        timetable.section = None
    if group is not None:
        timetable.group = group
    elif clear_group:
        timetable.group = None

    timetable.full_clean()
    timetable.save()
    return timetable


# ---------------------------------------------------------------------------
# Session generation
# ---------------------------------------------------------------------------

def generate_session(timetable) -> tuple:
    """Idempotent: create or fetch the Session for a Timetable entry."""
    return Session.objects.get_or_create(timetable=timetable)


@transaction.atomic
def generate_sessions_for_date(target_date: datetime.date) -> dict:
    """Bulk-create Session rows for all Timetable entries on ``target_date``."""
    entries = (
        Timetable.objects
        .filter(session_date=target_date)
        .select_related("course", "teacher", "classroom", "section", "group")
    )
    created_count = existing_count = 0
    for entry in entries:
        _, was_created = Session.objects.get_or_create(timetable=entry)
        if was_created:
            created_count += 1
        else:
            existing_count += 1
    return {"created": created_count, "existing": existing_count}


# ---------------------------------------------------------------------------
# Weekly query — flat session list
# ---------------------------------------------------------------------------

def _serialize_for_grid(tt: Timetable, sess: Optional[Session] = None) -> dict:
    """
    Compact dict ready for the timetable-grid renderer.

    When ``sess`` is supplied (a real Session row), its PK is used as ``id``
    and ``attendance_submitted`` reflects the actual flag. When called with
    only a Timetable (e.g. before Session rows have been generated for that
    week), ``id`` is the Timetable PK and ``attendance_submitted`` is False.

    The frontend computes the column (day) and pixel-offset (time) from the
    date/time fields, so we don't pre-bucket.
    """
    return {
        "id":           sess.pk if sess else tt.pk,
        "session_type": tt.session_type,
        "course": {
            "id":   tt.course_id,
            "name": tt.course.name,
        },
        "teacher": {
            "id":   tt.teacher_id,
            "name": tt.teacher.get_full_name() or tt.teacher.username,
        },
        "classroom": {
            "id":   tt.classroom_id,
            "name": tt.classroom.name,
        },
        "section": (
            {"id": tt.section_id, "name": tt.section.name}
            if tt.section_id else None
        ),
        "group": (
            {"id": tt.group_id, "name": tt.group.name}
            if tt.group_id else None
        ),
        "date":       tt.session_date.isoformat(),
        "start_time": tt.start_time.strftime("%H:%M"),
        "end_time":   tt.end_time.strftime("%H:%M"),
        "attendance_submitted": sess.attendance_submitted if sess else False,
        "teacher_absent":       sess.teacher_absent if sess else False,
    }


# Backwards-compatible aliases used by the weekly query functions below.
def _serialize_timetable_for_grid(tt: Timetable) -> dict:
    return _serialize_for_grid(tt, sess=None)


def _serialize_session_for_grid(sess: Session) -> dict:
    return _serialize_for_grid(sess.timetable, sess=sess)


def _week_window(reference_date: Optional[datetime.date]) -> tuple[datetime.date, datetime.date]:
    """Compute (week_start, week_end) for the Algerian Sun..Sat week."""
    ref = reference_date or timezone.localdate()
    return algerian_week_start(ref), algerian_week_end(ref)


def get_weekly_timetable_for_teacher(
    teacher,
    reference_date: Optional[datetime.date] = None,
) -> dict:
    """Return a flat session list for the teacher's Algerian week.
    Queries Timetable directly so results appear even before Session rows
    have been generated for the week."""
    week_start, week_end = _week_window(reference_date)
    timetables = (
        Timetable.objects
        .filter(
            teacher=teacher,
            session_date__gte=week_start,
            session_date__lte=week_end,
        )
        .select_related("course", "classroom", "teacher", "section", "group")
        .order_by("session_date", "start_time")
    )
    return {
        "week_start": week_start.isoformat(),
        "week_end":   week_end.isoformat(),
        "sessions":   [_serialize_timetable_for_grid(tt) for tt in timetables],
    }


def get_weekly_timetable_for_track(
    *,
    department=None,
    level=None,
    specialty=None,
    section=None,
    group=None,
    reference_date: Optional[datetime.date] = None,
) -> dict:
    """
    Weekly grid for a department / level / specialty / section / group.

    More specific filters take precedence: group > section > specialty > level
    > department. When a section is supplied, the response includes its parent
    cohort's COURS sessions plus that section's TDs and any of its groups' TPs.
    """
    week_start, week_end = _week_window(reference_date)

    qs = (
        Timetable.objects
        .filter(
            session_date__gte=week_start,
            session_date__lte=week_end,
        )
        .select_related("course", "teacher", "classroom", "section", "group")
    )

    if group:
        # COURS targeting the group's section + TD/TP targeting the group itself.
        qs = qs.filter(
            Q(session_type="COURS", section=group.section_id)
            | Q(session_type="TD",  group=group)
            | Q(session_type="TP",  group=group)
        )
    elif section:
        qs = qs.filter(
            Q(section=section)
            | Q(group__section=section)
            | (
                Q(session_type="COURS")
                & (
                    # A section with a specialty must not pull in COURS of the
                    # other specialties that share the same level (M1 / M2).
                    Q(course__specialty=section.specialty_id)
                    if section.specialty_id
                    else Q(course__level=section.level_id)
                )
            )
        )
    elif specialty:
        qs = qs.filter(
            Q(course__specialty=specialty)
            | Q(section__specialty=specialty)
            | Q(group__section__specialty=specialty)
        )
    elif level:
        qs = qs.filter(
            Q(course__level=level)
            | Q(section__level=level)
            | Q(group__section__level=level)
        )
    elif department:
        qs = qs.filter(
            Q(course__specialty__department=department)
            | Q(course__level__department=department)
        )

    qs = qs.order_by("session_date", "start_time")
    return {
        "week_start": week_start.isoformat(),
        "week_end":   week_end.isoformat(),
        "sessions":   [_serialize_timetable_for_grid(tt) for tt in qs],
    }


def get_my_weekly_timetable(
    user,
    reference_date: Optional[datetime.date] = None,
) -> dict:
    """
    Return the weekly schedule for the calling user, scoped by their role.

      TEACHER       → their teaching schedule (delegates to teacher view).
      STUDENT       → COURS for their level/specialty + TD for their section
                      + TP for their group (only the partitions they belong to).
      others        → empty list with the right week window. Staff use the
                      separate Track-Week page to pick a cohort to view.

    Permission model is "you can always see your own schedule" — we never
    accept a target id parameter, so a student cannot ask for someone else's
    timetable through this endpoint.
    """
    from apps.accounts.models import Role

    week_start, week_end = _week_window(reference_date)
    empty = {
        "week_start": week_start.isoformat(),
        "week_end":   week_end.isoformat(),
        "sessions":   [],
    }

    if user.role == Role.TEACHER:
        return get_weekly_timetable_for_teacher(user, reference_date)

    if user.role != Role.STUDENT:
        # Staff/admin read the management Track-Week page instead, where
        # they can pick which cohort to display.
        return empty

    profile = getattr(user, "student_profile", None)
    if profile is None:
        return empty

    # A student attends:
    #   COURS → section matches theirs (whole-section lecture, no group).
    #   TD    → group matches theirs (directed work for their specific group).
    #   TP    → group matches theirs (practical work for their specific group).
    #
    # Each branch is a separate Q so a student missing a section/group
    # simply gets fewer rows, never an error.
    pieces = []
    if profile.section_id:
        pieces.append(Q(
            timetable__session_type="COURS",
            timetable__section_id=profile.section_id,
        ))
    if profile.group_id:
        pieces.append(Q(
            timetable__session_type="TD",
            timetable__group_id=profile.group_id,
        ))
        pieces.append(Q(
            timetable__session_type="TP",
            timetable__group_id=profile.group_id,
        ))

    if not pieces:
        return empty

    combined = pieces[0]
    for piece in pieces[1:]:
        combined |= piece

    qs = (
        Session.objects
        .filter(
            timetable__session_date__gte=week_start,
            timetable__session_date__lte=week_end,
        )
        .filter(combined)
        .select_related(
            "timetable__course",
            "timetable__teacher",
            "timetable__classroom",
            "timetable__section",
            "timetable__group",
        )
        .order_by("timetable__session_date", "timetable__start_time")
    )
    return {
        "week_start": week_start.isoformat(),
        "week_end":   week_end.isoformat(),
        "sessions":   [_serialize_session_for_grid(s) for s in qs],
    }


# ---------------------------------------------------------------------------
# Recurring pattern — time-agnostic weekly schedule
# ---------------------------------------------------------------------------
# A teacher's weekly schedule does not change across a semester: Tuesday
# 09:45 is the same course every week. The dated week-grid is good for
# attendance tracking ("did I mark Tuesday last week's session?"), but
# for "what do I teach on Tuesday at 09:45?" it's noise — every cell is
# annotated with a week-specific date that's irrelevant.
#
# This view collapses Timetable rows to the distinct
# (weekday, start_time, course, section/group, classroom, teacher) tuples
# and returns them keyed by weekday (0=Sun..6=Sat in our Algerian
# convention) so the frontend renders a 6-column × 6-slot grid with no
# dates at all.

def _serialize_pattern_row(tt: Timetable, weekday: int) -> dict:
    return {
        "weekday":      weekday,   # 0=Sun..6=Sat (Friday=5 unused)
        "session_type": tt.session_type,
        "course": {
            "id":   tt.course_id,
            "name": tt.course.name,
        },
        "teacher": {
            "id":   tt.teacher_id,
            "name": tt.teacher.get_full_name() or tt.teacher.username,
        },
        "classroom": {
            "id":   tt.classroom_id,
            "name": tt.classroom.name,
        },
        "section": (
            {"id": tt.section_id, "name": tt.section.name}
            if tt.section_id else None
        ),
        "group": (
            {"id": tt.group_id, "name": tt.group.name}
            if tt.group_id else None
        ),
        "start_time":   tt.start_time.strftime("%H:%M"),
        "end_time":     tt.end_time.strftime("%H:%M"),
    }


# Python weekday: Mon=0..Sun=6.  Map to our Sun=0..Sat=6 convention.
_PY_WEEKDAY_TO_OURS = {6: 0, 0: 1, 1: 2, 2: 3, 3: 4, 4: 5, 5: 6}


def _dedupe_patterns(qs: QuerySet) -> list[dict]:
    """Return distinct pattern rows from a Timetable queryset."""
    seen: set[tuple] = set()
    out: list[dict] = []
    for tt in qs.iterator():
        weekday = _PY_WEEKDAY_TO_OURS[tt.session_date.weekday()]
        key = (
            weekday, tt.start_time, tt.end_time,
            tt.course_id, tt.section_id, tt.group_id,
            tt.classroom_id, tt.teacher_id, tt.session_type,
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(_serialize_pattern_row(tt, weekday))
    out.sort(key=lambda r: (r["weekday"], r["start_time"]))
    return out


def get_weekly_pattern_for_user(user) -> dict:
    """
    Return the recurring weekly pattern for the calling user, scoped by role.
    Mirrors the role logic of ``get_my_weekly_timetable`` but with no date
    window and no calendar-dependent week math.
    """
    from apps.accounts.models import Role

    base = (
        Timetable.objects
        .select_related(
            "course", "teacher", "classroom", "section", "group",
        )
    )

    if user.role == Role.TEACHER:
        return {"sessions": _dedupe_patterns(base.filter(teacher=user))}

    if user.role != Role.STUDENT:
        return {"sessions": []}

    profile = getattr(user, "student_profile", None)
    if profile is None:
        return {"sessions": []}

    pieces = []
    if profile.section_id:
        pieces.append(Q(session_type="COURS", section_id=profile.section_id))
    if profile.group_id:
        pieces.append(Q(session_type="TD", group_id=profile.group_id))
        pieces.append(Q(session_type="TP", group_id=profile.group_id))

    if not pieces:
        return {"sessions": []}

    combined = pieces[0]
    for piece in pieces[1:]:
        combined |= piece
    return {"sessions": _dedupe_patterns(base.filter(combined))}


def get_today_sessions_for_teacher(teacher) -> list[dict]:
    """Return today's sessions for a teacher with computed display fields."""
    today = timezone.localdate()
    sessions = (
        Session.objects
        .filter(
            timetable__teacher=teacher,
            timetable__session_date=today,
        )
        .select_related(
            "timetable__course",
            "timetable__classroom",
            "timetable__section",
            "timetable__group",
        )
        .order_by("timetable__start_time")
    )

    result = []
    for sess in sessions:
        tt = sess.timetable
        duration = _compute_duration(tt.start_time, tt.end_time, today)
        cohort_label = (
            tt.group.name if tt.group_id
            else (tt.section.name if tt.section_id else "Cohort")
        )
        result.append({
            "id":             sess.id,
            "course_name":    tt.course.name,
            "session_type":   tt.session_type,
            "cohort_label":   cohort_label,
            "room":           tt.classroom.name,
            "date":           tt.session_date.strftime("%d-%m-%Y"),
            "start_time":     tt.start_time.strftime("%H:%M"),
            "end_time":       tt.end_time.strftime("%H:%M"),
            "duration":       duration,
            "attendance_submitted": sess.attendance_submitted,
            "teacher_absent": sess.teacher_absent,
            "can_take_attendance":  not sess.attendance_submitted and not sess.teacher_absent,
            "session":        sess,
        })
    return result


# ---------------------------------------------------------------------------
# Classroom helpers
# ---------------------------------------------------------------------------

def create_classroom(name, capacity=30, building="", department=None):
    classroom = Classroom(
        name=name,
        capacity=capacity,
        building=building,
        department=department,
    )
    classroom.full_clean()
    classroom.save()
    return classroom


def update_classroom(
    classroom,
    name=None,
    capacity=None,
    building=None,
    is_active=None,
    department=None,
):
    if name is not None:
        classroom.name = name
    if capacity is not None:
        classroom.capacity = capacity
    if building is not None:
        classroom.building = building
    if is_active is not None:
        classroom.is_active = is_active
    if department is not None:
        classroom.department = department
    classroom.full_clean()
    classroom.save()
    return classroom


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _compute_duration(
    start: datetime.time,
    end: datetime.time,
    base_date: datetime.date,
) -> str:
    """Return a human-readable duration string, e.g. '1h 30m'."""
    dt_start = datetime.datetime.combine(base_date, start)
    dt_end   = datetime.datetime.combine(base_date, end)
    diff = dt_end - dt_start
    total_minutes = max(0, diff.seconds // 60)
    hours = total_minutes // 60
    minutes = total_minutes % 60
    return f"{hours}h {minutes:02d}m"
