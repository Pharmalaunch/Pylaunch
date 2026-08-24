"""Step 3 §15 -- the Vendor Options sheet.

Forty-four columns in §15's order, one row per Equipment Requirement ID x Option
x Configuration Variant x Choice. The identity columns are *copied* from Tab 1
rather than recomputed: §2 makes Equipment Requirement ID the stable
plant-equipment identity, and a second derivation of a value whose whole purpose
is to be the same one is how the two come to differ.

**An unfilled column states `UNRESOLVED`, never a blank.** §1 forbids
fabricating manufacturer, model, capacity, dimension, clearance, utility, price,
compliance, availability or second-choice facts -- and a blank cell is a
fabrication the reader performs on the tool's behalf, because a blank is what a
genuinely empty field looks like too. The one exception is `Customer Selection`,
which §15 says stays blank absent an explicit selection: there is no open
question there to name.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Final

from pharma_layout.matrix.plantsource import PlantSource, Requirement
from pharma_layout.vendor.capacity import capacity_report
from pharma_layout.vendor.cells import (
    ONLY_ONE_VERIFIED_CHOICE,
    UNRESOLVED,
    automation_cell,
    compat_cell,
    confidence_cell,
    cost_cell,
    cost_note,
    fit_cell,
    flags_cell,
    notes_cell,
    price_cell,
    price_status_cell,
    source_cell,
)
from pharma_layout.vendor.clusters import cluster_of
from pharma_layout.vendor.envelope import envelope_of
from pharma_layout.vendor.gates import gate_report
from pharma_layout.vendor.model import units_required
from pharma_layout.vendor.option3 import DEPTH, flags_for, slots_for
from pharma_layout.vendor.ranking import fit_score
from pharma_layout.vendor.readiness import status_of
from pharma_layout.vendor.sizing import extract_daily_demand
from pharma_layout.vendor.structure import components_of, structures_in
from pharma_layout.vendor.vendors import CHOICES, VendorCache, VendorModel

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.config.resolved import ResolvedConfig
    from pharma_layout.vendor.envelope import Envelope
    from pharma_layout.vendor.model import Sizing

__all__ = [
    "ONLY_ONE_VERIFIED_CHOICE",
    "OPTION_COLUMNS",
    "UNRESOLVED",
    "choices_for",
    "cluster_for",
    "option_rows",
]


#: The rank a Choice slot carries when §13 verified no candidate for it. No
#: cache entry is ranked 0, so `VendorCache.ranked` answers `None` and the row
#: states `UNRESOLVED` throughout -- which is what §16's A1 means by
#: "explicitly unresolved", and what keeps §13 from fabricating a second choice
#: to fill §15's grid.
_NO_CANDIDATE_RANK: Final = 0


def cluster_for(source: PlantSource, requirement: Requirement) -> str:
    """§6's cluster key for this requirement, and so its cache key.

    Replaces `context_for`, which reached through Source Record IDs into Tab 2
    for a Dosage Form -- product identity, and the reason one plant question was
    being asked once per drug. §6's axes are all on Tab 1, so nothing has to be
    reached for.
    """
    del source
    return cluster_of(requirement).key

#: §15's forty-four, in §15's order.
#:
#: Forty-two until the 24 Aug revision, which inserted `Approx. Model price in
#: INR` and `Model Price Status` at 13 and 14 and moved every column after them
#: two places right. A15 fixes all three positions by number rather than only by
#: name, so this tuple's *order* is as much of the contract as its contents --
#: a reader addressing the sheet by index gets a different cell if either price
#: column drifts.
OPTION_COLUMNS: Final[tuple[str, ...]] = (
    "Sequence Number",
    "Equipment Requirement ID",
    "Option",
    "Configuration Variant",
    "Choice",
    "Manufacturing Stage(s)",
    "Manufacturing Process(es) Served",
    "Equipment Category",
    "Equipment Requirement / Name",
    "Equipment Function",
    "Equipment Manufacturer",
    "Equipment Model Name",
    "Approx. Model price in INR",
    "Model Price Status",
    "Model Availability Status",
    "Equipment Capacity",
    "Capacity Basis",
    "Number of Equipment Required",
    "Capacity Margin (%)",
    "Automation / Control Configuration",
    "Material / Product-Contact Compatibility",
    "Cleaning / CIP / SIP Compatibility",
    "Utility Compatibility",
    "HVAC / Cleanroom / Containment Compatibility",
    "Equipment Length (m)",
    "Equipment Width (m)",
    "Equipment Height (m)",
    "Dimension Basis",
    "Service Clearance Front (m)",
    "Service Clearance Rear (m)",
    "Service Clearance Left (m)",
    "Service Clearance Right (m)",
    "Installed Layout Envelope L (m)",
    "Installed Layout Envelope W (m)",
    "Installed Layout Envelope Area per Unit (m2)",
    "Transport / Installation Requirement",
    "Indicative Equipment Cost INR / Range",
    "Technical Fit Score",
    "Evidence Confidence",
    "Primary Manufacturer Source",
    "Secondary Source / Notes",
    "Facility Use Status",
    "Customer Selection",
    "Status / Flags",
)

def option_rows(
    source: PlantSource, cache: VendorCache, *, config: ResolvedConfig | None
) -> tuple[tuple[object, ...], ...]:
    """§15's rows: every requirement, at every Choice §13 ranks.

    §4's structures are computed once for the whole register rather than per
    row: ALTERNATIVE_ARCHITECTURE is decided by how many Configuration Variants
    an Equipment Requirement ID carries, which is a property of the set and
    cannot be read off a single requirement.
    """
    structures = structures_in(source)
    rows: list[tuple[object, ...]] = []
    for requirement in source.requirements:
        structure = structures[requirement.key]
        choices, sole = choices_for(
            requirement,
            cache,
            cluster_for(source, requirement),
            structure=structure,
            config=config,
        )
        rows.extend(
            _row(
                requirement,
                source,
                cache,
                choice=choice,
                rank=rank,
                config=config,
                structure=structure,
                # §13's flag belongs on both rows of a requirement where only
                # one candidate verified: the reader of either needs to know
                # the second Choice is not an offer.
                sole=sole,
            )
            for choice, rank in choices
        )
    return tuple(rows)


def choices_for(
    requirement: Requirement,
    cache: VendorCache,
    key: str,
    *,
    structure: str,
    config: ResolvedConfig | None,
) -> tuple[tuple[tuple[int, int], ...], bool]:
    """§13's Choice numbers for one requirement -- two as a ceiling, not a count.

    Three cases, and the third is the one a naive reading gets wrong:

    * **two released candidates** -- both Choices, unflagged;
    * **exactly one released** -- one Choice, flagged ONLY_ONE_VERIFIED_CHOICE;
    * **none released** -- **both slots**, unresolved.

    Returns the ``(emitted choice, cache rank)`` pairs and whether §13 verified
    only one solution. The pairs carry two different numbers because §13 numbers
    the *emitted* Choices by compliance while the cache ranks candidates by the
    research that found them; the flag is separate because it cannot be inferred
    from them -- a sole verified solution and a blocked spare beside it produce
    two ordinary-looking ranks.

    §13's flag is for a *verified* single solution. A cluster nobody researched
    has verified nothing, and collapsing it to one row would state a §13 finding
    the evidence does not support -- while §16's A1 COVERAGE asks for exactly
    that case to be "explicitly unresolved". So the unresearched row keeps both
    slots and says `UNRESOLVED` in them, which is what it is.
    """
    # §2A's third slot, taken only where a third candidate was researched.
    # `CHOICES` is the *research* target and stays at two; the sheet's grain is
    # this, which is why the two are different names.
    slots = slots_for(
        requirement.option,
        held=sum(1 for choice in (*CHOICES, DEPTH) if cache.ranked(key, choice) is not None),
    )
    released = [
        choice
        for choice in slots
        if (model := cache.ranked(key, choice)) is not None
        and gate_report(
            requirement,
            model,
            structure=structure,
            sizing=_sizing_for(requirement, model, config),
        ).released
    ]
    if len(released) == 1:
        # §9 permits a failed candidate to appear "as a blocked candidate if
        # needed for traceability", and that is the better second slot: a real
        # researched machine with a real cost and real dimensions, carrying the
        # gate that stopped it. Blanking it reads as "nothing was found" when
        # what happened is "something was found and rejected".
        spare = next((c for c in slots if c not in released), _NO_CANDIDATE_RANK)
        if cache.ranked(key, spare) is None:
            spare = _NO_CANDIDATE_RANK
        # §13: "Choice 1 is the highest-ranked complete compliant solution." A
        # sole survivor *is* that solution whatever rank the research gave it,
        # so it is stated as Choice 1 -- emitting it as Choice 2 would leave the
        # configuration with no leading row for §14 to judge.
        #
        # The second slot is still emitted, and that is §16's A1 rather than
        # §13: every Equipment Requirement ID x Option x Variant x Choice must
        # be "represented by a complete solution, explicitly unresolved, or
        # blocked", and a row that is simply absent is none of the three. It is
        # paired with rank 0, which no cache entry carries, so `cache.ranked`
        # returns None and the row names no model -- §13's "no second choice is
        # fabricated" holds, while §15's grid stays a grid.
        return (((1, released[0]), (2, spare)), True)
    return (tuple((choice, choice) for choice in slots), len(released) == 1)


def _sizing_for(
    requirement: Requirement, model: VendorModel | None, config: ResolvedConfig | None
) -> Sizing | None:
    """§9's capacity gate needs a sizing; §10's columns are still C4's.

    The gate asks whether aggregate plant demand is satisfiable, which is a
    different question from §10's Capacity Basis and Capacity Margin cells --
    so computing it here is not doing C4's work early, it is answering §9's
    own gate. ``None`` where there is nothing to divide, which the gate reports
    as unresolved rather than passing.

    **A prose demand basis is not the same failure as a missing rate.** §8:
    "Equipment that is not production-rate-limited -- storage, a QC workflow,
    a sampling booth -- takes one unit whatever the volume". `demand_basis` on
    the revised Step 2 workbook is stated as prose ("300 pallet positions at
    15-25 C") for exactly the site-configured systems §8 names, and giving up
    on the row would size every rack in the plant to nothing. A rate-limited
    model with a prose demand *is* unresolved -- the division cannot happen,
    and defaulting to 1 would under-provision a plant whose demand is real but
    wrongly worded -- but a non-rate-limited one is not, and `units_required`
    already returns 1 for it whatever demand is passed. `Decimal(0)` is the
    honest stand-in: it says nothing was divided and matches what a bare "0"
    from the input would have.
    """
    if model is None or config is None:
        return None
    try:
        demand: Decimal = Decimal(requirement.demand_basis)
    except (ArithmeticError, ValueError):
        # `demand_basis` on the revised Step 2 workbook is prose --
        # "12,000 vials/h rated throughput (installed 144,000 vials/day)"
        # for a filling line -- so the pure-Decimal parse fails on almost
        # everything. `extract_daily_demand` reads the first "N/day" or
        # "N/h" out of that prose, which is what the reference workbook's
        # own tool does; without it 208 of 293 rows have no quantity and
        # every Indicative Cost cell reads UNRESOLVED.
        extracted = extract_daily_demand(requirement.demand_basis)
        if extracted is not None:
            demand = extracted
        elif model.throughput_limited:
            return None
        else:
            demand = Decimal(0)
    if demand <= 0 and model.throughput_limited:
        return None
    return units_required(demand, model, config=config)


def _row(
    requirement: Requirement,
    source: PlantSource,
    cache: VendorCache,
    *,
    choice: int,
    rank: int,
    config: ResolvedConfig | None,
    structure: str,
    sole: bool,
) -> tuple[object, ...]:
    key = cluster_for(source, requirement)
    # `rank` indexes the cache; `choice` numbers the row. They differ where a
    # sole surviving candidate was researched second -- see `choices_for`.
    model = cache.ranked(key, rank)
    sizing = _sizing_for(requirement, model, config)
    report = gate_report(requirement, model, structure=structure, sizing=sizing)
    score = (
        None
        if model is None
        else fit_score(model, report=report, sizing=sizing, option=requirement.option)
    )
    report_c = capacity_report(requirement, model, sizing, config=config)
    # §11: "capture positions/capacity, rack/bay geometry... instead of
    # inventing a machine footprint" for a site-configured system. A cached
    # model's own body-plus-clearance figures are real numbers even here --
    # the register's own "Material Receipt & Verification System" cluster
    # carries one -- so the exclusion has to be structural rather than resting
    # on the clearance prose happening to be unparseable.
    envelope = (
        None if model is None or structure == "SITE_CONFIGURED_SYSTEM" else envelope_of(model)
    )
    status, why = status_of(
        requirement,
        model,
        report=report,
        capacity=report_c,
        envelope=envelope,
        structure=structure,
    )
    values: dict[str, object] = {}
    values.update(
        {
            "Sequence Number": requirement.sequence,
            "Equipment Requirement ID": requirement.rid,
            "Option": requirement.option,
            "Configuration Variant": requirement.variant,
            "Choice": choice,
            "Manufacturing Stage(s)": requirement.stages,
            "Manufacturing Process(es) Served": requirement.processes,
            "Equipment Category": requirement.category,
            "Equipment Requirement / Name": requirement.name,
            "Equipment Function": requirement.function,
            "Equipment Manufacturer": _sourced(model.manufacturer if model else None),
            "Equipment Model Name": _sourced(model.model if model else None),
            "Approx. Model price in INR": price_cell(model),
            "Model Price Status": price_status_cell(model),
            "Model Availability Status": _sourced(
                None if model is None else model.model_availability
            ),
            "Equipment Capacity": _sourced(model.capacity_display if model else None),
            "Capacity Basis": report_c.basis,
            "Capacity Margin (%)": UNRESOLVED
            if report_c.margin_pct is None
            else round(report_c.margin_pct, 1),
            "Number of Equipment Required": UNRESOLVED
            if report_c.units is None
            else report_c.units,
            "Equipment Length (m)": _dimension(model, "length_m"),
            "Equipment Width (m)": _dimension(model, "width_m"),
            "Equipment Height (m)": _dimension(model, "height_m"),
            "Dimension Basis": _sourced(None if model is None else model.dimension_source),
            "Service Clearance Front (m)": _face(envelope, "front"),
            "Service Clearance Rear (m)": _face(envelope, "rear"),
            "Service Clearance Left (m)": _face(envelope, "left"),
            "Service Clearance Right (m)": _face(envelope, "right"),
            "Installed Layout Envelope L (m)": _metres(envelope, "length_m"),
            "Installed Layout Envelope W (m)": _metres(envelope, "width_m"),
            "Installed Layout Envelope Area per Unit (m2)": _metres(envelope, "area_m2"),
            "Transport / Installation Requirement": _installation(envelope, structure),
            "Indicative Equipment Cost INR / Range": cost_cell(model, report_c.units),
            "Evidence Confidence": confidence_cell(model),
            "Primary Manufacturer Source": source_cell(model),
            "Secondary Source / Notes": _components(requirement, structure)
            + cost_note(model)
            + notes_cell(requirement, model),
            "Customer Selection": "",
            "Facility Use Status": status,
            "Status / Flags": flags_cell(
                sole=sole,
                capacity=report_c,
                why=why,
                tier=flags_for(requirement.option, model, report),
            ),
            "Automation / Control Configuration": automation_cell(requirement, report),
            "Material / Product-Contact Compatibility": compat_cell(
                report, "product contact / MOC"
            ),
            "Cleaning / CIP / SIP Compatibility": compat_cell(
                report, "cleaning / CIP", "sterilization / SIP"
            ),
            "Technical Fit Score": fit_cell(score, report),
            "Utility Compatibility": compat_cell(report, "utilities"),
            "HVAC / Cleanroom / Containment Compatibility": compat_cell(
                report, "aseptic barrier / sterile path", "containment", "environment"
            ),
        }
    )
    # Indexed rather than `.get`: every one of §15's forty-four is set above
    # since Stage C4 emptied the pending list, so a column this dict has no
    # entry for is a bug that must surface here rather than reach the sheet as
    # an `UNRESOLVED` nobody wrote.
    return tuple(values[column] for column in OPTION_COLUMNS)


def _components(requirement: Requirement, structure: str) -> str:
    """§4's Component IDs, for a composite requirement only.

    §4: "retain the original Equipment Requirement ID and add deterministic
    Component IDs such as C01, C02 internally/output notes" and "preserve each
    component as a separate physical unit record in the row notes". This is that
    record, and §16's A10 checks it is here -- without it a composite arrives
    downstream as one machine and the layout is short a body.
    """
    if structure != "COMPOSITE_MANDATORY":
        return ""
    parts = components_of(requirement)
    if not parts:
        return ""
    return f"{structure}: {'; '.join(parts)}. "


def _sourced(value: str | None) -> str:
    """A cached fact, or the token that says none was cached.

    Takes the resolved field rather than `(model, field_name)`: the banned
    `str(x or "")` idiom (`test_static_guards.py`) is what silently turned a
    NaN differential-pressure cell into the string `"nan"`, and a `getattr`
    detour through a field name is exactly the kind of indirection that idiom
    hides behind. Every field this stage sources is already typed `str` on
    `VendorModel`, so the caller resolves it directly and there is nothing
    left to stringify blindly.
    """
    return value or UNRESOLVED


def _dimension(model: VendorModel | None, field: str) -> object:
    value = None if model is None else getattr(model, field, None)
    return UNRESOLVED if value is None else float(value)


def _face(envelope: Envelope | None, face: str) -> object:
    """§11's one clearance cell -- filled only where the whole envelope was.

    Reads off `envelope.clearances` rather than calling `clearances_of` again:
    §11's four cells and the three envelope cells below are one derivation,
    and a row that shows a Front figure while Installed Layout Envelope L
    stays `UNRESOLVED` would be the sheet contradicting itself about whether
    this unit's footprint is known.
    """
    if envelope is None:
        return UNRESOLVED
    value: Decimal | None = getattr(envelope.clearances, face)
    return UNRESOLVED if value is None else float(value)


def _metres(envelope: Envelope | None, field: str) -> object:
    """§11's installed L / W / area -- blank unless the whole envelope is known."""
    if envelope is None:
        return UNRESOLVED
    return float(getattr(envelope, field))


def _installation(envelope: Envelope | None, structure: str) -> str:
    """§15's Transport / Installation Requirement cell.

    A SITE_CONFIGURED_SYSTEM row states so directly rather than whatever the
    envelope derivation produced: §11 asks this stage to "capture
    positions/capacity, rack/bay geometry... instead of inventing a machine
    footprint" for a site-configured system, and racking's own clearance
    prose states an aisle width for the truck that services it -- floor space
    the *site* provides, not this one bay's own service clearance. Reporting
    that aisle figure here as though it were the bay's installation
    requirement would be exactly the fabricated footprint §11 forbids.
    """
    if structure == "SITE_CONFIGURED_SYSTEM":
        return "SITE_CONFIGURED"
    if envelope is None:
        return UNRESOLVED
    return envelope.installation or UNRESOLVED
