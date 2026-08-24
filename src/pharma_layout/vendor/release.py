"""Step 3 §17 steps 14-16 -- writing a Vendor/Model Choice Matrix is releasing one.

§17 step 14 runs the assertions in memory; step 15 writes once, reopens once and
verifies; step 16 returns the workbook plus a concise PASS/PARTIAL/FAIL. Those
three are one operation, and this module is it -- which is what makes an ungated
write impossible to reach for by accident.

**The read-back is not redundant with §16.** All twenty-five assertions run over
row tuples, so a writer that dropped a row, truncated a header or shifted a
column would pass every one of them and ship the damage. `matrix/release.py`
exists for the same reason and this mirrors it deliberately: two stages that
verify their output differently are two stages a reader has to learn twice.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from openpyxl import load_workbook

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.combine import write_sheets
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.report.xlsx import Sheet
from pharma_layout.vendor.assertions import Assertion, check_all, release_text
from pharma_layout.vendor.options import OPTION_COLUMNS, option_rows
from pharma_layout.vendor.runsummary import RUN_SUMMARY_COLUMNS, summary_rows

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pathlib import Path

    from pharma_layout.config.resolved import ResolvedConfig
    from pharma_layout.vendor.vendors import VendorCache

__all__ = [
    "RUN_SUMMARY_TAB",
    "VENDOR_OPTIONS_TAB",
    "VendorRelease",
    "write_vendor_release",
]

#: §1 and §15 fix both spellings exactly: "exactly two sheets named Vendor
#: Options and Run Summary".
VENDOR_OPTIONS_TAB: Final = "Vendor Options"
RUN_SUMMARY_TAB: Final = "Run Summary"


@dataclass(frozen=True, slots=True)
class VendorRelease:
    """§17 step 16's return: the .xlsx plus a concise PASS/PARTIAL/FAIL."""

    path: Path
    assertions: tuple[Assertion, ...]
    text: str
    #: The Vendor Options rows as they were written, in §15's column order.
    #: Carried because the chain reports counts off them and the options report
    #: reads them -- re-deriving either from the file would be a second reading
    #: of a workbook this stage already holds in memory.
    rows: tuple[tuple[object, ...], ...] = ()


def write_vendor_release(
    em2: Path,
    cache: VendorCache,
    path: Path,
    *,
    config: ResolvedConfig | None,
) -> VendorRelease:
    """Build both sheets, assert over them, write them, and read them back."""
    source = read_plant(em2)
    rows = option_rows(source, cache, config=config)
    found = check_all(source, rows)
    built = (
        Sheet(
            title=VENDOR_OPTIONS_TAB,
            columns=OPTION_COLUMNS,
            rows=[list(row) for row in rows],
        ),
        Sheet(
            title=RUN_SUMMARY_TAB,
            columns=RUN_SUMMARY_COLUMNS,
            rows=summary_rows(source, rows, assertions=found, cache=cache),
        ),
    )
    written = write_sheets(built, path)
    _verify(built, written)
    return VendorRelease(
        path=written, assertions=found, text=release_text(found, rows=rows), rows=rows
    )


def _verify(built: tuple[Sheet, ...], path: Path) -> None:
    """§17 step 15's read-back. Once, and against what was judged."""
    book = load_workbook(path, data_only=True)
    try:
        if book.sheetnames != [sheet.title for sheet in built]:
            _refuse("sheet names", f"the file carries {book.sheetnames}")
        for sheet in built:
            rows = [row for row in book[sheet.title].iter_rows(values_only=True) if any(row)]
            header = [_text(cell) for cell in rows[0]] if rows else []
            if header != [_text(name) for name in sheet.columns]:
                _refuse(f"{sheet.title!r} headers", f"{len(header)} column(s) written")
            if len(rows[1:]) != len(sheet.rows):
                _refuse(
                    f"{sheet.title!r} row count",
                    f"{len(sheet.rows)} judged, {len(rows[1:])} written",
                )
    finally:
        book.close()


def _text(cell: object) -> str:
    return "" if cell is None else str(cell).strip()


def _refuse(what: str, detail: str) -> None:
    raise MatrixError(
        "E-MTX-034",
        f"The Vendor Options workbook written is not the one that was judged: "
        f"{what} -- {detail}.",
        remediation="§17 step 15 reopens the file and verifies it against the sheets "
        "§16 judged. A difference here is a writer defect, not an input one: the "
        "assertions run over rows in memory and cannot see the bytes.",
        context={"check": what},
    )
