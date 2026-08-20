"""Step 2 §10 -- the thirteen checks, one function each.

This module decides; :mod:`pharma_layout.matrix.assertions` names and orders
the decisions.

**Every check returns its finding; none of them raise.** One run has to list
every failure, because a workbook with three problems fixed one release at a
time is three releases. That extends to a malformed workbook: a missing tab
makes each affected check fail with a reason, never a `KeyError` from inside it
-- a gate that crashes on the input it exists to judge reports nothing exactly
when its report is needed.

**What the checks can and cannot see.** They are handed the workbook, not the
source matrix and not the config pack, so every check is one the workbook can
answer about itself. A1 cannot know whether a source row went missing before
Tab 2 was written; it can know Tab 2's ids are unique and complete, and that
every one drives exactly one Tab-1 configuration (A2). A9 cannot re-run §6.1's
rules; it can know Tab 1 never states a GMP claim its own cited source records
do not support, and never drops one without saying why. Those are the failures
that reach a purchase decision.
"""

from __future__ import annotations

import re
from typing import Final

from pharma_layout.matrix.combine import COMBINED_TAB, FULL_TAB, SUMMARY_TAB
from pharma_layout.matrix.plant import PLANT_COLUMNS
from pharma_layout.matrix.tabs import (
    SOURCE_IDS,
    Read,
    column_at,
    fold,
    number,
    sheet_of,
    split,
    text,
    value,
)

__all__ = ["CAPACITY_STATUSES", "Result"]

#: §7's four values for `Capacity Calculation Status`, exact.
CAPACITY_STATUSES: Final = (
    "CALCULATED",
    "VENDOR_SIZING_REQUIRED",
    "UNIT_BASIS_UNRESOLVED",
    "SCHEDULING_REQUIRED",
)

#: The two §7 statuses that publish a count. `CALCULATED` is the resolved case;
#: `SCHEDULING_REQUIRED` publishes one too, because its open question is whether
#: one working day holds two operations rather than how many machines there are.
#: The other two publish `TBD-VENDOR-SIZING`: a requirement whose unit basis
#: cannot be reconciled has no figure whose meaning the workbook can state.
_COUNTED: Final = ("CALCULATED", "SCHEDULING_REQUIRED")

#: §0's prohibited identity. Prohibited as columns *and* as leaked cell text.
_PRODUCT_COLUMNS: Final = ("Drug Name", "Ingredient", "Strength")

#: Capacities and demands are spreadsheet decimals; two that differ by less
#: than this are the same number written twice, not a capacity discrepancy.
_TOLERANCE: Final = 1e-9

#: A requirement is shared -- and therefore subject to A5, A6 and A7's
#: multi-source rules -- from its second source record onward.
_SHARED: Final = 2

_QUANTITY: Final = "Conceptual Number of Equipment Required"
_DEMAND: Final = "Plant Capacity Requirement / Demand Basis"

Result = tuple[bool, str]
_NO_TAB_ONE: Final = (False, f"No '{COMBINED_TAB}' sheet to check.")
_NO_TAB_TWO: Final = (False, f"No '{FULL_TAB}' sheet to check.")


def a1(read: Read) -> Result:
    """A1 SOURCE COVERAGE -- every nonblank source row appears exactly once in
    Tab 2 with a unique Source Record ID."""
    if read.tab2 is None:
        return _NO_TAB_TWO
    seen: set[str] = set()
    for position, row in enumerate(read.tab2.rows, 1):
        sid = text(row[0]) if row else ""
        if not sid:
            return False, f"Tab 2 row {position} carries no Source Record ID."
        if sid in seen:
            return False, f"Source Record ID {sid} appears on more than one Tab 2 row."
        seen.add(sid)
    if not seen:
        return False, "Tab 2 holds no source records."
    return True, ""


def a2(read: Read) -> Result:
    """A2 DRIVER COVERAGE -- every Source Record ID maps to exactly one Tab-1
    configuration for its Option.

    Both directions matter and fail differently. An id no Tab-1 row cites is a
    source record the plant was never asked to equip; an id two rows cite under
    one Option is one record driving two purchases.
    """
    if read.tab1 is None or read.tab2 is None:
        return _NO_TAB_ONE if read.tab1 is None else _NO_TAB_TWO
    option_at = read.tab1at("Option (1/2/3)")
    source_option_at = read.sourceat("Option (1/2/3)")
    drivers: dict[tuple[str, str], int] = {}
    for row in read.tab1.rows:
        option = fold(value(row, option_at))
        for sid in split(value(row, read.tab1at(SOURCE_IDS))):
            drivers[(sid, option)] = drivers.get((sid, option), 0) + 1
    for sid, row in read.by_id().items():
        option = fold(value(row, source_option_at))
        count = drivers.get((sid, option), 0)
        if count != 1:
            return False, (
                f"{sid} drives {count} Tab 1 configurations under its own Option "
                f"{value(row, source_option_at)!r}; §10 requires exactly one."
            )
    return True, ""


def a3(read: Read) -> Result:
    """A3 PLANT VIEW -- Tab 1 opens on Sequence Number and carries no product
    identity, as a column heading or leaked into a cell.

    The cell sweep reads Tab 2 for the values to look for rather than matching
    a list of drug names spelled here: §0's prohibition is on this portfolio's
    identities, whatever they are, and a hard-coded list would pass the next
    portfolio by simply not knowing its products.
    """
    if read.tab1 is None:
        return _NO_TAB_ONE
    if fold(read.tab1.columns[0] if read.tab1.columns else "") != fold(PLANT_COLUMNS[0]):
        first = read.tab1.columns[0] if read.tab1.columns else "(none)"
        return False, f"Tab 1's first column is {first!r}, not {PLANT_COLUMNS[0]!r}."
    for name in _PRODUCT_COLUMNS:
        if column_at(read.tab1.columns, name) is not None:
            return False, f"Tab 1 carries a {name!r} column, which §0 prohibits."
    identities = {
        text(row[at])
        for name in _PRODUCT_COLUMNS
        if (at := read.sourceat(name)) is not None
        for row in (read.tab2.rows if read.tab2 else [])
        if at < len(row) and text(row[at])
    }
    for row in read.tab1.rows:
        for cell in row:
            for identity in identities:
                pattern = rf"(?<!\w){re.escape(identity)}(?!\w)"
                if re.search(pattern, text(cell), re.IGNORECASE):
                    return False, (
                        f"Tab 1 cell {text(cell)!r} leaks the product identity {identity!r}."
                    )
    return True, ""


def a4(read: Read) -> Result:
    """A4 STABLE IDENTITY -- one requirement family keeps one Sequence Number
    and one Equipment Requirement ID across Options.

    Checked as a bijection between the two columns. That is what catches an id
    that moved: the family's other Option rows still carry the original pairing,
    so the moved row makes one Sequence Number name two ids. A split is allowed
    to repeat an id -- §4 says splits use Configuration Variant -- and repeating
    an id under one Sequence Number is exactly what the bijection permits.
    """
    if read.tab1 is None:
        return _NO_TAB_ONE
    sequence_at = read.tab1at("Sequence Number")
    rid_at = read.tab1at("Equipment Requirement ID")
    by_sequence: dict[str, set[str]] = {}
    by_rid: dict[str, set[str]] = {}
    for row in read.tab1.rows:
        sequence, rid = value(row, sequence_at), value(row, rid_at)
        by_sequence.setdefault(sequence, set()).add(rid)
        by_rid.setdefault(rid, set()).add(sequence)
    for sequence, rids in by_sequence.items():
        if len(rids) > 1:
            return False, (
                f"Sequence Number {sequence} carries more than one Equipment "
                f"Requirement ID ({', '.join(sorted(rids))})."
            )
    for rid, sequences in by_rid.items():
        if len(sequences) > 1:
            return False, (
                f"{rid} carries more than one Sequence Number "
                f"({', '.join(sorted(sequences))})."
            )
    return True, ""


#: A5 compares the hard-GMP architecture across a shared row's members. SIP is
#: excluded and left to A9: §6.1 normalises it, and R1's autoclave twins -- one
#: source saying Yes and one No, merging *because* the Yes was corrected -- are
#: a correct merge that a strict SIP comparison would report as a violation.
_SHARING_FIELDS: Final = (
    "Equipment Category",
    "Equipment Function",
    "Contact Product? (Yes/No)",
    "Material of Construction",
    "CIP Required",
    "Cleaning Method",
    "Cleanroom Grade",
    "Differential Pressure Requirement",
    "Environmental Monitoring Requirement",
    "Utility Requirements",
    "HVAC Classification",
)


def a5(read: Read) -> Result:
    """A5 SHAREABILITY -- a multi-source requirement passes the hard sharing
    rules, and no two Option tiers are combined."""
    if read.tab1 is None or read.tab2 is None:
        return _NO_TAB_ONE if read.tab1 is None else _NO_TAB_TWO
    option_at = read.tab1at("Option (1/2/3)")
    source_option_at = read.sourceat("Option (1/2/3)")
    rid_at = read.tab1at("Equipment Requirement ID")
    for row in read.tab1.rows:
        members = read.cited(row)
        if len(members) < _SHARED:
            continue
        rid = value(row, rid_at)
        options = {fold(value(member, source_option_at)) for member in members}
        if options != {fold(value(row, option_at))}:
            return False, (
                f"{rid} shares source records across Option tiers "
                f"({', '.join(sorted(options))}); §10 forbids combining them."
            )
        for name in _SHARING_FIELDS:
            at = read.sourceat(name)
            values = {fold(value(member, at)) for member in members}
            if len(values) > 1:
                return False, (
                    f"{rid} shares source records that disagree on {name!r} "
                    f"({', '.join(sorted(values))}); they are not one machine."
                )
    return True, ""


def a6(read: Read) -> Result:
    """A6 PROCESS COVERAGE -- Processes Served names every grouped operation,
    and no source process disappears from the register entirely."""
    if read.tab1 is None or read.tab2 is None:
        return _NO_TAB_ONE if read.tab1 is None else _NO_TAB_TWO
    served_at = read.tab1at("Manufacturing Process(es) Served")
    operation_at = read.sourceat("Manufacturing Operation")
    covered: set[str] = set()
    #: Folded for comparison, quoted as written for the report -- a detail line
    #: naming "vial filling" sends its reader looking for a cell spelled that way.
    written: dict[str, str] = {}
    for row in (read.tab2.rows if read.tab2 else []):
        written.setdefault(fold(value(row, operation_at)), value(row, operation_at))
    for row in read.tab1.rows:
        served = {fold(part) for part in split(value(row, served_at))}
        covered |= served
        grouped = {fold(value(member, operation_at)) for member in read.cited(row)}
        missing = grouped - served
        if missing:
            return False, (
                f"{value(row, read.tab1at('Equipment Requirement ID'))} groups "
                f"{', '.join(sorted(written.get(m, m) for m in missing))} but does not "
                "name it in Processes Served."
            )
    lost = (set(written) - covered) - {""}
    if lost:
        return False, f"No Tab 1 row serves {', '.join(sorted(written[m] for m in lost))}."
    return True, ""


def a7(read: Read) -> Result:
    """A7 DEMAND -- shared demand uses the whole assigned workload, and the
    equipment count is not a blind sum of per-record counts.

    Both halves are only checkable where the numbers are numbers; a row whose
    demand is a joined text (`plant.py` writes one when a member's Daily
    Production does not parse) is reporting its own gap and is left to A8's
    status check rather than failed here for being honest about it.
    """
    if read.tab1 is None or read.tab2 is None:
        return _NO_TAB_ONE if read.tab1 is None else _NO_TAB_TWO
    demand_at, quantity_at = read.tab1at(_DEMAND), read.tab1at(_QUANTITY)
    daily_at = read.sourceat("Daily Production")
    count_at = read.sourceat("Number of Equipment Required")
    rid_at = read.tab1at("Equipment Requirement ID")
    for row in read.tab1.rows:
        members = read.cited(row)
        rid = value(row, rid_at)
        workload = [number(value(member, daily_at)) for member in members]
        stated = number(value(row, demand_at))
        if members and stated is not None and all(w is not None for w in workload):
            total = sum(w for w in workload if w is not None)
            if abs(stated - total) > _TOLERANCE:
                return False, (
                    f"{rid} states demand {stated:g} over source records totalling {total:g}."
                )
        if len(members) < _SHARED:
            continue
        counts = [number(value(member, count_at)) for member in members]
        quantity = number(value(row, quantity_at))
        if quantity is None or any(c is None for c in counts):
            continue
        agreed = {c for c in counts if c is not None}
        blind = sum(c for c in counts if c is not None)
        if (
            len(agreed) == 1
            and abs(quantity - blind) < _TOLERANCE
            and abs(blind - agreed.pop()) > _TOLERANCE
        ):
            return False, (
                f"{rid} states {quantity:g} machines, the sum of its {len(members)} source "
                f"records' counts; §10 forbids blindly summing per-record equipment counts."
            )
    return True, ""


def a8(read: Read) -> Result:
    """A8 CAPACITY MATH -- the status matches the arithmetic behind it, and no
    row states a capacity it does not have.

    Tab 1 carries no installed-capacity column, so the contradiction A8 can see
    is between three columns it does carry: a row calling itself CALCULATED
    while its demand exceeds unit capacity times quantity is claiming a machine
    that cannot do the work. That is the narrative contradiction §10 names.
    """
    if read.tab1 is None:
        return _NO_TAB_ONE
    status_at = read.tab1at("Capacity Calculation Status")
    quantity_at, demand_at = read.tab1at(_QUANTITY), read.tab1at(_DEMAND)
    capacity_at = read.sourceat("Equipment Capacity")
    rid_at = read.tab1at("Equipment Requirement ID")
    for row in read.tab1.rows:
        rid, status = value(row, rid_at), value(row, status_at)
        if status not in CAPACITY_STATUSES:
            return False, (
                f"{rid} carries Capacity Calculation Status {status!r}; §7 allows only "
                f"{', '.join(CAPACITY_STATUSES)}."
            )
        quantity = number(value(row, quantity_at))
        if (status in _COUNTED) != (quantity is not None):
            return False, (
                f"{rid} states {status} over quantity {value(row, quantity_at)!r}; "
                f"a number belongs with {' and '.join(_COUNTED)} and with neither of the "
                "other two."
            )
        capacities = {number(value(member, capacity_at)) for member in read.cited(row)}
        demand = number(value(row, demand_at))
        if quantity is None or demand is None or len(capacities) != 1:
            continue
        unit = capacities.pop()
        if unit is None:
            continue
        installed = unit * quantity
        if demand - installed > _TOLERANCE:
            return False, (
                f"{rid} states demand {demand:g} against installed capacity "
                f"{unit:g} x {quantity:g} = {installed:g}."
            )
    return True, ""


def a9(read: Read) -> Result:
    """A9 SIP -- Tab 1's SIP wording never outruns its own source records.

    Two directions, and they fail for different reasons. Stating Yes where every
    cited record says No invents a plant requirement nobody recorded. Stating No
    where a record says Yes is §6.1's legitimate correction -- but only when the
    row says so, because §9 requires every normalisation to be listed and an
    unexplained one is a GMP claim quietly dropped.
    """
    if read.tab1 is None or read.tab2 is None:
        return _NO_TAB_ONE if read.tab1 is None else _NO_TAB_TWO
    sip_at, notes_at = read.tab1at("SIP Required"), read.tab1at("Engineering Notes")
    source_sip_at = read.sourceat("SIP Required")
    rid_at = read.tab1at("Equipment Requirement ID")
    for row in read.tab1.rows:
        members = read.cited(row)
        if not members:
            continue
        stated = fold(value(row, sip_at))
        sources = {fold(value(member, source_sip_at)) for member in members}
        if stated in sources:
            continue
        rid = value(row, rid_at)
        if stated.startswith("y"):
            return False, (
                f"{rid} states SIP {value(row, sip_at)!r} where its source records say "
                f"{', '.join(sorted(sources))}; §6.1 only ever removes a claim."
            )
        if not value(row, notes_at):
            return False, (
                f"{rid} lowers SIP to {value(row, sip_at)!r} from "
                f"{', '.join(sorted(sources))} with no note; §9 requires every "
                "normalisation to be listed."
            )
    return True, ""


def a10(read: Read) -> Result:
    """A10 EM/HVAC -- changed wording is explained, and only a planning figure
    is labelled a design basis.

    §6.3's distinction is the one that matters: an air-change rate is an
    engineering assumption and earns the label; "ISO 5 (Grade A)" is a
    regulatory requirement, and labelling it tells a reader that something the
    source stated is unverified. A labelled value carrying no numeric figure is
    that mislabelling.
    """
    if read.tab1 is None or read.tab2 is None:
        return _NO_TAB_ONE if read.tab1 is None else _NO_TAB_TWO
    notes_at = read.tab1at("Engineering Notes")
    rid_at = read.tab1at("Equipment Requirement ID")
    pairs = (
        ("HVAC Classification / Design Basis", "HVAC Classification"),
        ("Environmental Monitoring Requirement", "Environmental Monitoring Requirement"),
    )
    for row in read.tab1.rows:
        members = read.cited(row)
        if not members:
            continue
        rid = value(row, rid_at)
        for plant_name, source_name in pairs:
            at, source_at = read.tab1at(plant_name), read.sourceat(source_name)
            stated = fold(value(row, at))
            sources = {fold(value(member, source_at)) for member in members}
            if stated in sources:
                continue
            if not value(row, notes_at):
                return False, (
                    f"{rid} restates {plant_name!r} as {value(row, at)!r} with no note; "
                    "§9 requires every normalisation to be listed."
                )
            if plant_name.endswith("Design Basis") and not re.search(r"\d", value(row, at)):
                return False, (
                    f"{rid} labels {value(row, at)!r} a DESIGN BASIS, but it states no "
                    "planning figure; §6.3 labels figures, not classifications."
                )
    return True, ""


def a11(read: Read) -> Result:
    """A11 DETAIL FIDELITY -- Tab 2 preserves every source field and record
    after the Source Record ID insertion."""
    if read.tab2 is None:
        return _NO_TAB_TWO
    width = len(read.tab2.columns)
    if width < _SHARED:
        return False, "Tab 2 carries no source columns beside the Source Record ID."
    for position, row in enumerate(read.tab2.rows, 1):
        if len(row) != width:
            return False, (
                f"Tab 2 row {position} holds {len(row)} cells against {width} columns; "
                "a source field did not survive the id insertion."
            )
    return True, ""


def a12(read: Read) -> Result:
    """A12 WORKBOOK/NONZERO -- exactly the three required sheets, and a nonzero
    input cannot yield a zero-row output."""
    required = (COMBINED_TAB, FULL_TAB, SUMMARY_TAB)
    present = [text(sheet.title) for sheet in read.sheets]
    for title in required:
        if sheet_of(read.sheets, title) is None:
            return False, f"The workbook has no {title!r} sheet."
    extra = [title for title in present if fold(title) not in {fold(t) for t in required}]
    if extra:
        return False, (
            f"The workbook carries {', '.join(repr(t) for t in extra)} beside the three "
            "§3.2 names."
        )
    tab1, tab2 = read.tab1, read.tab2
    if tab1 is None or tab2 is None:  # pragma: no cover - the loop above returned
        return False, "A required sheet is missing."
    if bool(tab2.rows) != bool(tab1.rows):
        empty = COMBINED_TAB if not tab1.rows else FULL_TAB
        return False, f"{empty!r} has zero data rows beside a tab that has some."
    return True, ""
