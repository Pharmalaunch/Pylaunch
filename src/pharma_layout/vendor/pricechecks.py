"""Step 3 §16's A22-A25 -- the four assertions the 24 Aug revision added.

Split from `assertions.py` for the reason `gmpchecks.py` was: that module is at
its 500-line budget, and four more checks do not fit. The split is by subject
rather than by size -- everything here judges what the revision introduced:
the model price, the cost it reconciles to, the zero-direct-site guarantee, and
Option 3's inclusion contract.

**Every one of these reads the written row rather than the cache behind it.**
That is deliberate and is what A5 already does for a price claim: an assertion
about a workbook has to judge the workbook, because the sheet is what makes the
claim to whoever opens it, whatever the record behind it held.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

from pharma_layout.vendor.model import SOURCED_BASES
from pharma_layout.vendor.option3 import (
    CONDITIONAL_CANDIDATE,
    DEPTH,
    FAMILY_LEVEL,
    LIMITED_PUBLIC_DATA,
    REPUTABLE_OEM_TIER,
    VENDOR_CONFIRMATION_REQUIRED,
    is_family_level,
    is_option3,
)
from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED
from pharma_layout.vendor.price import (
    CONFIRMED,
    CONFIRMED_RUNGS,
    PRICE_STATUSES,
    PROHIBITED_BASES,
)
from pharma_layout.vendor.readiness import RELEASES, release_of

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import PlantSource

__all__ = ["a22", "a23", "a24", "a25"]

Result = tuple[bool, str]

#: §2A's candidate ceiling, aliased so A25's failure message and
#: `option3.slots_for` cannot drift apart. A configuration over it is the one
#: A25 finding that could only come from a defect in this package rather than
#: from something the cache said.
_MAX_CANDIDATES: Final = DEPTH


def _at(column: str) -> int:
    return OPTION_COLUMNS.index(column)


def _named(rows: Sequence[Sequence[object]]) -> list[Sequence[object]]:
    """Rows that name a model, which are the ones §15 calls emitted.

    A row with no cached candidate states `UNRESOLVED` in all forty-four cells
    and is what §16's A1 means by "explicitly unresolved". Requiring a price of
    it would be requiring a price for a machine nobody found -- which is the
    fabrication §1 forbids, arrived at by way of an assertion.
    """
    at = _at("Equipment Model Name")
    return [row for row in rows if str(row[at]) not in (UNRESOLVED, "")]


def a22(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A22 MODEL PRICE -- a number on every emitted row, and a status that fits.

    Three findings, in the order a reader would want them:

    * a row with a model and no numeric price, which §15 forbids outright;
    * a status outside CONFIRMED/APPROXIMATE, which §15 fixes to exactly two;
    * a CONFIRMED status whose note names no P1 or P2 rung, which is the
      claim §7A permits only for exact-model evidence.
    """
    price_at, status_at = _at("Approx. Model price in INR"), _at("Model Price Status")
    note_at, rid_at = _at("Secondary Source / Notes"), _at("Equipment Requirement ID")
    emitted = _named(rows)

    unpriced = [
        str(row[rid_at])
        for row in emitted
        if not isinstance(price := row[price_at], int) or price <= 0
    ]
    if unpriced:
        return False, (
            f"{len(unpriced)} emitted row(s) carry no numeric INR model price, the "
            f"first being {unpriced[0]!r}; §15 requires one on every emitted row and "
            f"§7A's closest-known rule forbids leaving it blank. A basis §7A prohibits "
            f"({', '.join(PROHIBITED_BASES)}) is the one way this happens offline."
        )
    stray = [str(row[status_at]) for row in emitted if str(row[status_at]) not in PRICE_STATUSES]
    if stray:
        return False, (
            f"{len(stray)} emitted row(s) state a Model Price Status outside §15's two, "
            f"e.g. {stray[0]!r}."
        )
    overclaimed = [
        str(row[rid_at])
        for row in emitted
        if str(row[status_at]) == CONFIRMED
        and not any(f"price rung: {rung}" in str(row[note_at]) for rung in CONFIRMED_RUNGS)
    ]
    if overclaimed:
        return False, (
            f"{len(overclaimed)} row(s) claim CONFIRMED without a P1/P2 rung, the first "
            f"being {overclaimed[0]!r}; §7A permits CONFIRMED for exact-model OEM or "
            "authorized-distributor pricing only."
        )
    return True, ""


def a23(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A23 COST RECONCILIATION -- the two money columns agree, or say why not.

    §7A splits them: column 13 "is per one model/configuration unit and is not
    multiplied by Number of Equipment Required", and column 37 "is the later
    requirement/configuration-level amount". A23 is the arithmetic that ties the
    two, and it is checkable exactly where all three cells hold numbers -- a
    row with an unresolved quantity has no product to reconcile and states
    `UNRESOLVED` in the cost cell, which is the honest answer rather than an
    exemption.
    """
    price_at, units_at = _at("Approx. Model price in INR"), _at("Number of Equipment Required")
    cost_at, rid_at = _at("Indicative Equipment Cost INR / Range"), _at("Equipment Requirement ID")
    off: list[str] = []
    for row in rows:
        price, units, cost = row[price_at], row[units_at], row[cost_at]
        if not (isinstance(price, int) and isinstance(units, int) and isinstance(cost, int)):
            continue
        if cost != price * units:
            off.append(f"{row[rid_at]!s} ({price} x {units} != {cost})")
    if off:
        return False, (
            f"{len(off)} row(s) state a cost that is not the model price times the "
            f"quantity, the first being {off[0]}; A23 reconciles the two and a "
            "difference with no stated package basis is a double count or a lost unit."
        )
    return True, ""


def a24(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A24 CONTINUOUS NO-SITE EXECUTION -- nothing claims a site was opened.

    §1A's revision removed the "already authorized" escape: "There is no 'try
    once' or 'already authorized' exception in this instruction." So the check
    is no longer whether a fetch was permitted but whether one is claimed at
    all, and what the sheet can show is the shape of the claim -- a *price* that
    rests on a document, at a rung §7A grants only to content actually seen.

    A18 is the other half and looks the other way: it checks that a skipped or
    blocked source is named rather than smuggled through. Together they cover
    both failures -- a source claimed that was not reached, and a source reached
    that was not named.

    A blocked site is explicitly not a finding here. §16: "A blocked/inaccessible
    vendor site cannot cause FAIL by itself."
    """
    note_at, rid_at = _at("Secondary Source / Notes"), _at("Equipment Requirement ID")
    unsupported = [
        str(row[rid_at])
        for row in _named(rows)
        if any(f"cost basis: {basis}" in str(row[note_at]) for basis in SOURCED_BASES)
        and "http" not in str(row[note_at])
    ]
    if unsupported:
        return False, (
            f"{len(unsupported)} row(s) claim a published price with no document behind "
            f"it, the first being {unsupported[0]!r}; §7A's P1/P2 rungs require content "
            "that was actually retrieved, and a claim with no source is a site visit "
            "asserted rather than made."
        )
    return True, ""


def a25(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A25 OPTION 3 INCLUSION INTEGRITY -- the tier declares what it is.

    Four findings, each one of §2A's own sentences:

    * an Option 3 row that names a model and not the tier it was selected under,
      which leaves it indistinguishable from Tab 1's "Lowest-cost";
    * a family-level model name without §2A's two flags, which §2A says "never
      implies an exact manufacturer specification";
    * a conditional candidate missing either flag §9 requires beside it;
    * an Option 3 configuration released as FACILITY_INPUT_READY off a
      conditional leading row, which §2A forbids "until vendor evidence closes
      the hard-gate gap".

    The candidate ceiling is checked too, and it is the one finding that could
    only come from a defect here rather than from the cache: §2A allows three
    and `option3.slots_for` is what enforces it.
    """
    option_at, model_at = _at("Option"), _at("Equipment Model Name")
    flags_at, rid_at = _at("Status / Flags"), _at("Equipment Requirement ID")
    threes = [
        row
        for row in _named(rows)
        if is_option3(str(row[option_at]))
    ]

    untiered = [str(row[rid_at]) for row in threes if REPUTABLE_OEM_TIER not in str(row[flags_at])]
    if untiered:
        return False, (
            f"{len(untiered)} Option 3 row(s) do not declare §2A's tier, the first "
            f"being {untiered[0]!r}; without it the row is indistinguishable from one "
            "selected as Tab 1's lowest-cost architecture."
        )
    for rule, required in (
        (is_family_level, (FAMILY_LEVEL, VENDOR_CONFIRMATION_REQUIRED)),
        (None, (LIMITED_PUBLIC_DATA, VENDOR_CONFIRMATION_REQUIRED)),
    ):
        missing = [
            str(row[rid_at])
            for row in threes
            if (
                rule(str(row[model_at]))
                if rule is not None
                else CONDITIONAL_CANDIDATE in str(row[flags_at])
            )
            and not all(flag in str(row[flags_at]) for flag in required)
        ]
        if missing:
            return False, (
                f"{len(missing)} Option 3 row(s) omit {' and '.join(required)}, the "
                f"first being {missing[0]!r}; §2A requires them wherever a "
                "decision-relevant fact is unverified."
            )
    over = [
        key
        for key, count in _per_configuration(threes).items()
        if count > _MAX_CANDIDATES
    ]
    if over:
        return False, (
            f"{len(over)} Option 3 configuration(s) emit more than §2A's {DEPTH} "
            f"candidates, the first being {over[0]}."
        )
    conditional = {
        _configuration(row) for row in threes if CONDITIONAL_CANDIDATE in str(row[flags_at])
    }
    released = [
        key
        for key, (status, _) in release_of(rows).items()
        if status == RELEASES[0] and key in conditional
    ]
    if released:
        return False, (
            f"{len(released)} Option 3 configuration(s) are FACILITY_INPUT_READY on a "
            f"conditional candidate, the first being {released[0]}; §2A forbids that "
            "until vendor evidence closes the hard-gate gap."
        )
    return True, ""


def _configuration(row: Sequence[object]) -> tuple[str, str, str]:
    return (
        str(row[_at("Equipment Requirement ID")]),
        str(row[_at("Option")]),
        str(row[_at("Configuration Variant")]),
    )


def _per_configuration(rows: Sequence[Sequence[object]]) -> dict[tuple[str, str, str], int]:
    found: dict[tuple[str, str, str], int] = {}
    for row in rows:
        key = _configuration(row)
        found[key] = found.get(key, 0) + 1
    return found
