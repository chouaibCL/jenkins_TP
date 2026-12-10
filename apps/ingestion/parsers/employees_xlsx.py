# Pure parser for the employee-roster Excel template.
#
# Expected canvas layout (flexible — column order is detected from headers):
#
#   Row 1-3: optional metadata (title, date, institution — ignored)
#   Row N:   column headers — at minimum: Nom, Prénom, Poste / Job Title
#            Optional: Matricule, Est Gardien, Salaire Mensuel, ID Empreinte
#   Row N+1+: data rows
#
# Accepted header names (case/accent-insensitive):
#   nom, name, last name, last_name         → nom
#   prenom, prénom, first name, first_name  → prenom
#   poste, job title, job_title, titre      → job_title
#   matricule, id, employee id, emp id      → matricule
#   est gardien, garde, is guard, gardien   → is_guard  ("oui"/"yes"/"1"/"true" → True)
#   salaire, salary, salaire mensuel        → monthly_salary
#   empreinte, fingerprint, fingerprint id  → fingerprint_id
#
# Built on stdlib only (zipfile + xml.etree) — no openpyxl dependency,
# matching the students_xlsx.py approach exactly.

from __future__ import annotations

import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from io import BytesIO
from typing import Optional


NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


# ---------------------------------------------------------------------------
# Dataclasses returned by the parser
# ---------------------------------------------------------------------------

@dataclass
class ParsedEmployee:
    row_number: int         # 1-based row in source sheet (for error messages)
    nom: str                # last name
    prenom: str             # first name
    job_title: str          # job title / poste
    matricule: str          # optional employee ID / matricule
    is_guard: bool          # True if "Oui"/"Yes"/"1"/"True" in that column
    monthly_salary: str     # raw string; service will parse as Decimal
    fingerprint_id: str     # optional biometric device enrollment ID


@dataclass
class ParsedEmployeeRoster:
    employees: list[ParsedEmployee] = field(default_factory=list)
    parser_warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Excel cell-coordinate helpers  (identical to students_xlsx.py)
# ---------------------------------------------------------------------------

_COL_RE = re.compile(r"([A-Z]+)(\d+)")


def _split_ref(ref: str) -> tuple[str, int]:
    m = _COL_RE.match(ref)
    if not m:
        return ("", 0)
    return (m.group(1), int(m.group(2)))


def _col_index(letters: str) -> int:
    n = 0
    for c in letters:
        n = n * 26 + (ord(c) - ord("A") + 1)
    return n - 1


def _read_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    try:
        data = zf.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    root = ET.fromstring(data)
    out: list[str] = []
    for si in root.findall(f"{NS}si"):
        text = "".join(t.text or "" for t in si.iter(f"{NS}t"))
        out.append(text)
    return out


def _read_first_sheet(zf: zipfile.ZipFile) -> ET.Element:
    for candidate in ("xl/worksheets/sheet1.xml",):
        try:
            return ET.fromstring(zf.read(candidate))
        except KeyError:
            continue
    for name in zf.namelist():
        if name.startswith("xl/worksheets/") and name.endswith(".xml"):
            return ET.fromstring(zf.read(name))
    raise ValueError("No worksheet found in xlsx")


def _cell_value(cell: ET.Element, shared: list[str]) -> str:
    t = cell.get("t")
    v = cell.find(f"{NS}v")
    if t == "s":
        if v is not None and v.text and v.text.isdigit():
            idx = int(v.text)
            if 0 <= idx < len(shared):
                return shared[idx]
        return ""
    if t == "inlineStr":
        is_node = cell.find(f"{NS}is")
        if is_node is None:
            return ""
        return "".join(tn.text or "" for tn in is_node.iter(f"{NS}t"))
    return (v.text or "").strip() if v is not None else ""


def _row_to_dict(row: ET.Element, shared: list[str]) -> dict[int, str]:
    out: dict[int, str] = {}
    for c in row.findall(f"{NS}c"):
        ref = c.get("r") or ""
        letters, _ = _split_ref(ref)
        col = _col_index(letters)
        out[col] = _cell_value(c, shared)
    return out


# ---------------------------------------------------------------------------
# Header detection
# ---------------------------------------------------------------------------

def _strip_accents(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", s)
        if not unicodedata.combining(c)
    )


def _norm_header(s: str) -> str:
    return re.sub(r"\s+", " ", _strip_accents(s).strip().lower())


def _resolve_header(raw: str) -> str | None:
    """
    Map a raw header cell string to a canonical field name.

    Handles both simple headers (e.g. ``"Nom"``) and compound bilingual
    headers produced by the import template (e.g. ``"Nom / Last Name"``).
    Each slash-separated token is tried independently; the first alias match
    wins.  Returns ``None`` when no token matches any alias.
    """
    # Try the full normalised string first (backwards-compatible)
    normed = _norm_header(raw)
    if normed in HEADER_ALIASES:
        return HEADER_ALIASES[normed]
    # Then try each individual slash-separated token
    for token in normed.split("/"):
        token = token.strip()
        if token in HEADER_ALIASES:
            return HEADER_ALIASES[token]
    return None


# Maps normalised header text → canonical field name
HEADER_ALIASES: dict[str, str] = {
    # last name
    "nom":            "nom",
    "name":           "nom",
    "last name":      "nom",
    "last_name":      "nom",
    "famille":        "nom",
    # first name
    "prenom":         "prenom",
    "prénom":         "prenom",
    "first name":     "prenom",
    "first_name":     "prenom",
    # job title
    "poste":          "job_title",
    "job title":      "job_title",
    "job_title":      "job_title",
    "titre":          "job_title",
    "fonction":       "job_title",
    "title":          "job_title",
    # employee id / matricule
    "matricule":      "matricule",
    "id":             "matricule",
    "employee id":    "matricule",
    "emp id":         "matricule",
    "employee_id":    "matricule",
    # guard flag
    "est gardien":    "is_guard",
    "garde":          "is_guard",
    "is guard":       "is_guard",
    "gardien":        "is_guard",
    "guard":          "is_guard",
    # salary
    "salaire":        "monthly_salary",
    "salary":         "monthly_salary",
    "salaire mensuel": "monthly_salary",
    "monthly salary": "monthly_salary",
    "monthly_salary": "monthly_salary",
    # fingerprint
    "empreinte":      "fingerprint_id",
    "fingerprint":    "fingerprint_id",
    "fingerprint id": "fingerprint_id",
    "fingerprint_id": "fingerprint_id",
    "id empreinte":   "fingerprint_id",
}


def _parse_bool(raw: str) -> bool:
    """Interpret common truthy strings as True."""
    return raw.strip().lower() in {"oui", "yes", "1", "true", "vrai", "o"}


# ---------------------------------------------------------------------------
# Main parser entry point
# ---------------------------------------------------------------------------

def parse_employee_roster(xlsx_bytes: bytes) -> ParsedEmployeeRoster:
    """
    Parse an employee-roster .xlsx into a ParsedEmployeeRoster.

    Raises ``ValueError`` if the file is not valid xlsx or has no recognisable
    header row. Per-row issues are collected in ``parser_warnings``.

    Required columns: Nom, Prénom.
    All other columns are optional.
    """
    try:
        zf = zipfile.ZipFile(BytesIO(xlsx_bytes))
    except zipfile.BadZipFile as e:
        raise ValueError(f"File is not a valid .xlsx: {e}") from e

    with zf:
        shared = _read_shared_strings(zf)
        sheet  = _read_first_sheet(zf)

    rows = sheet.findall(f"{NS}sheetData/{NS}row")

    rows_by_index: dict[int, dict[int, str]] = {}
    for r in rows:
        try:
            ridx = int(r.get("r") or 0)
        except ValueError:
            continue
        rows_by_index[ridx] = _row_to_dict(r, shared)

    # Scan rows 1..15 for a header row containing at least "nom" and "prenom"
    header_ridx: Optional[int] = None
    header_map: dict[str, int] = {}  # canonical_name → col index

    for ridx in range(1, 16):
        cells = rows_by_index.get(ridx)
        if not cells:
            continue
        canonical: dict[str, int] = {}
        for col, v in cells.items():
            if not v:
                continue
            field = _resolve_header(v)
            if field:
                canonical[field] = col
        if "nom" in canonical and "prenom" in canonical:
            header_ridx = ridx
            header_map  = canonical
            break

    if header_ridx is None:
        raise ValueError(
            "Could not locate the employee-roster header row "
            "(expected columns Nom and Prénom within the first 15 rows)."
        )

    warnings: list[str] = []
    employees: list[ParsedEmployee] = []

    col_nom         = header_map.get("nom")
    col_prenom      = header_map.get("prenom")
    col_job_title   = header_map.get("job_title")
    col_matricule   = header_map.get("matricule")
    col_is_guard    = header_map.get("is_guard")
    col_salary      = header_map.get("monthly_salary")
    col_fingerprint = header_map.get("fingerprint_id")

    if col_nom is None or col_prenom is None:
        raise ValueError("Header row found but Nom/Prénom columns are missing.")

    for ridx in sorted(rows_by_index):
        if ridx <= header_ridx:
            continue
        cells  = rows_by_index[ridx]
        nom    = (cells.get(col_nom)    or "").strip()
        prenom = (cells.get(col_prenom) or "").strip()

        if not nom and not prenom:
            continue  # blank row — silently skip
        if not nom or not prenom:
            warnings.append(f"Row {ridx}: missing nom or prénom — skipped.")
            continue

        employees.append(ParsedEmployee(
            row_number   = ridx,
            nom          = nom,
            prenom       = prenom,
            job_title    = (cells.get(col_job_title)   or "").strip() if col_job_title   is not None else "",
            matricule    = (cells.get(col_matricule)   or "").strip() if col_matricule   is not None else "",
            is_guard     = _parse_bool(cells.get(col_is_guard)    or "") if col_is_guard    is not None else False,
            monthly_salary = (cells.get(col_salary)   or "").strip() if col_salary      is not None else "",
            fingerprint_id = (cells.get(col_fingerprint) or "").strip() if col_fingerprint is not None else "",
        ))

    return ParsedEmployeeRoster(employees=employees, parser_warnings=warnings)