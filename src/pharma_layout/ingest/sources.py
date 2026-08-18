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
what identifies it is the matrix line it was copied from: process sequence
number, option and operation. That key also resolves a shared machine's one
Vendor List row against every master row that uses it, not just the one whose
drug happened to match.

Everything here produces the same :class:`RawTable` the single-sheet reader
produces, so nothing downstream of ingest knows or cares how many files the run
had.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pandas as pd

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import IngestError
from pharma_layout.ingest.headers import build_field_specs, resolve_headers
from pharma_layout.ingest.workbook import RawRow, RawTable, read_matrix
from pharma_layout.text import parse_quantity

__all__ = ["COMBINED_SHEET", "MASTER_SHEET", "has_source_tabs", "read_sources"]

#: The two tabs Step 2 writes and Step 5 reads. Matched leniently on a prefix,
#: because §5a says tab names are matched by content rather than exact text and
#: Excel's 31-character ceiling already forced one of them to be abbreviated.
MASTER_SHEET: Final = "matrix all options"
COMBINED_SHEET: Final = "equipment and process combined"

#: §5b -- the four fields that identify one record on the combined tab.
MATCH_FIELDS: Final = ("drug", "ingredient", "option", "operation")

#: What identifies a Vendor List row: not a drug, which §4.3 puts none of on
#: it, but the matrix line it was priced from.
VENDOR_MATCH_FIELDS: Final = ("sequence", "option", "operation")

#: The delimiter Step 2 joins members with, and Step 5 splits them back on.
DELIMITER: Final = ";"

#: Vendor-list headers that differ from the matrix's own spelling. Step 3 names
#: its operation column "Manufacturing Process Name" and its line identity
#: "Sequence Number"; both are mapped here rather than taught to the shared
#: alias table, which every other source is read through and should not carry a
#: spelling only one file family uses.
_VENDOR_ALIASES: Final[dict[str, str]] = {
    "sequence number": "sequence",
    "manufacturing process name": "operation",
    "manufacturing operation": "operation",
}
_VENDOR_CHOICE: Final = ("choice",)


@dataclass(frozen=True, slots=True)
class Key:
    """One combined-tab record's identity, normalised the way §5b compares it."""

    drug: str
    ingredient: str
    option: str
    operation: str


@dataclass(frozen=True, slots=True)
class VendorKey:
    """One Vendor List row's identity: the matrix line it was priced from.

    No drug: §4.3 puts none on a Vendor List row, so a record here is matched
    to it by sequence number rather than by name.
    """

    sequence: int
    option: str
    operation: str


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


def _sequence(text: str | None) -> int:
    """A row's process sequence number as an integer, or 0 where there is none.

    0 is not a valid sequence number (Step 1 starts numbering at 10), so it
    doubles as "no line to join to" without a separate sentinel.
    """
    return int(parse_quantity(text) or 0)


def _vendor_key(
    row: RawRow, combined_match: tuple[dict[str, str], int] | None
) -> VendorKey:
    """The Vendor List key for one master row.

    Not necessarily the row's own sequence number. Two drugs sharing one
    machine can sit at different steps of their own separate processes --
    Artesunate's Bulk Hold is its 8th step, Pantoprazole's is its 9th -- and
    still be one combined-tab row and one Vendor List entry, keyed by
    whichever member Step 2 used to represent the group. A row belonging to
    such a group takes that group's sequence number, read off the matched
    combined row rather than off itself, or a member that is not the
    representative would ask the Vendor List about a line it never wrote
    down. A row with no combined match -- a machine nobody shares -- is its
    own group of one, and its own sequence number already is the answer.
    """
    represented = combined_match[0].get("process_seq") if combined_match else None
    return VendorKey(
        sequence=_sequence(represented or row.get("process_seq")),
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


def _read_loose(path: Path, sheet: str, config: ResolvedConfig) -> list[dict[str, str]]:
    """Every row of a sheet as canonical-field text, required fields unenforced.

    The combined tab is an enrichment source, not the record list, and it
    carries only the columns it carries -- demanding the master's required
    set of them would reject a perfectly good one for missing fields it was
    never meant to state.
    """
    frame = pd.read_excel(path, sheet_name=sheet, header=None, dtype=str)
    if frame.empty:
        return []
    specs = build_field_specs(config)
    field_map = resolve_headers(list(frame.iloc[0]), specs)
    columns = {
        position: name
        for name, source in field_map.resolved
        for position, header in enumerate(frame.iloc[0])
        if str(header).strip() == source
    }
    rows: list[dict[str, str]] = []
    for _, raw in frame.iloc[1:].iterrows():
        values = {
            field: str(raw.iloc[position]).strip()
            for position, field in columns.items()
            if position < len(raw) and pd.notna(raw.iloc[position])
        }
        if any(values.values()):
            rows.append(values)
    return rows


def _vendor_rows(path: Path, config: ResolvedConfig, choice: str | None) -> list[dict[str, str]]:
    """The vendor list, filtered to one ranked choice."""
    frame = pd.read_excel(path, sheet_name=0, header=None, dtype=str)
    if frame.empty:
        return []
    headers = [str(cell).strip() for cell in frame.iloc[0]]
    lowered = [header.casefold() for header in headers]
    specs = build_field_specs(config)
    field_map = resolve_headers(list(frame.iloc[0]), specs)
    columns = {
        position: name
        for name, source in field_map.resolved
        for position, header in enumerate(headers)
        if header == source
    }
    for position, header in enumerate(lowered):
        if header in _VENDOR_ALIASES:
            columns[position] = _VENDOR_ALIASES[header]
    choice_at = next((p for p, h in enumerate(lowered) if h in _VENDOR_CHOICE), None)

    rows: list[dict[str, str]] = []
    for _, raw in frame.iloc[1:].iterrows():
        if choice is not None and choice_at is not None:
            stated = str(raw.iloc[choice_at]).strip()
            if stated and stated != choice:
                continue
        values = {
            field: str(raw.iloc[position]).strip()
            for position, field in columns.items()
            if position < len(raw) and pd.notna(raw.iloc[position])
        }
        if any(values.values()):
            rows.append(values)
    return rows


def _index_combined(rows: list[dict[str, str]]) -> dict[Key, tuple[dict[str, str], int]]:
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


def _index_vendor(rows: list[dict[str, str]]) -> dict[VendorKey, tuple[dict[str, str], int]]:
    """Vendor List rows by the matrix line they price.

    Unlike the combined tab, a Vendor List row already stands for one machine
    -- §4.3 collapsed the constituent drugs before this file was written -- so
    there is no member to align a position to, and every row indexes at
    position 0. First occurrence wins, so the file's order decides.
    """
    table: dict[VendorKey, tuple[dict[str, str], int]] = {}
    for values in rows:
        key = VendorKey(
            sequence=_sequence(values.get("sequence")),
            option=_exact(values.get("option")),
            operation=_exact(values.get("operation")),
        )
        if key.sequence:
            table.setdefault(key, (values, 0))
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
    combined = _index_combined(_read_loose(path, combined_sheet, config)) if combined_sheet else {}
    vendor = _index_vendor(_vendor_rows(vendor_list, config, vendor_choice)) if vendor_list else {}

    merged = tuple(
        _resolve(row, combined=combined, vendor=vendor) for row in base.rows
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
    vendor: dict[VendorKey, tuple[dict[str, str], int]],
) -> RawRow:
    """§5c -- one record's fields, taken from the first source that has each.

    The master's own value is the floor, not the ceiling: a higher-priority
    source overwrites a field only where it actually states something, so a
    vendor list carrying six columns enriches six and leaves the rest alone.
    The two sources are looked up by different keys -- the combined tab by
    drug, the Vendor List by the matrix line -- because only one of them
    names a drug at all.
    """
    values = dict(row.values)
    combined_match = combined.get(_key(row))
    for match in (combined_match, vendor.get(_vendor_key(row, combined_match))):
        if not match:
            continue
        source, position = match
        for field, raw in source.items():
            text = _aligned(raw, position).strip()
            if text:
                values[field] = text
    return RawRow(index=row.index, values=tuple(values.items()))
