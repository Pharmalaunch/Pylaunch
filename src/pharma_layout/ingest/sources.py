"""Reading a record from three sources in priority order (Step 5 §5).

The facility generator used to read one flat sheet. The revised script gives it
three, and says which wins: the **Vendor List** row at the chosen vendor choice,
then **Equipment and process combined**, then **Matrix all options & processes**.
First non-blank value takes the field -- *field by field*, so one record can take
its model from the vendor list, its HVAC classification from the master tab and
its process description from the combined tab.

**Records are enumerated from the master, not from the union.** §5b is specific:
the master tab filtered to the selected option is the list of records that
exist. The other two sources only *enrich* what the master already names, so a
stray row in a vendor list cannot conjure a room, and a machine missing from the
vendor list still gets built from what the master knows.

**The combined tab forgives one thing and nothing else.** Drug and ingredient
are compared on the text before the first ``;`` -- a combined multi-drug cell
matches on its first drug, which is how a shared machine on the combined tab
reaches the record it was collapsed from. Option and operation must match
exactly, because those are the two fields that decide *which* machine is
being described.

**The Vendor List matches on a different key, because it names no drug.**
§4.3 puts none on a Vendor List row -- a row there is a machine, and the same
machine serving three products carries none of their names to match on -- so
what identifies it is the line identity Step 2 stamps and Step 3 copies. Every
member of a shared machine recomputes that identity from its own five key
fields and arrives at the one row that prices the machine they share, which a
sequence number cannot do: §6.3 gives a combined row its *first* member's, so
the others would ask about a line the Vendor List never wrote down.

:mod:`pharma_layout.model.vendorjoin` owns that match, including the fallback
for a file predating the identity and the refusals for a file that cannot be
matched at all, and :mod:`pharma_layout.ingest.vendorlist` is what reads the
Vendor List into the shape it matches on. What stays here is the two tabs of the
Step 2 workbook and the priority order that merges them: this module hands the
join the combined tab as cells and header positions, and writes what comes back
into the record. A refusal travels out of here untouched -- a Vendor List that
cannot be matched is not a matrix of unpriced machines.

Everything here produces the same :class:`RawTable` the single-sheet reader
produces, so nothing downstream of ingest knows or cares how many files the run
had.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pandas as pd

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import IngestError
from pharma_layout.ingest.headers import columns_by_position
from pharma_layout.ingest.vendorlist import Priced, price
from pharma_layout.ingest.workbook import RawRow, RawTable, read_matrix
from pharma_layout.text import norm

__all__ = ["COMBINED_SHEET", "MASTER_SHEET", "has_source_tabs", "read_sources"]

#: The two tabs Step 2 writes and Step 5 reads. Matched leniently on a prefix,
#: because §5a says tab names are matched by content rather than exact text and
#: Excel's 31-character ceiling already forced one of them to be abbreviated.
MASTER_SHEET: Final = "matrix all options"
COMBINED_SHEET: Final = "equipment and process combined"

#: §5b -- the four fields that identify one record on the combined tab.
MATCH_FIELDS: Final = ("drug", "ingredient", "option", "operation")

#: The delimiter Step 2 joins members with, and Step 5 splits them back on.
DELIMITER: Final = ";"


@dataclass(frozen=True, slots=True)
class Key:
    """One combined-tab record's identity, normalised the way §5b compares it."""

    drug: str
    ingredient: str
    option: str
    operation: str


@dataclass(frozen=True, slots=True)
class _CombinedTab:
    """The combined tab, read once and offered in the two shapes this needs.

    ``rows`` is canonical-field text, which is what enriches a record. ``cells``
    and ``at`` are the sheet as it sits, which is what the vendor join resolves
    its own columns out of by header text (§3.3) -- it reads columns this module
    has no field for, and reading them through the field map would silently drop
    them.
    """

    at: Mapping[str, int]
    cells: tuple[tuple[str, ...], ...]
    rows: tuple[dict[str, str], ...]


def _head(text: str | None) -> str:
    """The text before the first ``;``, trimmed and folded."""
    return _members(text)[0]


def _members(text: str | None) -> list[str]:
    """Every member a combined cell names, in member order, trimmed and folded.

    §5b compares on the text before the first ``;``, which reaches a shared
    machine only from the member the group happened to be keyed from -- the
    first. Every other member of the same group missed, so a machine shared
    between two drugs enriched one record and left the other bare: same room,
    same machine, a vendor model on one line and a blank on the next.

    A combined cell names *every* drug its machine serves, so membership is the
    comparison the rule was reaching for; matching on the first is the special
    case where the group has one member.
    """
    if not text:
        return [""]
    return [part.strip().casefold() for part in text.split(DELIMITER)]


def _exact(text: str | None) -> str:
    """Trimmed and folded. `None` is empty, never the string "None"."""
    return "" if text is None else text.strip().casefold()


def _key(row: RawRow) -> Key:
    return Key(
        drug=_head(row.get("drug")),
        ingredient=_head(row.get("ingredient")),
        option=_exact(row.get("option")),
        operation=_exact(row.get("operation")),
    )


def _aligned(value: str, position: int) -> str:
    """§5b -- the token of a combined cell belonging to this record's drug.

    A cell reading ``10 ; 15`` holds one figure per member in member order, so
    the record takes the token at the position it matched on. Taking the whole
    cell would hand a quantity of "10 ; 15" to a stage that expects a number;
    taking position 0 regardless would hand the second drug the first one's.
    """
    if DELIMITER not in value:
        return value
    parts = [part.strip() for part in value.split(DELIMITER)]
    return parts[position] if position < len(parts) else parts[0]


def has_source_tabs(path: Path) -> bool:
    """Whether this workbook is a Step 2 output rather than a flat matrix."""
    try:
        names = [str(name).strip().casefold() for name in pd.ExcelFile(path).sheet_names]
    except (OSError, ValueError):
        return False
    return any(name.startswith(MASTER_SHEET) for name in names) and any(
        name.startswith(COMBINED_SHEET) for name in names
    )


def _sheet_named(path: Path, prefix: str) -> str | None:
    for name in pd.ExcelFile(path).sheet_names:
        if str(name).strip().casefold().startswith(prefix):
            return str(name)
    return None


def _read_combined(path: Path, sheet: str, config: ResolvedConfig) -> _CombinedTab:
    """The combined tab, as canonical fields and as the cells they were read from.

    The combined tab is an enrichment source, not the record list, and it
    carries only the columns it carries -- demanding the master's required
    set of them would reject a perfectly good one for missing fields it was
    never meant to state.

    Every cell goes through :func:`norm`, which is where pandas' NaN becomes the
    blank it stands for. ``str(nan)`` is ``"nan"``, and the identity of a line
    whose Equipment Name read that way would be the identity of no line at all.
    """
    frame = pd.read_excel(path, sheet_name=sheet, header=None, dtype=str)
    if frame.empty:
        return _CombinedTab(at={}, cells=(), rows=())
    header = list(frame.iloc[0])
    at = {norm(cell): position for position, cell in enumerate(header) if norm(cell)}
    columns = columns_by_position(header, config)

    cells: list[tuple[str, ...]] = []
    rows: list[dict[str, str]] = []
    for _, raw in frame.iloc[1:].iterrows():
        line = tuple(norm(value) for value in raw)
        if not any(line):
            continue
        cells.append(line)
        rows.append(
            {
                field: line[position]
                for position, field in columns.items()
                if position < len(line)
            }
        )
    return _CombinedTab(at=at, cells=tuple(cells), rows=tuple(rows))


def _index_combined(rows: Sequence[dict[str, str]]) -> dict[Key, tuple[dict[str, str], int]]:
    """Combined-tab rows by match key, with the member position each matched at.

    A shared machine is registered once per member, so every record the group
    was collapsed from reaches it -- not just the first. The position travels
    with the row because the descriptor cells are joined in member order, and a
    record that matched at member 1 must read member 1's tokens.

    First occurrence wins, so the file's order decides.
    """
    table: dict[Key, tuple[dict[str, str], int]] = {}
    for values in rows:
        drugs = _members(values.get("drug"))
        ingredients = _members(values.get("ingredient"))
        option = _exact(values.get("option"))
        operation = _exact(values.get("operation"))
        for position, drug in enumerate(drugs):
            # Descriptors are joined positionally (Step 2 §5), but a hand-edited
            # file may not be; fall back rather than index out of the list.
            ingredient = ingredients[position] if position < len(ingredients) else ingredients[0]
            key = Key(drug=drug, ingredient=ingredient, option=option, operation=operation)
            table.setdefault(key, (values, position))
    return table


def read_sources(
    path: Path,
    config: ResolvedConfig,
    *,
    vendor_list: Path | None = None,
    option: str | None = None,
    vendor_choice: str | None = None,
) -> RawTable:
    """Read a Step 2 workbook, and a vendor list where one is supplied."""
    master = _sheet_named(path, MASTER_SHEET)
    if master is None:
        raise IngestError(
            "E-ING-020",
            f"{path.name} has no '{MASTER_SHEET}...' sheet.",
            remediation="Step 5 enumerates its records from the master tab that Step 2 "
            "writes. Run stage 4 first, or pass the flat Equipment Matrix instead.",
            context={"path": str(path)},
        )

    base = read_matrix(path, config, sheet=master, option=option)
    combined_sheet = _sheet_named(path, COMBINED_SHEET)
    tab = (
        _read_combined(path, combined_sheet, config)
        if combined_sheet
        else _CombinedTab(at={}, cells=(), rows=())
    )
    combined = _index_combined(tab.rows)
    priced = (
        price(
            vendor_list,
            tab.cells,
            combined_at=tab.at,
            config=config,
            choice=vendor_choice,
        )
        if vendor_list is not None
        else None
    )

    merged = tuple(
        _resolve(row, combined=combined, priced=priced) for row in base.rows
    )
    return RawTable(
        path=base.path,
        sheet=base.sheet,
        field_map=base.field_map,
        rows=merged,
        declared_rows=base.declared_rows,
        skipped_blank=base.skipped_blank,
        options=base.options,
        option_selected=base.option_selected,
    )


def _resolve(
    row: RawRow,
    *,
    combined: dict[Key, tuple[dict[str, str], int]],
    priced: Priced | None,
) -> RawRow:
    """§5c -- one record's fields, taken from the first source that has each.

    The master's own value is the floor, not the ceiling: a higher-priority
    source overwrites a field only where it actually states something, so a
    vendor list carrying six columns enriches six and leaves the rest alone.
    The two sources are looked up by different keys -- the combined tab by
    drug, the Vendor List by the line identity -- because only one of them
    names a drug at all.
    """
    values = dict(row.values)
    for match in (combined.get(_key(row)), priced.match(row) if priced else None):
        if not match:
            continue
        source, position = match
        for field, raw in source.items():
            text = _aligned(raw, position).strip()
            if text:
                values[field] = text
    return RawRow(index=row.index, values=tuple(values.items()))
