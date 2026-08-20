"""Step 3 §15 -- the Vendor Options sheet.

Forty-two columns in §15's order, one row per Equipment Requirement ID x Option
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

from typing import TYPE_CHECKING, Final

from pharma_layout.matrix.plantsource import PlantSource, Requirement
from pharma_layout.vendor.vendors import (
    CHOICES,
    LOOKUP_FAILED,
    Context,
    VendorCache,
    VendorModel,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.config.resolved import ResolvedConfig
    from pharma_layout.vendor.vendors import Context

__all__ = ["OPTION_COLUMNS", "UNRESOLVED", "context_for", "option_rows"]


def context_for(source: PlantSource, requirement: Requirement) -> Context | None:
    """The vendor cache key for this requirement, through its first cited record.

    `vendors.cache_key` folds five fields, one of which is Dosage Form -- product
    identity, which §0 keeps off Tab 1. §3 says to reach product context through
    Source Record IDs, and that is exactly what this is: the first cited record's
    dosage form, which is the same "first member" convention `cache_key`
    documents for a shared machine.

    Here rather than on `PlantSource` because `matrix` may not know what a vendor
    `Context` is -- `tests/test_static_guards.py` keeps the groups pointing one
    way, and a reader `ingest` and `tiers` both need cannot carry a vendor type.

    `None` where the citation names no record this workbook holds. That is a
    Tab 1 and Tab 2 that disagree, and it is A1's to report rather than this
    function's to paper over with a key built from half the fields.
    """
    at = {name: n for n, name in enumerate(source.source_columns)}
    if "Dosage Form" not in at:
        return None
    for sid in requirement.source_record_ids:
        row = source.by_record.get(sid)
        if row is None:
            continue
        return Context(
            category=requirement.category,
            operation=requirement.processes.split(";")[0].strip(),
            function=requirement.function,
            dosage_form=str(row[at["Dosage Form"]]).strip(),
            option=requirement.option,
        )
    return None

#: §15's forty-two, in §15's order. The supplied reference output carries
#: forty-one -- it drops `Status / Flags`, which is the column every unresolved
#: fact is named in, so it is the one a conformant file least ought to lose.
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

#: What a cell says when the fact behind it has not been established. Filterable,
#: countable by §16's assertions, and impossible to mistake for a field that is
#: legitimately empty.
UNRESOLVED: Final = "UNRESOLVED"

#: The columns Stage 1 cannot decide. Named here rather than left to fall
#: through a default, so the set is a list a reader can check against the stage
#: map at the top of the plan rather than a consequence of which branches
#: happened to be written.
_PENDING: Final[tuple[str, ...]] = (
    "Model Availability Status",
    "Capacity Basis",
    "Capacity Margin (%)",
    "Automation / Control Configuration",
    "Material / Product-Contact Compatibility",
    "Cleaning / CIP / SIP Compatibility",
    "Utility Compatibility",
    "HVAC / Cleanroom / Containment Compatibility",
    "Dimension Basis",
    "Service Clearance Front (m)",
    "Service Clearance Rear (m)",
    "Service Clearance Left (m)",
    "Service Clearance Right (m)",
    "Installed Layout Envelope L (m)",
    "Installed Layout Envelope W (m)",
    "Installed Layout Envelope Area per Unit (m2)",
    "Transport / Installation Requirement",
    "Technical Fit Score",
    "Evidence Confidence",
    "Primary Manufacturer Source",
    "Facility Use Status",
    "Status / Flags",
)


def option_rows(
    source: PlantSource, cache: VendorCache, *, config: ResolvedConfig | None
) -> tuple[tuple[object, ...], ...]:
    """§15's rows: every requirement, at every Choice §13 ranks."""
    return tuple(
        _row(requirement, source, cache, choice=choice, config=config)
        for requirement in source.requirements
        for choice in CHOICES
    )


def _row(
    requirement: Requirement,
    source: PlantSource,
    cache: VendorCache,
    *,
    choice: int,
    config: ResolvedConfig | None,
) -> tuple[object, ...]:
    context = context_for(source, requirement)
    model = cache.ranked(context, choice) if context is not None else None
    values: dict[str, object] = dict.fromkeys(_PENDING, UNRESOLVED)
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
            "Equipment Capacity": _sourced(model.capacity_display if model else None),
            "Number of Equipment Required": _count(requirement, model),
            "Equipment Length (m)": _dimension(model, "length_m"),
            "Equipment Width (m)": _dimension(model, "width_m"),
            "Equipment Height (m)": _dimension(model, "height_m"),
            "Indicative Equipment Cost INR / Range": _cost(model),
            "Secondary Source / Notes": _notes(requirement, context, model),
            "Customer Selection": "",
        }
    )
    # `config` is accepted and unused here on purpose: §10's vendor-specific
    # sizing is Stage C4's, and `units_required` is the function that will need
    # it. Threading it now means C4 changes one function rather than five
    # signatures.
    del config
    return tuple(values[column] for column in OPTION_COLUMNS)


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


def _count(requirement: Requirement, model: VendorModel | None) -> object:
    """§10's quantity is C4's. Until then Tab 1's own conceptual count stands.

    Copying it rather than recomputing is the honest interim: §7 already decided
    whether the arithmetic resolved, and its `Capacity Calculation Status` says
    which. A vendor-specific quantity needs the model's rated capacity
    reconciled against the demand basis, which is exactly what §10 describes and
    what C4 implements.
    """
    del model
    return requirement.conceptual_count or UNRESOLVED


def _dimension(model: VendorModel | None, field: str) -> object:
    value = None if model is None else getattr(model, field, None)
    return UNRESOLVED if value is None else float(value)


def _cost(model: VendorModel | None) -> object:
    if model is None:
        return UNRESOLVED
    if model.cost_low_inr is not None and model.cost_high_inr is not None:
        return f"{model.cost_low_inr}-{model.cost_high_inr}"
    return model.cost_inr


def _notes(
    requirement: Requirement, context: Context | None, model: VendorModel | None
) -> str:
    """§15's Secondary Source / Notes -- and where an absence is explained.

    Three cases reach this cell and a reader has to be able to tell them
    apart: no record cited, no cached answer for the context, or a cached
    answer whose only lead is a *comparable* model rather than a source.

    **A comparable-model reference is not a source citation, and must not be
    handed back as though it were one.** `VendorModel.source_model_reference`
    is the superseded output's `Source Model/Reference` column (see
    `vendors.py`'s `COLUMNS`): the comparable model whose figures were
    borrowed, at §7's E4 evidence level -- "[p]rovisional capacity/dimensions
    only; never exact model claim." Returning it bare would answer "what is
    the source of this row's facts" with exactly the substitution §7
    forbids: "When exact-model primary evidence is inaccessible, do not
    silently copy specifications from a similar model or distributor
    listing." The actual citation belongs in column 38, `Primary
    Manufacturer Source`, which this stage already leaves `UNRESOLVED` for
    Stage C2 to gather.
    """
    if context is None:
        return (
            "No Source Record ID on this requirement resolves to a Tab 2 row, so no "
            "product context could be compiled (§3)."
        )
    if model is None:
        return f"{LOOKUP_FAILED}: no cached model for {requirement.rid} at this Choice."
    if model.source_model_reference:
        return (
            "Cached model borrows figures from a comparable model, "
            f"{model.source_model_reference} (§7 E4) -- not a primary source; "
            "Primary Manufacturer Source (column 38) carries the citation once "
            "Stage C2 gathers evidence."
        )
    return (
        "Cached model records no primary manufacturer source; Primary Manufacturer "
        "Source (column 38) carries it once Stage C2 gathers evidence."
    )
