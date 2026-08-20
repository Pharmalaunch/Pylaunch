"""Step 2 §10 -- writing a combined workbook is releasing one.

`combine.write_sheets` puts bytes on disk. §10 calls that a *release*, and
attaches a condition to it: "Run A1-A13 in memory ... before writing", and
"A1-A12 are blocking. Do not release PASS until corrected." Those two sentences
make gating part of what writing means, not a step beside it.

This module exists because the gate cannot live in `combine`. §10's assertions
read the workbook's three tabs by name, so `matrix.assertions` imports
`matrix.combine` for those names -- and `combine` importing the assertions back
is a cycle. One module above both is where the two meet.

It also exists because *every* writer has to pass through it. The gate was wired
into the chain first and left three other paths -- the `combine` command, the
desktop app, and any future caller -- writing a Step 2 workbook nobody asked §10
about, which a later stage would then read as if it had. A function named for
the thing it does is harder to route around than a rule somebody has to
remember.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from openpyxl import load_workbook

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.assertions import BLOCKING, check_all, refuse_on_blocking
from pharma_layout.matrix.combine import sheets, write_sheets

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from pharma_layout.matrix.assertions import Assertion
    from pharma_layout.matrix.combine import Combined
    from pharma_layout.report.xlsx import Sheet

__all__ = ["SUCCESS_TEXT", "Release", "release", "write_release"]

#: §12's release sentence, verbatim, released "only after all blocking
#: assertions pass" -- which is what makes it a consequence of the gate rather
#: than a string a caller prints beside it. :func:`write_release` returns it and
#: nothing else constructs it, so a run that was refused cannot report it.
SUCCESS_TEXT: Final = (
    "Plant-level Combined Equipment Matrix generated from the supplied input. "
    "Stable equipment identity, GMP shareability, capacity-integrity, "
    "product-level traceability and workbook assertions passed."
)

#: §11 step 9's "stable IDs", and the two columns its "capacity math" is. Read
#: back off the file and compared with what was judged -- the values a purchase
#: order is placed against, and the ones a reader would have no way to know had
#: moved.
_TAB_ONE_VERIFIED: Final = (
    "Sequence Number",
    "Equipment Requirement ID",
    "Option (1/2/3)",
    "Configuration Variant",
    "Conceptual Number of Equipment Required",
    "Capacity Calculation Status",
)


@dataclass(frozen=True, slots=True)
class Release:
    """§11 step 9's return: "the .xlsx plus concise PASS/FAIL"."""

    path: Path
    assertions: tuple[Assertion, ...]
    text: str

    @property
    def warnings(self) -> tuple[Assertion, ...]:
        """The non-blocking assertions that failed.

        A13 is the only one that can be here, and a release with it failing is
        still a release -- §10's halt rule makes A1-A12 blocking and stops
        short of it. But "PASS, and the Summary is short a count" is two facts,
        and a caller that reported only the first would be doing what A13
        exists to prevent one level up.
        """
        return tuple(a for a in self.assertions if a.aid not in BLOCKING and not a.passed)


def release(
    result: Combined, *, rules: Mapping[str, Any] | None = None
) -> tuple[tuple[Sheet, ...], tuple[Assertion, ...]]:
    """The three tabs, judged and cleared to be written, and what §10 found.

    Separate from writing them so a caller that wants the tabs themselves -- a
    report, a preview, a test -- gets the same judgement as one that wants a
    file, rather than the unjudged tabs `sheets` returns. The results travel
    with the tabs because §11 step 9 returns them: A13 can fail without
    blocking, and a release that dropped that on the floor would report a PASS
    it cannot fully stand behind.
    """
    built = sheets(result, rules=rules)
    found = check_all(built)
    refuse_on_blocking(found)
    return built, found


def write_release(
    result: Combined, path: Path, *, rules: Mapping[str, Any] | None = None
) -> Release:
    """Judge the workbook, write the tabs that were judged, then read it back.

    §11 step 9: "Write the workbook once, reopen/read it at most once, verify
    sheet names/row counts/headers/stable IDs/capacity math/nonzero status, and
    return the .xlsx plus concise PASS/FAIL."

    The tabs written are the objects judged, not a second build: `sheets` is a
    pure function of its two arguments and would return an identical workbook
    today, and one edit away from a file nobody checked.

    **The read-back is not redundant with §10.** Every one of the thirteen runs
    over `Sheet` objects, so a writer that dropped a row, truncated a header or
    shifted a column would pass all thirteen and ship the damage -- nothing had
    looked at the file. This codebase has met exactly that once already, in the
    vendor overlay: rows one cell short of their header, which openpyxl pads
    rather than refusing, so every value read back one column early instead of
    raising.
    """
    built, found = release(result, rules=rules)
    written = write_sheets(built, path)
    _verify_written(built, written)
    return Release(path=written, assertions=found, text=SUCCESS_TEXT)


def _verify_written(built: Sequence[Sheet], path: Path) -> None:
    """§11 step 9's read-back. Once, and against what was judged.

    Reopened `data_only` because §3.3 writes static values and a workbook that
    came back with a formula in it would be a different file from the one that
    was cleared.
    """
    book = load_workbook(path, data_only=True)
    try:
        _refuse_unless(
            book.sheetnames == [sheet.title for sheet in built],
            "sheet names",
            f"the file carries {book.sheetnames}",
        )
        for sheet in built:
            rows = [row for row in book[sheet.title].iter_rows(values_only=True) if any(row)]
            _verify_sheet(sheet, rows)
    finally:
        book.close()


def _verify_sheet(sheet: Sheet, rows: Sequence[tuple[object, ...]]) -> None:
    """One tab, as written, against the same tab as judged."""
    header = [_text(cell) for cell in rows[0]] if rows else []
    _refuse_unless(
        header == [_text(name) for name in sheet.columns],
        f"{sheet.title!r} headers",
        f"the file carries {len(header)} column(s) beginning {header[:3]}",
    )
    body = [row for row in rows[1:]]
    _refuse_unless(
        len(body) == len(sheet.rows),
        f"{sheet.title!r} row count",
        f"{len(sheet.rows)} row(s) were judged and {len(body)} were written",
    )
    # §11 step 9's nonzero status: a tab that was judged with rows and came
    # back empty is the workbook-shaped nothing A12 exists to refuse, arriving
    # by a route A12 cannot see.
    _refuse_unless(
        bool(body) == bool(sheet.rows),
        f"{sheet.title!r} nonzero status",
        "the tab was written empty" if sheet.rows else "the tab was written with rows",
    )
    for column in _TAB_ONE_VERIFIED:
        at = next((n for n, name in enumerate(sheet.columns) if _text(name) == column), None)
        if at is None:
            continue
        judged = [_text(row[at]) for row in sheet.rows]
        written = [_text(row[at]) if at < len(row) else "" for row in body]
        _refuse_unless(
            judged == written,
            f"{sheet.title!r} {column}",
            f"{sum(1 for a, b in zip(judged, written, strict=False) if a != b)} cell(s) differ",
        )


def _text(cell: object) -> str:
    return "" if cell is None else str(cell).strip()


def _refuse_unless(held: bool, what: str, detail: str) -> None:
    if held:
        return
    raise MatrixError(
        "E-MTX-027",
        f"The workbook that was written is not the one that was judged: {what} -- {detail}.",
        remediation="§11 step 9 reopens the file and verifies it against the tabs "
        "§10 cleared. A difference here is a writer defect, not an input one: the "
        "assertions run over objects in memory and cannot see the bytes.",
        context={"check": what},
    )
