# Pure parser for FET (Free Educational Timetabling) XML exports.
# Returns a structured ParsedFet object — no DB calls. The downstream
# service (services/fet_preview.py) is responsible for diffing this
# against the database.
#
# Key conventions for this department's FET files:
#   - 6 named days with French names: Dimanche..Jeudi + Samedi (online)
#   - 5 hour slots: 08:00–09:30 .. 14:45–16:15. Each slot is 90 minutes.
#   - Activity_Tag carries the session type. The mapping is regex-based
#     (see ACTIVITY_TAG_PATTERNS) since FET allows free-text tags.
#   - Activity placement (day + hour) lives in
#     ConstraintActivityPreferredStartingTime, keyed by Activity_Id.
#     Only ~half the activities are placed — the rest are unscheduled
#     and will appear in the preview report under "skipped: unplaced".
#   - Activity room placement lives in ConstraintActivityPreferredRoom.

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Optional


# ---------------------------------------------------------------------------
# Activity-tag → session-type mapping
# ---------------------------------------------------------------------------
# Tested against the sample file's full Activity_Tags_List. Order matters:
# TD/TP must be tested before COURS because tags like "TD à Distance" also
# contain a "C" (in "Distance") that would false-match a Cours pattern if
# we tried Cours first.
ACTIVITY_TAG_PATTERNS = [
    (re.compile(r"\bTD\b|TD\.|^.*TD",      re.IGNORECASE), "TD"),
    # "TP_Bloc", "TP_Labo", "TP.Salle" ... : "_" is a word char so \bTP\b fails
    (re.compile(r"(?<![A-Za-z])TP(?![A-Za-z])", re.IGNORECASE), "TP"),
    (re.compile(r"Cours|^\(C\)$|C\.Amphi", re.IGNORECASE), "COURS"),
    (re.compile(r"Sem|Séminaire|Seminaire", re.IGNORECASE), "COURS"),
]

# Map French day names from FET to Python weekday() integers.
# Python: Mon=0, Tue=1, Wed=2, Thu=3, Fri=4, Sat=5, Sun=6.
FET_DAY_TO_WEEKDAY = {
    "Dimanche": 6,
    "Lundi":    0,
    "Mardi":    1,
    "Mercredi": 2,
    "Jeudi":    3,
    "Vendredi": 4,
    "Samedi":   5,
}


_FET_DAY_LOWER = {k.lower(): v for k, v in FET_DAY_TO_WEEKDAY.items()}


def _normalise_day(name: str) -> Optional[int]:
    """
    Strip the parenthetical suffix that FET sometimes attaches to day names
    (e.g. ``Samedi(يوم دراسة عن بعد)`` for the remote-study day) and return
    the Python weekday integer.
    """
    if not name:
        return None
    base = name.split("(")[0].strip().lower()   # "jeudi" / "Jeudi" / "JEUDI"
    return _FET_DAY_LOWER.get(base)


def classify_activity_tag(tag: str) -> Optional[str]:
    """Map a FET Activity_Tag string to ``COURS`` / ``TD`` / ``TP`` (or None)."""
    if not tag:
        return None
    for pattern, kind in ACTIVITY_TAG_PATTERNS:
        if pattern.search(tag):
            return kind
    return None


# ---------------------------------------------------------------------------
# Dataclasses returned by the parser
# ---------------------------------------------------------------------------

@dataclass
class FetTeacher:
    name: str  # raw FET name, e.g. "S.Abdelmalek"


@dataclass
class FetSubject:
    name: str


@dataclass
class FetRoom:
    name: str
    capacity: int = 30
    building: str = ""


@dataclass
class FetSubgroup:
    name: str
    students: int = 0


@dataclass
class FetGroup:
    """A FET 'Group' under a Year. Maps to our Section model."""
    name: str
    students: int = 0
    subgroups: list[FetSubgroup] = field(default_factory=list)


@dataclass
class FetYear:
    """
    A FET 'Year' = one cohort. Maps to our Level (and possibly Specialty).
    The mapping from FET Year name → (Level, Specialty) is heuristic and
    happens in the preview service, not here.
    """
    name: str
    students: int = 0
    groups: list[FetGroup] = field(default_factory=list)


@dataclass
class FetActivity:
    activity_id: str
    teacher_name: str
    subject_name: str
    activity_tag: str
    students_target: str  # name of Year, Group, or Subgroup
    duration: int         # in slots
    session_type: Optional[str]  # COURS / TD / TP / None (unmapped)


@dataclass
class FetPlacement:
    """An activity's placed time + room. None means 'unplaced'."""
    activity_id: str
    weekday: Optional[int]   # Python weekday or None
    hour_label: Optional[str]  # raw FET hour label, e.g. "08:00-09:30"
    room_name: Optional[str]


@dataclass
class ParsedFet:
    institution_name: str
    days: list[str]
    hours: list[str]  # raw FET hour labels in order
    teachers: list[FetTeacher]
    subjects: list[FetSubject]
    rooms: list[FetRoom]
    years: list[FetYear]
    activities: list[FetActivity]
    placements: dict[str, FetPlacement]  # activity_id → placement
    parser_warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def _text(elem: Optional[ET.Element], default: str = "") -> str:
    if elem is None or elem.text is None:
        return default
    return elem.text.strip()


def parse_fet(xml_bytes: bytes) -> ParsedFet:
    """
    Parse a FET XML export into a structured ParsedFet object.

    Raises ``ET.ParseError`` if the XML is malformed. All other oddities
    (unmapped activity tags, missing placements, unknown days) are
    collected in ``parser_warnings``.
    """
    root = ET.fromstring(xml_bytes)
    warnings: list[str] = []

    institution_name = _text(root.find("Institution_Name"))
    days = [_text(d.find("Name")) for d in root.findall("Days_List/Day")]
    hours = [_text(h.find("Name")) for h in root.findall("Hours_List/Hour")]

    teachers = [
        FetTeacher(name=_text(t.find("Name")))
        for t in root.findall("Teachers_List/Teacher")
        if _text(t.find("Name"))
    ]

    subjects = [
        FetSubject(name=_text(s.find("Name")))
        for s in root.findall("Subjects_List/Subject")
        if _text(s.find("Name"))
    ]

    rooms = []
    for r in root.findall("Rooms_List/Room"):
        name = _text(r.find("Name"))
        if not name:
            continue
        try:
            cap = int(_text(r.find("Capacity"), "30"))
        except ValueError:
            cap = 30
        rooms.append(FetRoom(name=name, capacity=cap, building=_text(r.find("Building"))))

    years: list[FetYear] = []
    for y in root.findall("Students_List/Year"):
        try:
            n = int(_text(y.find("Number_of_Students"), "0"))
        except ValueError:
            n = 0
        year = FetYear(name=_text(y.find("Name")), students=n)
        for g in y.findall("Group"):
            try:
                gn = int(_text(g.find("Number_of_Students"), "0"))
            except ValueError:
                gn = 0
            grp = FetGroup(name=_text(g.find("Name")), students=gn)
            for sg in g.findall("Subgroup"):
                try:
                    sn = int(_text(sg.find("Number_of_Students"), "0"))
                except ValueError:
                    sn = 0
                grp.subgroups.append(FetSubgroup(name=_text(sg.find("Name")), students=sn))
            year.groups.append(grp)
        years.append(year)

    activities: list[FetActivity] = []
    for a in root.findall("Activities_List/Activity"):
        aid = _text(a.find("Id"))
        if not aid:
            continue
        tag = _text(a.find("Activity_Tag"))
        kind = classify_activity_tag(tag)
        if kind is None and tag:
            warnings.append(f"Activity {aid}: unmapped Activity_Tag '{tag}'")
        try:
            duration = int(_text(a.find("Duration"), "1"))
        except ValueError:
            duration = 1
        activities.append(FetActivity(
            activity_id=aid,
            teacher_name=_text(a.find("Teacher")),
            subject_name=_text(a.find("Subject")),
            activity_tag=tag,
            students_target=_text(a.find("Students")),
            duration=duration,
            session_type=kind,
        ))

    # Placements — time and room come from separate constraint blocks but
    # we merge them into one dict keyed by activity_id for downstream use.
    placements: dict[str, FetPlacement] = {}
    for c in root.findall("Time_Constraints_List/ConstraintActivityPreferredStartingTime"):
        aid = _text(c.find("Activity_Id"))
        if not aid:
            continue
        # FET 7.x writes <Day>/<Hour>; older exports used <Preferred_Day>/<Preferred_Hour>
        day_name = _text(c.find("Day")) or _text(c.find("Preferred_Day"))
        hour     = _text(c.find("Hour")) or _text(c.find("Preferred_Hour"))
        weekday  = _normalise_day(day_name)
        if day_name and weekday is None:
            warnings.append(f"Activity {aid}: unknown day '{day_name}'")
        placements[aid] = FetPlacement(
            activity_id=aid,
            weekday=weekday,
            hour_label=hour or None,
            room_name=None,
        )

    for c in root.findall("Space_Constraints_List/ConstraintActivityPreferredRoom"):
        aid = _text(c.find("Activity_Id"))
        if not aid:
            continue
        room = _text(c.find("Room"))
        if aid in placements:
            placements[aid].room_name = room or None
        else:
            placements[aid] = FetPlacement(
                activity_id=aid,
                weekday=None,
                hour_label=None,
                room_name=room or None,
            )

    return ParsedFet(
        institution_name=institution_name,
        days=days,
        hours=hours,
        teachers=teachers,
        subjects=subjects,
        rooms=rooms,
        years=years,
        activities=activities,
        placements=placements,
        parser_warnings=warnings,
    )
