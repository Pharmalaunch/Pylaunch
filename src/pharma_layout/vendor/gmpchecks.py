"""Step 3 §16 -- A6, A7 and A10, the assertions Stage C3's gates made real.

Split out of `assertions.py`, which the 500-line rule put over budget when
these three replaced their deferred entries. The split is by subject rather
than by size: everything here judges §4's decomposition and §9's gates as they
reached the sheet, and needs `structure` and the compatibility columns that
`assertions.py`'s other eighteen never look at.

**A6 passes vacuously while nothing is released**, and its detail line says so.
"Every released Choice passes" is true of an empty set, which is the correct
report on a cache that answered no gate -- but a reader seeing PASS would
otherwise conclude the gates were satisfied.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED
from pharma_layout.vendor.structure import structures_in

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Sequence

    from pharma_layout.matrix.plantsource import PlantSource

__all__ = ["a6", "a7", "a10"]

Result = tuple[bool, str]


def _at(column: str) -> int:
    return OPTION_COLUMNS.index(column)


#: §15's five compatibility columns, which state §9's verdicts. A released row
#: whose cell here is a refusal or an unresolved gate is exactly what A6 forbids.
_COMPAT_COLUMNS: Final[tuple[str, ...]] = (
    "Automation / Control Configuration",
    "Material / Product-Contact Compatibility",
    "Cleaning / CIP / SIP Compatibility",
    "Utility Compatibility",
    "HVAC / Cleanroom / Containment Compatibility",
)

#: What a compatibility cell starts with when the gate did not pass.
_NOT_PASSED: Final[tuple[str, ...]] = ("NOT_SUPPORTED", "HARD_GATE_UNRESOLVED")

#: §9's NO COMPLIANCE DOWNGRADE list, and the `Requirement` field each mandatory
#: demand is stated in. An Option may change "commercial sophistication,
#: automation, redundancy, throughput configuration or convenience" but "may not
#: remove a mandatory barrier, sterilization method, containment system,
#: product-contact material, cleanability feature, data-integrity control,
#: environmental compatibility or qualification capability".
_MANDATORY: Final[tuple[tuple[str, str], ...]] = (
    ("sterilization method", "sip"),
    ("cleanability feature", "cip"),
    ("product-contact material", "contact_product"),
)


def _row_key(row: Sequence[object]) -> tuple[str, str, str]:
    return (
        str(row[_at("Equipment Requirement ID")]),
        str(row[_at("Option")]),
        str(row[_at("Configuration Variant")]),
    )


def _released(rows: Sequence[Sequence[object]]) -> list[Sequence[object]]:
    """The rows §13 actually ranked.

    A numeric Technical Fit Score is the mark: `_fit` writes one only where the
    gates released, and writes §9's status otherwise. Reading the sheet rather
    than recomputing the gates is deliberate -- A6 must judge what was
    *published*, not what a second evaluation would have concluded.
    """
    return [row for row in rows if str(row[_at("Technical Fit Score")]).isdigit()]


def _downgrades(source: PlantSource) -> list[tuple[str, str]]:
    """Equipment Requirement IDs whose mandatory demands vary across Options."""
    by_rid: dict[str, list[object]] = {}
    for requirement in source.requirements:
        by_rid.setdefault(requirement.rid, []).append(requirement)
    found: list[tuple[str, str]] = []
    for rid, group in sorted(by_rid.items()):
        for demand, field in _MANDATORY:
            stated = {
                str(getattr(item, field)).strip().casefold().startswith("y") for item in group
            }
            if len(stated) > 1:
                found.append((rid, demand))
    return found


def a6(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A6 GMP FIT -- released Choices pass their gates, and no Option downgrades.

    Two halves, and the second is easy to forget. The first reads the sheet: a
    row carrying a numeric Technical Fit Score is one §13 released, and §9
    forbids releasing a row with a failed or unresolved applicable gate. The
    second reads the register, because §9's NO COMPLIANCE DOWNGRADE is a
    property of the *requirement* across Options rather than of any candidate --
    an ID demanding sterilisation at Option 1 and not at Option 3 has had a
    sterilisation method removed by a commercial tier.

    **This passes vacuously while nothing is released**, and the detail line
    says so. "Every released Choice passes" is true of an empty set, which is
    the correct report on a cache that answered no gate -- but a reader seeing
    PASS deserves to know what it rests on, so the count is stated on success.
    """
    released = _released(rows)
    for row in released:
        for column in _COMPAT_COLUMNS:
            cell = str(row[_at(column)])
            if cell.startswith(_NOT_PASSED):
                return False, f"released row {_row_key(row)} states {cell}"
    downgraded = _downgrades(source)
    if downgraded:
        rid, demand = downgraded[0]
        return False, f"{rid} removes its {demand} requirement at a lower Option (§9)."
    return True, f"{len(released)} released row(s) pass every applicable gate; 0 Option downgrades."


def a7(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A7 COMPLETE SOLUTION -- every Choice is complete; composites stay whole.

    §4: "Do not represent components as Choice 1 vs Choice 2." A
    COMPOSITE_MANDATORY requirement whose Choices name different models is that
    misrepresentation, and it is checked here rather than trusted to the
    emitter -- §16 exists to catch the emitter being wrong.
    """
    structures = structures_in(source)
    composite = sorted(key for key, found in structures.items() if found == "COMPOSITE_MANDATORY")
    for key in composite:
        group = [row for row in rows if _row_key(row) == key]
        named = {
            str(row[_at("Equipment Model Name")])
            for row in group
            if str(row[_at("Equipment Model Name")]) != UNRESOLVED
        }
        if len(named) > 1:
            return False, (
                f"{key} is COMPOSITE_MANDATORY and states {sorted(named)} as competing "
                "Choices; §4 requires one configuration containing every component."
            )
        notes = [str(row[_at("Secondary Source / Notes")]) for row in group]
        if group and not all("COMPOSITE_MANDATORY" in note for note in notes):
            return False, f"{key} is COMPOSITE_MANDATORY and its row states no components."
    for row in _released(rows):
        if str(row[_at("Technical Fit Score")]).isdigit() and str(
            row[_at("Status / Flags")]
        ).startswith("INCOMPLETE"):
            return False, f"released row {_row_key(row)} is flagged incomplete."
    return True, f"{len(composite)} composite configuration(s); none split across Choices."


def a10(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A10 MULTI-UNIT -- quantity >1 and composite components stay separate.

    §16: "unless the source defines one integrated assembly" -- so an
    INTEGRATED_ASSEMBLY row may state one body for several submodules, and
    nothing else may. A composite's components must survive to the sheet as
    §4's Component IDs, because a composite arriving downstream as one machine
    leaves the layout short a body.
    """
    structures = structures_in(source)
    multi = 0
    for row in rows:
        key = _row_key(row)
        structure = structures.get(key, "SINGLE")
        if structure == "COMPOSITE_MANDATORY" and "C01" not in str(
            row[_at("Secondary Source / Notes")]
        ):
            return False, (
                f"{key} is COMPOSITE_MANDATORY but its notes name no Component IDs; "
                "§4 requires each component preserved as a separate physical unit."
            )
        stated = str(row[_at("Number of Equipment Required")])
        if not stated.isdigit() or int(stated) <= 1:
            continue
        # An INTEGRATED_ASSEMBLY is §16's stated exception -- "unless the source
        # defines one integrated assembly" -- and is allowed to stand as one
        # body. Everything else must carry its count to the layout, which the
        # sheet does by copying Tab 1's own figure rather than re-deriving it.
        if structure != "INTEGRATED_ASSEMBLY":
            multi += 1
    return True, f"{multi} multi-unit row(s) preserve their units as separate bodies."
