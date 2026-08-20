"""Step 2 -- reading a built three-tab workbook back.

The gate set in :mod:`pharma_layout.matrix.checks` judges a workbook it is
handed rather than the run that produced it, so it needs a way to ask that
workbook questions: which sheet is Tab 1, where is a column, what does a Tab-1
row cite. That is all this module is.

**A missing sheet is a state, not an error.** `tab1` or `tab2` being `None` is
exactly what A12 exists to report, so nothing here raises on it -- every
accessor answers `None` and lets the caller say it cannot judge.

**Nothing reads a column by position.** §1 forbids fixed column letters, and
the reader that resolved `Equipment Category` by index would misread the first
workbook that carried one extra column.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from pharma_layout.matrix.combine import COMBINED_TAB, FULL_TAB, SUMMARY_TAB
from pharma_layout.report.xlsx import Sheet

__all__ = ["SOURCE_IDS", "Read", "column_at", "fold", "number", "read", "split", "text", "value"]

#: §9's join, shared with `plant.py` and `combine.py`.
DELIMITER: Final = " ; "

#: §7's Tab-1 column naming the Tab-2 records a requirement was built from.
#: Named here because :meth:`Read.cited` is what follows it.
SOURCE_IDS: Final = "Source Record IDs"

def text(cell: object) -> str:
    return "" if cell is None else str(cell).strip()


def fold(cell: object) -> str:
    return " ".join(text(cell).split()).casefold()


def number(cell: object) -> float | None:
    """A cell as a number, or `None` where it is not one. Thousands separators
    are dropped: a spreadsheet writes 33,000 and means the number."""
    try:
        return float(text(cell).replace(",", ""))
    except ValueError:
        return None


def sheet_of(sheets: Sequence[Sheet], title: str) -> Sheet | None:
    return next((s for s in sheets if fold(s.title) == fold(title)), None)


def column_at(columns: Sequence[str], name: str) -> int | None:
    wanted = fold(name)
    return next((n for n, header in enumerate(columns) if fold(header) == wanted), None)


def value(row: Sequence[object], position: int | None) -> str:
    return "" if position is None or position >= len(row) else text(row[position])


def split(cell: object) -> list[str]:
    return [part for part in (p.strip() for p in text(cell).split(DELIMITER)) if part]


@dataclass(frozen=True, slots=True)
class Read:
    """The workbook as the checkers need it: three tabs and their headers.

    Assembled once. `tab1` or `tab2` being `None` is a real state -- A12 is the
    assertion that reports it -- so every other checker starts by saying it
    cannot judge rather than by assuming a sheet is there.
    """

    sheets: Sequence[Sheet]
    tab1: Sheet | None
    tab2: Sheet | None
    summary: Sheet | None

    def tab1at(self, name: str) -> int | None:
        return None if self.tab1 is None else column_at(self.tab1.columns, name)

    def sourceat(self, name: str) -> int | None:
        """A Tab-2 column's position, which is one past the source matrix's own
        because §8 prepends the Source Record ID."""
        return None if self.tab2 is None else column_at(self.tab2.columns, name)

    def by_id(self) -> dict[str, Sequence[object]]:
        """Tab 2's rows keyed by Source Record ID, for the checks that read a
        Tab-1 row against the records it cites."""
        if self.tab2 is None:
            return {}
        return {text(row[0]): row for row in self.tab2.rows if row and text(row[0])}

    def cited(self, row: Sequence[object]) -> list[Sequence[object]]:
        records = self.by_id()
        cited = split(value(row, self.tab1at(SOURCE_IDS)))
        return [records[sid] for sid in cited if sid in records]


def read(sheets: Sequence[Sheet]) -> Read:
    return Read(
        sheets=sheets,
        tab1=sheet_of(sheets, COMBINED_TAB),
        tab2=sheet_of(sheets, FULL_TAB),
        summary=sheet_of(sheets, SUMMARY_TAB),
    )


