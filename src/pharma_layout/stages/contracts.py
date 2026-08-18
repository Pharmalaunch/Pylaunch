"""What each group hands the next, stated once and checked at the door.

The three artifact groups communicate through files and nothing else. That is
what lets any of them run alone -- against a workbook a previous run wrote, one
somebody hand-edited, or one a different tool produced entirely. The cost is
that a file arriving from outside cannot be trusted the way a value passed in
memory can, so this module states what each file has to carry and checks it
before the stage does any work.

**Each contract is a union, not one reader's opinion.** Every file crossing a
group boundary has two independent readers, written years apart against
different libraries:

* ``Equipment_Matrix_2.xlsx`` is read by :func:`matrix.combine.combine` with
  openpyxl for group 2, and by :mod:`ingest.sources` with pandas for group 3 --
  the latter carrying its own copies of the tab names, prefix-matched.
* ``Vendor_List.xlsx`` is read by ``ingest.sources._vendor_rows`` for group 3
  and by ``tiers.source._vendor_rows`` for the tier model.

A replacement for either producing group must satisfy *both* of its consumers,
so the assertion is over the union of what both need. This module sits last in
the import order precisely so it can see both sides at once; nothing else in the
tree is allowed to.

**A contract states the join, not the whole sheet.** Both vendor readers are
tolerant by design -- they map whatever headers they recognise and ignore the
rest, so a missing column produces no error and no rows. That silence is the
failure this exists to convert into a sentence. What is required here is what
the join needs to match on and what the downstream actually consumes; extra
columns are always welcome.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Final
from zipfile import BadZipFile

from openpyxl import load_workbook

from pharma_layout.errors import StageContractError
from pharma_layout.ingest.sources import COMBINED_SHEET, MASTER_SHEET
from pharma_layout.matrix.combine import (
    COMBINED_TAB,
    FULL_TAB,
    KEY_COLUMNS,
    SOURCE_TABS,
    SUMMARY_TAB,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.model.dim import DimFormatter
    from pharma_layout.model.fdm import FacilityDataModel
    from pharma_layout.model.units import Scale
    from pharma_layout.vendor.filler import FillReport, Transport

__all__ = [
    "EM2_TABS",
    "VENDOR_JOIN_COLUMNS",
    "VENDOR_PAYLOAD_COLUMNS",
    "FacilityInputs",
    "FacilityResult",
    "MatrixInputs",
    "MatrixResult",
    "VendorInputs",
    "VendorResult",
    "assert_em2",
    "assert_source_workbook",
    "assert_vendor_list",
]

#: The three tabs a Step 2 workbook carries. Group 2 finds them by exact name
#: (:data:`matrix.combine.SOURCE_TABS`) and group 3 by lowercase prefix
#: (:data:`ingest.sources.MASTER_SHEET`), so a file satisfying only one of the
#: two reads as empty to the other rather than as broken.
EM2_TABS: Final[tuple[str, ...]] = (COMBINED_TAB, FULL_TAB, SUMMARY_TAB)

#: What identifies a row now that §4.3 no longer puts a drug on it. A row here
#: is a machine, not a drug -- the same machine serving three products is one
#: row -- so nothing on the row itself says which demand it was sized against;
#: only the matrix line it was copied from does. ``sequence number`` carries
#: that line, and ``option``/``manufacturing process name`` narrow it to the
#: operation this row prices. A vendor list missing any of these joins to
#: nothing -- silently, in both readers -- which is the defect this contract
#: exists to name.
VENDOR_JOIN_COLUMNS: Final[tuple[str, ...]] = (
    "sequence number",
    "option",
    "manufacturing process name",
)

#: What the downstream reads off a matched row. Absent, the facility is built
#: and the report written with every vendor field blank -- a package that looks
#: finished and states nothing.
VENDOR_PAYLOAD_COLUMNS: Final[tuple[str, ...]] = (
    "equipment model name",
    "equipment manufacturer",
    "equipment cost (inr)",
    "choice",
)


# ------------------------------------------------------------------ records


@dataclass(frozen=True, slots=True)
class MatrixInputs:
    """Group 1's inputs. One path, and the operating day it expands against."""

    source: Path
    operating_hours: int = 24


@dataclass(frozen=True, slots=True)
class MatrixResult:
    """What group 1 wrote, and what grouping did.

    ``em1`` is ``None`` where the input already stood past Step 1 -- a run
    entered at an existing Equipment Matrix does not rewrite one, and naming a
    path it did not produce would send a reader looking for it.
    """

    em2: Path
    entry: str
    processed: int
    groups: int
    em1: Path | None = None

    @property
    def artifacts(self) -> tuple[Path, ...]:
        return (self.em1, self.em2) if self.em1 is not None else (self.em2,)


@dataclass(frozen=True, slots=True)
class VendorInputs:
    """Group 2's inputs.

    ``transport`` is the whole of the network surface: absent, the run is
    offline and reads whatever the cache already holds.
    """

    em2: Path
    cache: Path | None = None
    transport: Transport | None = None
    transport_name: str = "unfilled"
    refresh: bool = False
    with_options_report: bool = True
    oee: Decimal = Decimal("0.85")
    working_days: int = 300
    operating_hours: int = 24


@dataclass(frozen=True, slots=True)
class VendorResult:
    """What group 2 wrote, and how much of it the cache could answer."""

    vendor_list: Path
    cache: Path
    rows: int
    answered: int
    enriched: tuple[Path, ...] = ()
    options_report: Path | None = None
    fill: FillReport | None = None
    unanswered: tuple[str, ...] = ()

    @property
    def artifacts(self) -> tuple[Path, ...]:
        written: tuple[Path, ...] = (self.vendor_list,)
        if self.cache.is_file():
            written = (*written, self.cache)
        if self.options_report is not None:
            written = (*written, self.options_report)
        return (*written, *self.enriched)


@dataclass(frozen=True, slots=True)
class FacilityInputs:
    """Group 3's inputs.

    ``vendor_list`` absent is ordinary rather than exceptional: the two matrix
    tabs are enough to build a facility, and group 2 has not necessarily run.
    """

    em2: Path
    vendor_list: Path | None = None
    option: str | None = None
    vendor_choice: str = "1"
    sheet: str | None = None
    strict: bool = False
    allow_fail: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FacilityResult:
    """What group 3 wrote, and the model the deferred planning group reads.

    ``scale`` and ``formatter`` travel with the model rather than being derived
    again by whoever consumes it. Both are pure functions of the config, so a
    second derivation would agree -- until one caller passed a different config,
    at which point the planning documents would describe a building measured
    differently from the one that was drawn.
    """

    artifacts: tuple[Path, ...]
    model: FacilityDataModel
    scale: Scale
    formatter: DimFormatter
    rooms: int
    corridors: int
    blocking: tuple[str, ...] = field(default_factory=tuple)


# --------------------------------------------------------------- validators


def assert_source_workbook(path: Path) -> None:
    """Group 1's input opens as a workbook with at least one sheet.

    Deliberately the loosest of the three: the entry point accepts a drugs
    list, an Equipment Matrix or a Step 2 workbook, and which one it is gets
    decided by reading the sheet names rather than asserted here.
    """
    _names(path, "the drugs list or Equipment Matrix")


def assert_em2(path: Path) -> None:
    """The Step 2 workbook carries what both of its readers look for.

    Group 2 resolves the tab by exact name and group 3 by lowercase prefix, so
    both spellings are checked. The grouping columns are checked on the
    combined tab because that is the tab group 2 reads and the one whose
    columns define what a machine is.
    """
    names = _names(path, "the Step 2 workbook")
    folded = {name.strip().casefold() for name in names}

    missing_tabs = [tab for tab in EM2_TABS if tab.strip().casefold() not in folded]
    if missing_tabs:
        raise StageContractError(
            "E-STG-001",
            f"{path.name} is not a Step 2 workbook: it has no "
            f"{', '.join(repr(tab) for tab in missing_tabs)} tab.",
            remediation="Group 2 and group 3 both read this file. Produce it with "
            "`pharmalayout matrix <drugs> --out <dir>`, or supply a workbook carrying "
            f"all three of {', '.join(repr(tab) for tab in EM2_TABS)}.",
            context={"path": str(path), "tabs_present": ", ".join(sorted(names))},
        )

    # Group 3 matches by prefix rather than by the exact spelling, so a tab
    # named for group 2 alone reads as absent there rather than as wrong.
    for prefix in (MASTER_SHEET, COMBINED_SHEET):
        if not any(name.startswith(prefix) for name in folded):
            raise StageContractError(
                "E-STG-002",
                f"{path.name} has no sheet whose name starts with {prefix!r}.",
                remediation="Group 3 finds its sheets by lowercase prefix, not by exact "
                "name. Renaming a tab breaks that reader while leaving group 2's working.",
                context={"path": str(path), "tabs_present": ", ".join(sorted(names))},
            )

    _assert_columns(
        path,
        sheet=next(n for n in names if n.strip().casefold() == COMBINED_TAB.casefold()),
        required=KEY_COLUMNS,
        code="E-STG-003",
        why="Grouping is defined by these five columns; without them no two records "
        "can be judged the same machine.",
    )


def assert_vendor_list(path: Path) -> None:
    """The Vendor List carries the join keys and the fields downstream reads.

    Both readers are tolerant -- an unrecognised header is skipped, and a
    missing one yields no rows rather than an error. So a vendor list without
    ``Sequence Number`` produces a facility with no vendor data and no
    complaint, which is the outcome this turns into a sentence.
    """
    header = _header(path, "the Vendor List")
    folded = {cell.strip().casefold() for cell in header}

    for group, code, why in (
        (VENDOR_JOIN_COLUMNS, "E-STG-004", "Both vendor readers match rows on these; "
         "without them the join silently yields nothing."),
        (VENDOR_PAYLOAD_COLUMNS, "E-STG-005", "These are what the facility and the "
         "options report read off a matched row."),
    ):
        missing = [name for name in group if name not in folded]
        if missing:
            raise StageContractError(
                code,
                f"{path.name} has no {', '.join(repr(name) for name in missing)} column.",
                remediation=f"{why} Produce the file with `pharmalayout vendors <matrix> "
                "--out <dir>`, or add the column.",
                context={"path": str(path), "headers": ", ".join(header)},
            )


# ---------------------------------------------------------------- internals


def _names(path: Path, what: str) -> tuple[str, ...]:
    """Sheet names, or a contract error naming the file rather than the reader."""
    if not path.is_file():
        raise StageContractError(
            "E-STG-006",
            f"No such file: {path}",
            remediation=f"Check the path to {what}.",
            context={"path": str(path)},
        )
    try:
        workbook = load_workbook(path, read_only=True)
        names = tuple(str(name) for name in workbook.sheetnames)
        workbook.close()
    except (OSError, ValueError, BadZipFile) as exc:
        raise StageContractError(
            "E-STG-007",
            f"{path.name} could not be opened as a workbook.",
            remediation="Supply an .xlsx or .xlsm file saved by Excel or by this tool.",
            context={"path": str(path), "reason": str(exc)[:120]},
        ) from exc
    if not names:
        raise StageContractError(
            "E-STG-008",
            f"{path.name} holds no worksheets.",
            remediation=f"Supply {what} with at least one sheet.",
            context={"path": str(path)},
        )
    return names


def _header(path: Path, what: str) -> tuple[str, ...]:
    """The first row of the first sheet, as text."""
    _names(path, what)
    workbook = load_workbook(path, data_only=True, read_only=True)
    sheet = workbook.worksheets[0]
    first = next(sheet.iter_rows(values_only=True), None)
    workbook.close()
    if first is None:
        raise StageContractError(
            "E-STG-009",
            f"{path.name} is empty: no header row.",
            remediation=f"{what} needs a header row and at least one data row.",
            context={"path": str(path)},
        )
    return tuple("" if cell is None else str(cell) for cell in first)


def _assert_columns(
    path: Path, *, sheet: str, required: tuple[str, ...], code: str, why: str
) -> None:
    workbook = load_workbook(path, data_only=True, read_only=True)
    first = next(workbook[sheet].iter_rows(values_only=True), None)
    workbook.close()
    header = () if first is None else tuple("" if c is None else str(c) for c in first)
    folded = {cell.strip().casefold() for cell in header}
    missing = [name for name in required if name.strip().casefold() not in folded]
    if missing:
        raise StageContractError(
            code,
            f"{path.name} sheet {sheet!r} has no "
            f"{', '.join(repr(name) for name in missing)} column.",
            remediation=f"{why} Produce the file with `pharmalayout matrix <drugs> "
            "--out <dir>`, or add the column.",
            context={"path": str(path), "sheet": sheet, "headers": ", ".join(header)},
        )


def entry_tabs() -> tuple[str, ...]:
    """The tab names a flat Equipment Matrix may carry, for a caller's message."""
    return SOURCE_TABS
