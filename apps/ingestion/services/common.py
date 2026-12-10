# Shared helpers used by both the FET and student-roster services.

from __future__ import annotations

import re
import unicodedata


def strip_accents(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", s)
        if not unicodedata.combining(c)
    )


def normalise_name(s: str) -> str:
    """Lowercase, accent-stripped, single-spaced — used for identity keys."""
    if not s:
        return ""
    return re.sub(r"\s+", " ", strip_accents(s).strip().lower())


def slugify_username(*parts: str) -> str:
    """
    Build a deterministic username from parts. Lowercase ASCII letters,
    digits, dot, hyphen — anything else collapses to a hyphen. Used for
    both teacher and student accounts.
    """
    raw = ".".join(p for p in parts if p)
    raw = strip_accents(raw).lower()
    raw = re.sub(r"[^a-z0-9.\-]+", "-", raw).strip("-.")
    raw = re.sub(r"-{2,}", "-", raw)
    return raw[:150] or "user"


# --- Section / Group label normalisation ---------------------------------
# Excel template uses "Section 01" / "Groupe 01" with leading zeros.
# FET sometimes uses dotted compounds like "Master.1.SI.G1". Both converge
# on our canonical form: ``Section <N>`` and ``Group <N>``.

_SECTION_NUMBER_RE = re.compile(r"(?:section|sect)\s*[:.\-_]?\s*0*(\d+)", re.IGNORECASE)
_GROUP_NUMBER_RE   = re.compile(r"(?:group|groupe|grp|g)\s*[:.\-_]?\s*0*(\d+)", re.IGNORECASE)


def normalise_section_label(raw: str) -> str:
    """
    'Section 01'   → 'Section 1'
    'section 2'    → 'Section 2'
    ''             → 'Section 1'  (default — implicit single section)
    """
    if not raw or not raw.strip():
        return "Section 1"
    m = _SECTION_NUMBER_RE.search(raw)
    if m:
        return f"Section {int(m.group(1))}"
    # Couldn't extract a number — keep the raw label trimmed.
    return raw.strip()


def normalise_group_label(raw: str) -> str:
    """
    'Groupe 01'         → 'Group 1'
    'G3 M'              → 'Group 3'
    'Master.1.SI.G1'    → 'Group 1'
    'Groupe 1. Master1 EDP' → 'Group 1'
    ''                  → 'Group 1'
    """
    if not raw or not raw.strip():
        return "Group 1"
    m = _GROUP_NUMBER_RE.search(raw)
    if m:
        return f"Group {int(m.group(1))}"
    return raw.strip()


# --- FET Year name → (level_code, specialty_name) heuristic --------------
# Year names from the sample file:
#   "1° Année Licence"             → L1, no specialty
#   "2ième Année Mathématiques"    → L2, Mathématiques
#   "3°Année Informatique SI"      → L3, SI
#   "Master 1 SI"                  → M1, SI
#   "Master 2 Maths EDP"           → M2, Maths EDP

# Ordinal suffix after the digit: "°", "ème", "ième", "éme", "ere", "ère", "er", "e" ...
_ORD = r"(?:[°ªº]|i?[èéeê]me|[èée]re|er|e)?"

_LEVEL_PATTERNS = [
    # Master written as "Master 2", "Master2", "M2"
    (re.compile(r"\bmaster\s*2\b|\bm\.?2\b",                          re.IGNORECASE), "M2"),
    (re.compile(r"\bmaster\s*1\b|\bm\.?1\b",                          re.IGNORECASE), "M1"),
    # Master written with the digit first: "2° Master ...", "1ère Master ..."
    (re.compile(r"\b2\s*" + _ORD + r"\s*master\b",                      re.IGNORECASE), "M2"),
    (re.compile(r"\b1\s*" + _ORD + r"\s*master\b",                      re.IGNORECASE), "M1"),
    # Licence years: "1° Année", "2ième Année", "3éme Année", "3eme annee"
    (re.compile(r"\b3\s*" + _ORD + r"\s*ann[ée]e",                       re.IGNORECASE), "L3"),
    (re.compile(r"\b2\s*" + _ORD + r"\s*ann[ée]e",                       re.IGNORECASE), "L2"),
    (re.compile(r"\b1\s*" + _ORD + r"\s*ann[ée]e",                       re.IGNORECASE), "L1"),
]


def map_fet_year_name(name: str) -> tuple[str | None, str | None]:
    """
    Return (level_code, specialty_name) for a FET Year name.

    Specialty is None when the name doesn't carry a clear specialty token
    (e.g. ``1° Année Licence``). The caller decides whether to attach the
    cohort to a Specialty or directly to a Level.
    """
    if not name:
        return (None, None)

    level = None
    consumed = ""
    for pattern, code in _LEVEL_PATTERNS:
        m = pattern.search(name)
        if m:
            level = code
            consumed = m.group(0)
            break

    if level is None:
        return (None, None)

    # The remainder of the name, after stripping the level token, is the
    # specialty. Also strip "Année", "Licence", "Master 1/2", " M" etc.
    rest = name.replace(consumed, " ", 1)
    rest = re.sub(r"\b(licence|master\s*[12]?|ann[ée]e|i[èeé]?me|ere|° ?)\b", " ",
                  rest, flags=re.IGNORECASE)
    rest = re.sub(r"\s+", " ", rest).strip(" .,-")

    if not rest:
        return (level, None)
    return (level, rest)
