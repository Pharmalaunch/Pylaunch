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
matched at all. This module's part is to hand it the two files in the shapes it
reads them in -- the Vendor List by its own header text, the combined tab as
cells and header positions -- and to write what comes back into the record. A
refusal from it travels out of here untouched: a Vendor List that cannot be
matched is not a matrix of unpriced machines.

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
from pharma_layout.ingest.headers import build_field_specs, resolve_headers
from pharma_layout.ingest.workbook import RawRow, RawTable, read_matrix
from pharma_layout.model.vendorjoin import VendorIndex, build_vendor_index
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

#: Vendor-list headers that differ from the matrix's own spelling. Step 3 names
#: its operation column "Manufacturing Process Name", which is mapped here
#: rather than taught to the shared alias table -- every other source is read
#: through that table and should not carry a spelling only one file family uses.
_VENDOR_ALIASES: Final[dict[str, str]] = {
    "manufacturing process name": "operation",
    "manufacturing operation": "operation",
}

#: §5 ranks two records per line. Which one a run reads is a parameter beside
#: the option, and an unstated one is the best of them.
_DEFAULT_CHOICE: Final = 1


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


@dataclass(frozen=True, slots=True)
class _VendorList:
    """The Vendor List, under both files' names for the same columns.

    ``rows`` are keyed by the file's own header text, because that is what
    :func:`build_vendor_index` resolves by name and it must be able to tell a
    column that is absent from one that is blank. ``fields`` says which
    canonical field each of those headers enriches, because that is what a
    record is written in.
    """

    rows: tuple[dict[str, str], ...]
    fields: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class _Priced:
    """A Vendor List indexed by line identity, ready to enrich a record."""

    index: VendorIndex
    fields: Mapping[str, str]
    choice: int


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


def _vendor_choice(stated: str | None) -> int:
    """Which of §5's two ranked records this run reads, as a rank.

    The parameter arrives as free text from the command line and the index is
    asked in numbers. "1.0" is the same rank as "1" -- a workbook round-trip
    writes it that way -- and anything that is not a whole number names no rank
    at all. That is a mistyped flag rather than a file to read half of, so it is
    refused here; a rank that is whole but outside §5's two is refused by the
    index, which is where that fact lives.
    """
    text = norm(stated)
    if not text:
        return _DEFAULT_CHOICE
    rank = _as_rank(text)
    if rank is None:
        raise IngestError(
            "E-ING-021",
            f"--vendor-choice {text!r} names no ranked record.",
            remediation="§5 ranks exactly two records per line, numbered 1 and 2. Pass "
            "one of those: a choice that will not read cannot select a price, and "
            "reading none would report every machine as one the Vendor List never held.",
            context={"vendor choice": text},
        )
    return rank


def _as_rank(text: str) -> int | None:
    """``1``, ``1.0``, ``" 2 "`` -- and nothing else. ``None`` where it will not read."""
    try:
        value = float(text)
    except ValueError:
        return None
    return int(value) if value.is_integer() else None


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
    at = {str(cell).strip(): position for position, cell in enumerate(header) if norm(cell)}
    columns = _canonical_columns(header, config)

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


def _read_vendor(path: Path, config: ResolvedConfig) -> _VendorList:
    """Every row of the Vendor List, at every ranked choice.

    Unfiltered on purpose: §5 writes both ranked records for every line it
    prices, and an index built from half of them would find every line
    half-priced. The run's choice is applied at the lookup instead.

    Every row carries every column the header row names, blank cells included.
    :func:`build_vendor_index` distinguishes a column that is absent from one
    that is empty -- they are different faults with different fixes -- so a row
    that had simply omitted its blanks would report the file as missing the
    column. The headers are kept as the file spelled them, unstripped, because
    a file carrying both ``Option`` and ``Option `` carries one column spelled
    twice and the join is what decides whether they agree.
    """
    frame = pd.read_excel(path, sheet_name=0, header=None, dtype=str)
    if frame.empty:
        return _VendorList(rows=(), fields={})
    header = list(frame.iloc[0])
    headers = {position: str(cell) for position, cell in enumerate(header) if norm(cell)}
    columns = _canonical_columns(header, config, aliases=_VENDOR_ALIASES)

    rows: list[dict[str, str]] = []
    for _, raw in frame.iloc[1:].iterrows():
        values = {
            name: norm(raw.iloc[position])
            for position, name in headers.items()
            if position < len(raw)
        }
        if any(values.values()):
            rows.append(values)
    fields = {
        headers[position]: field for position, field in columns.items() if position in headers
    }
    return _VendorList(rows=tuple(rows), fields=fields)


def _canonical_columns(
    header: list[object],
    config: ResolvedConfig,
    *,
    aliases: Mapping[str, str] | None = None,
) -> dict[int, str]:
    """Which canonical field each column of a header row states, if any.

    Resolved by header text through the shared alias table, plus whatever
    spellings only this one file family uses.
    """
    text = {position: str(cell).strip() for position, cell in enumerate(header)}
    field_map = resolve_headers(header, build_field_specs(config))
    columns = {
        position: name
        for name, source in field_map.resolved
        for position, spelling in text.items()
        if spelling == source
    }
    for position, spelling in text.items():
        alias = (aliases or {}).get(spelling.casefold())
        if alias is not None:
            columns[position] = alias
    return columns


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
        _price(vendor_list, tab, config, vendor_choice) if vendor_list is not None else None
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


def _price(
    vendor_list: Path,
    tab: _CombinedTab,
    config: ResolvedConfig,
    vendor_choice: str | None,
) -> _Priced:
    """The Vendor List indexed against this matrix, or a refusal.

    Nothing is caught here. Every way this join can fail raises with a code
    naming the row or line at fault, and turning one of those back into "no
    vendor row for this line" is the one thing the index's ``None`` may not
    mean -- it would report a Vendor List that cannot be matched as a matrix of
    machines nobody priced, and a facility built from that looks finished.
    """
    choice = _vendor_choice(vendor_choice)
    vendor = _read_vendor(vendor_list, config)
    return _Priced(
        index=build_vendor_index(vendor.rows, tab.cells, combined_at=tab.at),
        fields=vendor.fields,
        choice=choice,
    )


def _resolve(
    row: RawRow,
    *,
    combined: dict[Key, tuple[dict[str, str], int]],
    priced: _Priced | None,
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
    for match in (combined.get(_key(row)), _vendor_match(row, priced)):
        if not match:
            continue
        source, position = match
        for field, raw in source.items():
            text = _aligned(raw, position).strip()
            if text:
                values[field] = text
    return RawRow(index=row.index, values=tuple(values.items()))


def _vendor_match(row: RawRow, priced: _Priced | None) -> tuple[dict[str, str], int] | None:
    """The vendor row pricing this record's machine, as fields it can take.

    Position 0, unlike a combined match: §4.3 collapsed the constituent drugs
    before the Vendor List was written, so a row there stands for one machine
    and has no members to align a token against.
    """
    if priced is None:
        return None
    found = priced.index.for_record(
        row.get("option"),
        row.get("stage"),
        row.get("operation"),
        row.get("equipment_category"),
        row.get("equipment_name"),
        choice=priced.choice,
    )
    return None if found is None else (_enrichment(found, priced.fields), 0)


def _enrichment(row: Mapping[str, str], fields: Mapping[str, str]) -> dict[str, str]:
    """One vendor row as the canonical fields it states.

    First spelling wins where a file spells one column twice, which is the
    file's own column order rather than a dictionary's -- and where the two
    disagree the join has already refused the file.
    """
    values: dict[str, str] = {}
    for header, text in row.items():
        field = fields.get(header)
        if field is not None and text:
            values.setdefault(field, text)
    return values
