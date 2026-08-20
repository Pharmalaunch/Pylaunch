"""Step 3 §3 -- input discovery, traceability and single-pass indexing.

Both sheets are located semantically and read once. §3 is explicit that neither
column letters nor row numbers nor workbook position may be depended on, and the
reason is visible in this repo: Step 1 and Step 2 both write three-tab workbooks
whose first sheet is a different thing in each.

**The Source Record IDs are the whole of the product bridge.** §0 keeps Drug
Name, Ingredient and Strength off Tab 1, so a requirement reaches its product
context only by citing the Tab 2 rows it was built from. That is also what makes
the existing vendor cache readable from a plant-level register: `vendors.Context`
needs a Dosage Form, and Tab 2 is where §8 keeps it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from openpyxl import load_workbook

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.combine import COMBINED_TAB, FULL_TAB, SOURCE_RECORD_ID_HEADER
from pharma_layout.vendor.vendors import Context

__all__ = ["PlantSource", "Requirement", "read_plant"]

#: §7's join delimiter, which Tab 1 cites its source records with.
_DELIMITER: Final = ";"

#: §3: "If Configuration Variant is absent, use MAIN."
_MAIN: Final = "MAIN"

#: §3's stable identity. Absent any one of these, §3 says stop rather than
#: invent a grouping -- so this is a refusal list, not a wish list.
_REQUIRED: Final = (
    "Sequence Number",
    "Equipment Requirement ID",
    "Option (1/2/3)",
    "Source Record IDs",
)

#: Tab 1 column -> `Requirement` field. Everything §3 says to compile before
#: research: function, GMP architecture, utilities, environment, and the
#: capacity narrative the sizing is argued from.
_FIELDS: Final[tuple[tuple[str, str], ...]] = (
    ("Sequence Number", "sequence"),
    ("Equipment Requirement ID", "rid"),
    ("Option (1/2/3)", "option"),
    ("Configuration Variant", "variant"),
    ("Manufacturing Stage(s)", "stages"),
    ("Manufacturing Process(es) Served", "processes"),
    ("Equipment Category", "category"),
    ("Equipment Name / Plant Requirement", "name"),
    ("Equipment Function", "function"),
    ("Plant Capacity Requirement / Demand Basis", "demand_basis"),
    ("Conceptual Number of Equipment Required", "conceptual_count"),
    ("Capacity Calculation Status", "capacity_status"),
    ("Automation Level", "automation"),
    ("Material of Construction", "material"),
    ("Cleaning Method", "cleaning"),
    ("SIP Required", "sip"),
    ("CIP Required", "cip"),
    ("Utility Requirements", "utilities"),
    ("HVAC Classification / Design Basis", "hvac"),
    ("Cleanroom Grade", "grade"),
    ("Differential Pressure / Containment Requirement", "pressure"),
    ("Engineering Notes", "notes"),
)


@dataclass(frozen=True, slots=True)
class Requirement:
    """One Tab 1 row: one plant equipment requirement at one Option."""

    sequence: str
    rid: str
    option: str
    variant: str
    stages: str
    processes: str
    category: str
    name: str
    function: str
    demand_basis: str
    conceptual_count: str
    capacity_status: str
    source_record_ids: tuple[str, ...]
    automation: str
    material: str
    cleaning: str
    sip: str
    cip: str
    utilities: str
    hvac: str
    grade: str
    pressure: str
    notes: str

    @property
    def key(self) -> tuple[str, str, str]:
        """§18's join key, minus the Choice that only ranking assigns."""
        return (self.rid, self.option, self.variant)


@dataclass(frozen=True, slots=True)
class PlantSource:
    """Both sheets, read once and indexed the three ways §3 asks for."""

    requirements: tuple[Requirement, ...]
    by_record: Mapping[str, tuple[str, ...]]
    source_columns: tuple[str, ...]

    def context(self, requirement: Requirement) -> Context | None:
        """The cache key for this requirement, through its first cited record.

        `vendors.cache_key` folds five fields, one of which is Dosage Form --
        product identity, which §0 keeps off Tab 1. §3 says to reach product
        context through Source Record IDs, and that is exactly what this is:
        the first cited record's dosage form, which is the same "first member"
        convention `cache_key` documents for a shared machine.

        `None` where the citation names no record this workbook holds. That is
        a Tab 1 and Tab 2 that disagree, and it is A1's to report rather than
        this reader's to paper over with a key built from half the fields.
        """
        at = {name: n for n, name in enumerate(self.source_columns)}
        for sid in requirement.source_record_ids:
            row = self.by_record.get(sid)
            if row is None or "Dosage Form" not in at:
                continue
            return Context(
                category=requirement.category,
                operation=requirement.processes.split(_DELIMITER)[0].strip(),
                function=requirement.function,
                dosage_form=_text(row[at["Dosage Form"]]),
                option=requirement.option,
            )
        return None


def _text(cell: object) -> str:
    return "" if cell is None else str(cell).strip()


def _sheet(book: object, title: str, path: Path) -> str:
    """The sheet whose name matches ``title`` folded, or a refusal.

    Folded and trimmed rather than exact, which is what §3 means by semantic
    matching: a workbook whose tab picked up a trailing space is the same
    workbook.
    """
    for name in book.sheetnames:  # type: ignore[attr-defined]
        if str(name).strip().casefold() == title.strip().casefold():
            return str(name)
    raise MatrixError(
        "E-MTX-033",
        f"{path.name} has no {title!r} sheet.",
        remediation="§3 locates the plant-level and product-level sheets "
        "semantically. This is a Step 2 workbook's tab; run Step 2 first, or "
        "supply a workbook carrying it.",
        context={"path": str(path), "wanted": title},
    )


def _check_source_record_header(tab2: Sequence[Sequence[object] | None], path: Path) -> None:
    """Tab 2's leading column must be the Source Record ID, not merely present.

    `read_plant` indexes every Tab 2 row by its first cell (`by_record`) and
    treats every cell after it as a named column (`source_columns`). Both
    readings lean on `combine.py`'s invariant that :data:`SOURCE_RECORD_ID_HEADER`
    leads that row -- an invariant this file only ever assumed, never checked.
    §3 says stop rather than invent a grouping, and a Tab 2 whose first column
    is something else is exactly that: reading `row[0]` as an id would
    silently index every record by the wrong thing.
    """
    header = _text(tab2[0][0]) if tab2 and tab2[0] else ""
    if header != SOURCE_RECORD_ID_HEADER:
        raise MatrixError(
            "E-MTX-033",
            f"{FULL_TAB!r}'s first column is {header!r}, not "
            f"{SOURCE_RECORD_ID_HEADER!r}.",
            remediation="§3's traceability index keys Tab 2 by its first "
            "column. This is a Step 2 workbook's tab; run Step 2 first, or "
            "supply a workbook carrying it.",
            context={
                "path": str(path),
                "found": header,
                "wanted": SOURCE_RECORD_ID_HEADER,
            },
        )


def read_plant(path: Path) -> PlantSource:
    """§3 -- both sheets, once, indexed by the identities §18 joins on."""
    book = load_workbook(path, data_only=True, read_only=True)
    try:
        tab1 = list(book[_sheet(book, COMBINED_TAB, path)].iter_rows(values_only=True))
        tab2 = list(book[_sheet(book, FULL_TAB, path)].iter_rows(values_only=True))
    finally:
        book.close()

    at = {_text(name): n for n, name in enumerate(tab1[0])} if tab1 else {}
    missing = [name for name in _REQUIRED if name not in at]
    if missing:
        raise MatrixError(
            "E-MTX-033",
            f"{COMBINED_TAB!r} has no {', '.join(repr(n) for n in missing)} column.",
            remediation="§3: stable identity must be exposed or the run stops "
            "with FAIL rather than inventing a grouping. These are the columns "
            "§7 puts on Tab 1 and §18 joins a vendor row by.",
            context={"path": str(path), "missing": ", ".join(missing)},
        )
    _check_source_record_header(tab2, path)

    requirements = tuple(
        _requirement(row, at) for row in tab1[1:] if row and any(row)
    )
    source_columns = tuple(_text(name) for name in tab2[0][1:]) if tab2 else ()
    by_record = {
        _text(row[0]): tuple(_text(cell) for cell in row[1:])
        for row in tab2[1:]
        if row and any(row)
    }
    return PlantSource(
        requirements=requirements, by_record=by_record, source_columns=source_columns
    )


def _field(row: Sequence[object], at: Mapping[str, int], column: str) -> str:
    """One Tab 1 cell, checked in the order §3's identity gate checks it.

    The column must be one the header carries at all -- absent that, there is
    no position to read. Only once it is present does this row's width matter:
    a short row (one padded shorter than the header, e.g. by openpyxl trimming
    trailing blanks) yields "" rather than an `IndexError`.
    """
    if column not in at:
        return ""
    position = at[column]
    if position >= len(row):
        return ""
    return _text(row[position])


def _requirement(row: Sequence[object], at: Mapping[str, int]) -> Requirement:
    values = {field: _field(row, at, column) for column, field in _FIELDS}
    values["variant"] = values["variant"] or _MAIN
    cited = _field(row, at, "Source Record IDs")
    return Requirement(
        source_record_ids=tuple(
            part.strip() for part in cited.split(_DELIMITER) if part.strip()
        ),
        **values,
    )
