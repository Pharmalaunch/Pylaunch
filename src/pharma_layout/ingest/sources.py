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

**Neither enriching source names a drug, so neither is matched on one.** Tab 1
is the plant equipment register (Step 2 §7): a row there is a requirement, not a
product, and §0 forbids product identity on it outright. What it carries instead
is `Source Record IDs`, citing the Tab 2 rows the requirement was built from --
so a record reaches its requirement through the id §8 gave it, and every member
of a shared machine reaches the same one. The four-field key this used before
(drug, ingredient, option, operation) had no columns left to read.

That also ends the token-alignment rule. The drug-level tab joined its cells one
per member so a record could take the token at the position it matched at; §7
joins unique values in source order instead, where position means nothing. A
multi-valued cell there states a spread rather than this record's value, and the
record's own value from Tab 2 stands: :func:`_stated`.

**The Vendor List matches on a third thing, the line identity.** §4.3 puts no
drug on a Vendor List row -- a row there is a machine, and the same machine
serving three products carries none of their names to match on -- so what
identifies it is the identity Step 2 stamps and Step 3 copies. Every member of a
shared machine recomputes that identity from its own five key fields and arrives
at the one row that prices the machine they share, which a sequence number
cannot do: §6.3 gives a combined row its *first* member's, so the others would
ask about a line the Vendor List never wrote down. Those five columns live on
Tab 2, which is the tab the join is now handed: :func:`_priced`.

:mod:`pharma_layout.model.vendorjoin` owns that match, including the fallback
for a file predating the identity and the refusals for a file that cannot be
matched at all, and :mod:`pharma_layout.ingest.vendorlist` is what reads the
Vendor List into the shape it matches on. What stays here is the two tabs of the
Step 2 workbook and the priority order that merges them: this module hands the
join a tab as cells and header positions, and writes what comes back into the
record. A refusal travels out of here untouched -- a Vendor List that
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

#: The token `vendor.options.UNRESOLVED` writes for a fact Stage C4 could not
#: establish -- duplicated here, not imported, because `ingest` (group 3) may
#: not import `vendor` (group 2; see `test_static_guards.py`).
#:
#: **Scoped to `qty` alone.** Seven Vendor Options headers alias to a canonical
#: field here, and four of them can carry this exact word: `qty`,
#: `equipment_manufacturer`, `equipment_model` and `equipment_capacity` (the
#: last three via `options._sourced`, which writes it on purpose wherever the
#: cache named no model). For the three text fields that is the answer -- a
#: reader sees `UNRESOLVED` in the cell whether it came from the sheet or from
#: this merge, same as any other stated text, and enriching with it is correct.
#: `qty` is different: it is not read by a person, it is fed straight into
#: `normalize.rows`'s typed, required parse, and a string there is a crash
#: (`E-ING-006`), not a readable placeholder. Widening this guard to the other
#: three would silently change what a reader sees in those cells -- from
#: Stage C4's own "unresolved" back to whatever the pre-vendor matrix said --
#: for a failure mode only `qty` actually has.
_VENDOR_UNRESOLVED: Final = "UNRESOLVED"

#: The one field the guard above applies to. See the constant's docstring for
#: why the other three enriched fields are deliberately left out of it.
_QTY_FIELD: Final = "qty"

#: The two tabs Step 2 writes and Step 5 reads. Matched leniently on a prefix,
#: because §5a says tab names are matched by content rather than exact text and
#: Excel's 31-character ceiling already forced one of them to be abbreviated.
MASTER_SHEET: Final = "matrix all options"
COMBINED_SHEET: Final = "equipment and process combined"

#: §5b -- what identifies one record on Tab 1. A single field, where there were
#: four: Tab 1 is the plant equipment register now (§7) and names no drug at
#: all, so a record reaches its requirement through the Source Record ID Tab 2
#: gave it, which is the bridge §8 says Tab 2 exists to be.
MATCH_FIELDS: Final = ("source_record_ids",)

#: Tab 1's own citation column, and Tab 2's own id column. Aliases rather than
#: shared fields: §8 gives the id to Tab 2 and §7 has Tab 1 cite it, and no
#: other file family states either -- so the vocabulary every matrix in the
#: project is read through should not have to carry them. Compared case-folded,
#: which is why they are spelled lowercase here.
_COMBINED_ALIASES: Final = {"source record ids": "source_record_ids"}
_MASTER_ALIASES: Final = {"source record id": "source_record_id"}

#: The delimiter Step 2 joins members with, and Step 5 splits them back on.
DELIMITER: Final = ";"


@dataclass(frozen=True, slots=True)
class Key:
    """One plant-register row's identity, as Tab 2 cites it.

    Still a class rather than a bare `str`, for the reason it was one when it
    held four fields: a dictionary keyed on an unwrapped id would accept any
    string that reached it, and the two ids in play here -- Tab 2's own and the
    ones Tab 1 cites -- are exactly the pair that must not be confused for a
    drug name or an option.
    """

    source_record_id: str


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


def _exact(text: str | None) -> str:
    """Trimmed and folded. `None` is empty, never the string "None"."""
    return "" if text is None else text.strip().casefold()


def _key(row: RawRow) -> Key:
    """A master record's own Source Record ID -- Tab 2's first column (§8)."""
    return Key(source_record_id=_exact(row.get("source_record_id")))


def _aligned(value: str, position: int) -> str:
    """The token of a joined cell belonging to this record, by member position.

    A cell reading ``10 ; 15`` holds one figure per member in member order, so
    the record takes the token at the position it matched on. Taking the whole
    cell would hand a quantity of "10 ; 15" to a stage that expects a number;
    taking position 0 regardless would hand the second drug the first one's.

    Only the Vendor List reaches this now, and always at position 0 -- §4.3
    collapsed the constituent drugs before that file was written. Tab 1 no
    longer joins positionally at all; see :func:`_stated`.
    """
    if DELIMITER not in value:
        return value
    parts = [part.strip() for part in value.split(DELIMITER)]
    return parts[position] if position < len(parts) else parts[0]


def _stated(value: str) -> str:
    """A plant-register cell that states one value for this record, or nothing.

    §7 joins an Option's members with **unique values in source order**, not one
    token per member. So a cell holding two values describes a requirement whose
    members disagree -- it says nothing about the single record asking, and that
    record's own value, already on the row from Tab 2, is the better answer.

    Reading such a cell by member position is what the drug-level tab wanted and
    what this one must not do: the positions no longer line up, so a record would
    take another member's answer. Measured on the tracked matrix, that is 90 of
    90 rows for ``Regulatory References`` and around half for
    ``Environmental Monitoring Requirement`` and ``Validation Requirement`` --
    every one of them a master value quietly overwritten with a wrong one.
    """
    return "" if DELIMITER in value else value.strip()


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
    columns = columns_by_position(header, config, aliases=_COMBINED_ALIASES)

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


def _index_combined(rows: Sequence[dict[str, str]]) -> dict[Key, dict[str, str]]:
    """Plant-register rows by the Source Record IDs each one cites.

    One entry per cited id, so every record a requirement was built from reaches
    it -- which is what registering a shared machine once per member used to do,
    on a tab that named the members. §7 names none of them; it cites them.

    No member position travels with the row any more. It existed because the
    drug-level tab joined its descriptor cells one token per member, and §7's
    tab does not: see :func:`_stated`.

    First occurrence wins, so the file's order decides. An id cited by two rows
    is a Tab 1 that has filed one record under two requirements, which §7
    forbids -- taking the first is the same answer this made before, and the
    contradiction is A2's to report rather than this reader's to resolve.
    """
    table: dict[Key, dict[str, str]] = {}
    for values in rows:
        cited = (part.strip() for part in values.get("source_record_ids", "").split(DELIMITER))
        for source_record_id in (part for part in cited if part):
            table.setdefault(Key(source_record_id=source_record_id.casefold()), values)
    return table


def _priced(
    tab: _CombinedTab,
    master: str,
    vendor_list: Path,
    *,
    config: ResolvedConfig,
    choice: str | None,
) -> Priced:
    """The Vendor Options sheet indexed against this workbook's requirements.

    §18: "Vendor selection is joined by Equipment Requirement ID + Option +
    Configuration Variant + Choice." All four are stated on the vendor sheet and
    three of them on Tab 1, so what this hands the join is the map from each
    Source Record ID to its requirement -- the bridge §8 built and §7 cites, and
    the same one a record already reaches its Tab 1 row through.

    The `Line ID` digest this replaces was the superseded revision's answer to a
    Vendor List whose rows named no drug: with nothing else stated on both
    sides, an identity had to be computed from five columns of Tab 2. §18 names
    the columns instead.
    """
    del master
    return price(vendor_list, _requirements(tab), config=config, choice=choice)


def _requirements(tab: _CombinedTab) -> dict[str, tuple[str, str, str]]:
    """Each Source Record ID's §18 join key, read off Tab 1's own cells.

    Read here rather than through `matrix.plantsource`, which does the same job
    for the vendor stage: `tests/test_static_guards.py` keeps the groups
    pointing one way and group 3 may not import group 1. What crosses instead is
    the *file* -- Tab 1 states these four columns and this reads them, which is
    what §3 means by locating data semantically rather than by importing the
    writer.

    A record cited by two requirements keeps the first. §7 gives a record to one
    requirement, so a second is a Tab 1 that contradicts itself, and A2 is what
    reports that rather than this reader resolving it silently.
    """
    at = {name.strip().casefold(): position for name, position in tab.at.items()}
    wanted = ("equipment requirement id", "option (1/2/3)", "configuration variant")
    if any(name not in at for name in (*wanted, "source record ids")):
        return {}
    found: dict[str, tuple[str, str, str]] = {}
    for row in tab.cells:
        if max(at[name] for name in (*wanted, "source record ids")) >= len(row):
            continue
        key = tuple(row[at[name]].strip() for name in wanted)
        cited = row[at["source record ids"]]
        for sid in (part.strip() for part in cited.split(DELIMITER)):
            if sid:
                found.setdefault(sid.casefold(), (key[0], key[1], key[2]))
    return found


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
            "writes. Run Step 2 first, or pass the flat Equipment Matrix instead.",
            context={"path": str(path)},
        )

    base = read_matrix(
        path, config, sheet=master, option=option, aliases=_MASTER_ALIASES
    )
    combined_sheet = _sheet_named(path, COMBINED_SHEET)
    tab = (
        _read_combined(path, combined_sheet, config)
        if combined_sheet
        else _CombinedTab(at={}, cells=(), rows=())
    )
    combined = _index_combined(tab.rows)
    priced = (
        _priced(tab, master, vendor_list, config=config, choice=vendor_choice)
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
    combined: dict[Key, dict[str, str]],
    priced: Priced | None,
) -> RawRow:
    """§5c -- one record's fields, taken from the first source that has each.

    The master's own value is the floor, not the ceiling: a higher-priority
    source overwrites a field only where it actually states something, so a
    vendor list carrying six columns enriches six and leaves the rest alone.
    Applied in §5's own priority order, lowest first, so the Vendor List's
    value survives where both sources state one.

    For `qty` alone, a Vendor Options cell reading ``UNRESOLVED`` does not
    state something either: it is Stage C4 saying a fact could not be
    established, not a fact, and letting it overwrite the master's own value
    would hand a typed, required parse a string that fails it
    (`normalize.rows`'s `E-ING-006`). The field is dropped rather than left at
    the master's own placeholder: Step 1's `Number of Equipment Required` is
    always the same recorded-not-published `1` (see `matrix.build`'s
    `_STEP_ONE_QTY`), so restoring it and calling it a stated quantity would be
    exactly as ungrounded as the vendor cell it replaced, just quieter about
    it. Dropping it instead routes the row through `normalize_rows`'s existing
    absent-field default -- `1`, tagged `ASSUMED` and named in
    `NormalizeResult.defaulted` -- which is the honest version of the same
    number: a placeholder, marked as one, rather than a confirmed answer
    nobody gave. See `_VENDOR_UNRESOLVED`'s own docstring for why the other
    three fields this merge can enrich do not get this treatment.

    Neither source names a drug now. Tab 1 reaches this record by the id §8
    gave it, and the Vendor List by the line identity Step 2 stamped -- and
    each has its own rule for a joined cell, which is why the two are applied
    separately rather than in one loop over a shared shape.
    """
    values = dict(row.values)
    plant = combined.get(_key(row))
    if plant:
        for field, raw in plant.items():
            if text := _stated(raw):
                values[field] = text
    found = priced.match(row) if priced else None
    if found:
        source, position = found
        for field, raw in source.items():
            text = _aligned(raw, position).strip()
            if not text:
                continue
            if field == _QTY_FIELD and text == _VENDOR_UNRESOLVED:
                values.pop(field, None)
                continue
            values[field] = text
    return RawRow(index=row.index, values=tuple(values.items()))
