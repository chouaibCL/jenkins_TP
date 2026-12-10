# Pure parser for the student-roster Excel template.
#
# The dean's office uses a fixed canvas (cf. the warning at row 4 of every
# file, "Attention: la forme du canevas ne doit pas être modifiée"):
#
#   Row 1: Offre de formation: <specialty name>
#   Row 2: Semestre: <e.g. M_S1>
#   Row 3: Année Académique: <e.g. 2025/2026>
#   Row 4: warning notice
#   Row 5: column headers — N°, Année Bac, Nom, Prénom, Section, Groupe
#   Row 6: subheaders, mostly empty
#   Row 7+: data rows
#
# The parser is built on stdlib only: ``zipfile`` to crack the .xlsx
# (an xlsx is just a ZIP of XML), then ``xml.etree`` for sharedStrings
# and the worksheet. This avoids a hard dependency on openpyxl, which is
# absent from the dev environment.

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
class ParsedStudent:
    row_number: int   # 1-based row number in the source sheet (for error messages)
    annee_bac: str
    nom: str
    prenom: str
    section_label: str  # e.g. "Section 01" — to be normalised by service
    groupe_label: str   # e.g. "Groupe 01"


@dataclass
class ParsedRoster:
    offre_de_formation: str  # specialty name, free text from row 1
    semester_label: str      # e.g. "M_S1"
    academic_year: str       # e.g. "2025/2026"
    students: list[ParsedStudent] = field(default_factory=list)
    parser_warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Excel cell-coordinate helpers
# ---------------------------------------------------------------------------

_COL_RE = re.compile(r"([A-Z]+)(\d+)")


def _split_ref(ref: str) -> tuple[str, int]:
    """Split a cell reference like 'B12' into ('B', 12)."""
    m = _COL_RE.match(ref)
    if not m:
        return ("", 0)
    return (m.group(1), int(m.group(2)))


def _col_index(letters: str) -> int:
    """Convert column letters (A, B, …, Z, AA, …) to a 0-based index."""
    n = 0
    for c in letters:
        n = n * 26 + (ord(c) - ord("A") + 1)
    return n - 1


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def _read_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    """Read xl/sharedStrings.xml into a list indexed by string id."""
    try:
        data = zf.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    root = ET.fromstring(data)
    out: list[str] = []
    for si in root.findall(f"{NS}si"):
        # A <si> can be a single <t> or a sequence of <r><t>...</t></r> runs
        text = "".join(t.text or "" for t in si.iter(f"{NS}t"))
        out.append(text)
    return out


def _read_first_sheet(zf: zipfile.ZipFile) -> ET.Element:
    """Return the worksheet XML root for the workbook's first sheet."""
    # Workbook.xml + its rels tell us the path of the first sheet, but
    # Excel always writes it as xl/worksheets/sheet1.xml in practice.
    # Fall back to any sheet if sheet1.xml is missing.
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
    """Resolve a cell to its display string (handles shared-string indirection)."""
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
    """Return a 0-based-column → text map for one <row>."""
    out: dict[int, str] = {}
    for c in row.findall(f"{NS}c"):
        ref = c.get("r") or ""
        letters, _ = _split_ref(ref)
        col = _col_index(letters)
        out[col] = _cell_value(c, shared)
    return out


# Header detection: the canonical column headers from the template.
# Match case-insensitive, accent-insensitive, allowing minor whitespace drift.
def _strip_accents(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", s)
        if not unicodedata.combining(c)
    )


def _norm_header(s: str) -> str:
    return re.sub(r"\s+", " ", _strip_accents(s).strip().lower())


HEADER_ALIASES = {
    "n°":            "num",
    "n":             "num",
    "annee bac":     "annee_bac",
    "nom":           "nom",
    "prenom":        "prenom",
    "section":       "section",
    "groupe":        "groupe",
    "group":         "groupe",
}


def parse_student_roster(xlsx_bytes: bytes) -> ParsedRoster:
    """
    Parse a student-roster .xlsx into a ParsedRoster.

    Raises ``ValueError`` if the file is not a valid xlsx or if no header
    row is found. Per-row issues (missing nom/prenom etc.) are collected
    in ``parser_warnings`` rather than raising — the operator should see
    them in the preview report.
    """
    try:
        zf = zipfile.ZipFile(BytesIO(xlsx_bytes))
    except zipfile.BadZipFile as e:
        raise ValueError(f"File is not a valid .xlsx: {e}") from e

    with zf:
        shared = _read_shared_strings(zf)
        sheet  = _read_first_sheet(zf)

    rows = sheet.findall(f"{NS}sheetData/{NS}row")

    # Pull the header strings (rows 1-3 contain offre/semestre/année).
    metadata: dict[int, dict[int, str]] = {}
    rows_by_index: dict[int, dict[int, str]] = {}
    for r in rows:
        try:
            ridx = int(r.get("r") or 0)
        except ValueError:
            continue
        cells = _row_to_dict(r, shared)
        rows_by_index[ridx] = cells
        if ridx <= 4:
            metadata[ridx] = cells

    def _meta_value(ridx: int) -> str:
        cells = metadata.get(ridx, {})
        if not cells:
            return ""
        # Concatenate non-empty cells (the canvas sometimes splits the line
        # across two cells on the merged row).
        return " ".join(v for _, v in sorted(cells.items()) if v).strip()

    raw_offre  = _meta_value(1)
    raw_sem    = _meta_value(2)
    raw_year   = _meta_value(3)

    def _strip_prefix(s: str, prefix_re: str) -> str:
        return re.sub(prefix_re, "", s, count=1, flags=re.IGNORECASE).strip()

    offre = _strip_prefix(raw_offre, r"^\s*offre\s+de\s+formation\s*[:\-]\s*")
    sem   = _strip_prefix(raw_sem,   r"^\s*semestre\s*[:\-]\s*")
    year  = _strip_prefix(raw_year,  r"^\s*ann[ée]e\s+acad[ée]mique\s*[:\-]\s*")

    # Find the header row: scan rows 4..10 for a row whose normalised
    # values include "nom" and "prenom". The canvas places it at row 5,
    # but tolerating drift makes this robust to operator-edited copies.
    header_ridx: Optional[int] = None
    header_map: dict[str, int] = {}
    for ridx in range(4, 12):
        cells = rows_by_index.get(ridx)
        if not cells:
            continue
        normalised = {col: _norm_header(v) for col, v in cells.items() if v}
        canonical  = {HEADER_ALIASES[v]: col for col, v in normalised.items() if v in HEADER_ALIASES}
        if "nom" in canonical and "prenom" in canonical:
            header_ridx = ridx
            header_map = canonical
            break

    if header_ridx is None:
        raise ValueError(
            "Could not locate the student-roster header row "
            "(expected columns Nom, Prénom, Section, Groupe near row 5)."
        )

    warnings: list[str] = []
    students: list[ParsedStudent] = []

    col_annee  = header_map.get("annee_bac")
    col_nom    = header_map.get("nom")
    col_prenom = header_map.get("prenom")
    col_sect   = header_map.get("section")
    col_grp    = header_map.get("groupe")

    if col_nom is None or col_prenom is None:
        raise ValueError("Header row found but Nom/Prénom columns are missing.")

    for ridx in sorted(rows_by_index):
        if ridx <= header_ridx + 1:  # skip header + first sub-header row
            continue
        cells = rows_by_index[ridx]
        nom    = (cells.get(col_nom)    or "").strip()
        prenom = (cells.get(col_prenom) or "").strip()
        if not nom and not prenom:
            continue   # blank line — silently skip
        if not nom or not prenom:
            warnings.append(f"Row {ridx}: missing nom or prénom — skipped.")
            continue
        students.append(ParsedStudent(
            row_number    = ridx,
            annee_bac     = (cells.get(col_annee) or "").strip() if col_annee is not None else "",
            nom           = nom,
            prenom        = prenom,
            section_label = (cells.get(col_sect) or "").strip() if col_sect is not None else "",
            groupe_label  = (cells.get(col_grp)  or "").strip() if col_grp  is not None else "",
        ))

    return ParsedRoster(
        offre_de_formation=offre,
        semester_label=sem,
        academic_year=year,
        students=students,
        parser_warnings=warnings,
    )
