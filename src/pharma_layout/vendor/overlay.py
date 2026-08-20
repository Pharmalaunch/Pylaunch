"""Vendor-enriched copies of the two matrices, for a human to read.

Every stage after the vendor list already reads model, maker, cost and rating
from it -- so the matrix's own columns for those stay blank on purpose, and
§5c's priority order says the Vendor List wins when the two disagree.

That is right for the tool and awkward for a reader. Somebody who opens the
matrix expects to see what's in it, and blank cells beside a filled Vendor List
reads as data missing rather than as data deliberately kept in one place.

So this module writes *copies* of the two matrices with the vendor answers
overlaid, next to the originals rather than replacing them. The deterministic
base survives: the same drugs list produces the same Equipment Matrix 1 and 2,
byte for byte, and these are what a reader would print out.

**One choice per row, and it is the first.** A row asks for one machine; the
Vendor List holds two ranked models. Choice 1 is what every downstream stage
already reads, so it is what these show -- offering the second here would be a
second opinion on a decision the rest of the tool has already made.

**A vendor list not yet filled leaves rows blank rather than refusing.** The
overlay is a courtesy; a run without a filled cache still writes the base
workbooks, and this writes what it can. Anything a reader might mistake for a
value that was there and is now missing is preserved with the original's own
blank.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final

from pharma_layout.matrix.combine import (
    KEY_COLUMNS,
    Combined,
    combine,
)
from pharma_layout.matrix.combine import sheets as combined_sheets
from pharma_layout.matrix.identity import source_record_ids
from pharma_layout.report.xlsx import Sheet, serialize_workbook, workbook_of
from pharma_layout.vendor.vendors import CHOICES, VendorCache, contexts_in

__all__ = ["write_enriched_pair", "write_matrix_with_vendors"]

#: The fields the Vendor List provides and the matrix's own columns for them.
#: A single mapping so `write_matrix_with_vendors` and
#: `write_combined_with_vendors` cannot disagree about what "overlay" means.
_OVERLAY: Final[tuple[tuple[str, str], ...]] = (
    ("Equipment Model Name", "model"),
    ("Equipment Manufacturer", "manufacturer"),
    ("Equipment Cost (INR)", "cost_inr"),
    ("Market Rating", "market_rating"),
)

#: Which ranked choice reaches the overlay. Choice 1 -- what every downstream
#: stage reads. Offering the second here would put a decision at every row for
#: which the rest of the tool already has an answer.
_CHOICE: Final = CHOICES[0]


def _with_overlay_columns(columns: tuple[str, ...]) -> tuple[str, ...]:
    """``columns`` plus whichever of :data:`_OVERLAY`'s it does not already have.

    :func:`_overlay` writes a field only where a column of that name exists, so
    a matrix without one drops the value silently -- the cache answered, the
    lookup missed, and nothing said so. §2's forty include neither
    `Equipment Cost (INR)` nor `Market Rating`, and since §2's schema became
    exactly those forty they include no model or manufacturer either, so all
    four of the fields these functions promise had nowhere to go.

    **Appended, never interleaved.** The enriched copy is not a §2 artifact and
    may carry more, but a reader diffing it against the base should find §2's
    forty identical and in order at the front, with what the vendor stage
    learned after them -- rather than two files whose columns have to be matched
    up by name.
    """
    return (*columns, *(name for name, _ in _OVERLAY if name not in columns))


def write_matrix_with_vendors(matrix: Path, cache: VendorCache, out: Path) -> Path:
    """A copy of Equipment Matrix 1 with model, maker, cost and rating filled.

    Written by *reading* the flat matrix and rewriting every row with the four
    overlaid fields set from the cache. Not by re-running Step 1 with the cache
    in scope: Step 1 has no dependency on it and adding one would put the
    matrix's bytes on a file the market can move.
    """
    result = combine(matrix)
    per_row = _model_per_row(result, cache)
    columns = _with_overlay_columns(result.source_columns)
    enriched = [_overlay(row, columns, per_row[position])
                for position, row in enumerate(result.all_rows)]
    sheet = Sheet(title=_source_tab_name(matrix), columns=columns, rows=enriched)
    out.write_bytes(serialize_workbook(workbook_of((sheet,))))
    return out


def write_combined_with_vendors(
    matrix: Path, cache: VendorCache, out: Path, *, rules: Mapping[str, Any] | None = None
) -> Path:
    """A copy of Equipment Matrix 2 with the same four fields overlaid on Tab 2.

    **Tab 1 passes through untouched.** It carries none of the four: §7 fixes
    its 32 columns and no vendor field is among them, because a plant equipment
    register states what the plant requires and a model name is what a vendor
    answered. There is nothing to overlay, and inventing four columns for it
    would be this module deciding what §7 says. The overlaid vendor view of a
    requirement is the Vendor List's own file, which Step 3 writes.

    Tab 2 still takes it, once per member drug -- and both files should say the
    same thing about one machine, which they do because both read the same cache
    entry keyed on the same line.

    ``tabs[1].columns`` leads with §8's Source Record ID -- :func:`combined_sheets`
    puts it there -- but ``_overlay`` reads and writes a row shaped like
    ``result.source_columns``, one column short of that header. The id has to
    be put back on the front of each written row by hand, or the header
    promises a column that every row is missing and everything after it reads
    one column late.
    """
    result = combine(matrix)
    per_row = _model_per_row(result, cache)
    tabs = combined_sheets(result, rules=rules)
    ids = source_record_ids(result.all_rows)
    columns = _with_overlay_columns(result.source_columns)
    overlaid = (
        tabs[0],
        Sheet(
            title=tabs[1].title,
            columns=(tabs[1].columns[0], *columns),
            rows=[
                [ids[position], *_overlay(row, columns, per_row[position])]
                for position, row in enumerate(result.all_rows)
            ],
        ),
        tabs[2],
    )
    out.write_bytes(serialize_workbook(workbook_of(overlaid)))
    return out


def write_enriched_pair(
    matrix: Path,
    cache: VendorCache,
    out_dir: Path,
    *,
    rules: Mapping[str, Any] | None = None,
) -> tuple[Path, Path]:
    """Both enriched copies in one call, named beside the originals.

    Returned in the order Step 1 and Step 2 write theirs, so a caller iterating
    the pair can rely on the same order it uses for everything else.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    em1 = write_matrix_with_vendors(
        matrix, cache, out_dir / "Equipment_Matrix_1_with_vendors.xlsx"
    )
    em2 = write_combined_with_vendors(
        matrix, cache, out_dir / "Equipment_Matrix_2_with_vendors.xlsx", rules=rules
    )
    return em1, em2


def _model_per_group(result: Combined, cache: VendorCache) -> list[object]:
    """Choice-1 model for each combined row, in combined-row order.

    Reads the vendor cache with the same key the Vendor List does, so this and
    that agree by construction.
    """
    contexts = contexts_in(result)
    if len(contexts) != len(result.combined_rows):  # pragma: no cover - invariant
        msg = "contexts_in produced one entry per combined row; that has changed."
        raise AssertionError(msg)
    return [cache.ranked(context, _CHOICE) for context in contexts]


def _model_per_row(result: Combined, cache: VendorCache) -> list[object]:
    """The same list, spread to the flat rows via their §4 group key.

    Two drugs sharing a machine are two flat rows with the same five-field
    grouping key but different dosage forms -- so the *cache* key differs, but
    the *machine* is one. Grouping by KEY_COLUMNS first lets both rows read
    back the same model, which is what a reader who opens the flat sheet would
    expect: the fourth column across a row for the shared machine's second
    drug must say the same maker as the first.
    """
    # Two keyers, because the two tabs no longer share a column order: the
    # combined tab leads with the sequence and ends with `type`, the full copy
    # is the input untouched. One index applied to both silently keyed the
    # group by whatever happened to sit at those positions, which matched
    # nothing and blanked every shared machine.
    combined_key = _keyer(result.columns)
    flat_key = _keyer(result.source_columns)

    per_combined = _model_per_group(result, cache)
    model_by_group = {
        combined_key(combined): per_combined[position]
        for position, combined in enumerate(result.combined_rows)
    }
    return [model_by_group.get(flat_key(row)) for row in result.all_rows]


def _keyer(columns: tuple[str, ...]) -> Callable[[tuple[object, ...]], tuple[str, ...]]:
    """A §4 group key reader for rows laid out in ``columns``."""
    index = {name: position for position, name in enumerate(columns)}
    key_at = tuple(index[column] for column in KEY_COLUMNS if column in index)

    def key_of(row: tuple[object, ...]) -> tuple[str, ...]:
        return tuple(_text(row[position]) if position < len(row) else "" for position in key_at)

    return key_of


def _text(cell: object) -> str:
    return "" if cell is None else str(cell).strip()


def _overlay(
    row: tuple[object, ...],
    columns: tuple[str, ...],
    model: object,
) -> list[object]:
    """One row, with the four vendor fields written where the cache knows."""
    values = list(row) + [""] * (len(columns) - len(row))
    if model is None:
        return values
    index = {name: position for position, name in enumerate(columns)}
    for column, attr in _OVERLAY:
        if column in index:
            value = getattr(model, attr, None)
            if value is not None and value != "":
                values[index[column]] = _rendered(attr, value)
    return values


def _rendered(attr: str, value: object) -> object:
    """A model attribute in the shape the matrix's own column expects.

    ``market_rating`` reaches here as :class:`Decimal`, which openpyxl would
    write as its repr; the Vendor List already renders it as a float, and so
    does this. Everything else passes through.
    """
    if attr == "market_rating":
        return float(value)  # type: ignore[arg-type]
    return value


def _source_tab_name(matrix: Path) -> str:
    """Whatever tab combine reads a flat matrix from, kept for the copy.

    Read from the file rather than named here: a workbook shipped with the
    tool calls the sheet "Equipment Matrix", and a Step 2 workbook calls it
    something longer, and the overlay preserves the caller's name rather than
    inventing one.
    """
    from openpyxl import load_workbook  # noqa: PLC0415

    from pharma_layout.matrix.combine import SOURCE_TABS  # noqa: PLC0415

    workbook = load_workbook(matrix, read_only=True)
    for name in workbook.sheetnames:
        if name.strip().casefold() in SOURCE_TABS:
            workbook.close()
            return name
    workbook.close()
    return "Equipment Matrix"


