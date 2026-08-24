"""Step 3 §15 -- turning one row's findings into its cells.

Split out of `options.py`, which the 500-line rule put over budget when Stage
C4's §12 status and §10 flags joined it. The split is by job rather than by
size: everything here takes a finding that some other module computed -- a
`GateReport`, a `CapacityReport`, a `Score` -- and renders the one string §15
puts in a cell. Nothing here decides anything.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from pharma_layout.vendor.evidence import STATUSES, confidence, dimension_level
from pharma_layout.vendor.model import LOOKUP_FAILED
from pharma_layout.vendor.price import (
    describe,
    indicative_cost,
    model_price,
    price_status,
    rung_of,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Sequence

    from pharma_layout.matrix.plantsource import Requirement
    from pharma_layout.vendor.capacity import CapacityReport
    from pharma_layout.vendor.gates import GateReport
    from pharma_layout.vendor.model import VendorModel
    from pharma_layout.vendor.ranking import Score

__all__ = [
    "ONLY_ONE_VERIFIED_CHOICE",
    "UNRESOLVED",
    "automation_cell",
    "compat_cell",
    "confidence_cell",
    "cost_cell",
    "cost_note",
    "fit_cell",
    "flags_cell",
    "notes_cell",
    "price_cell",
    "price_status_cell",
    "source_cell",
]

#: What a cell says when the fact behind it has not been established.
#: Filterable, countable by §16's assertions, and impossible to mistake for a
#: field that is legitimately empty.
#:
#: It lives here rather than in `options.py` so this module can stay a leaf:
#: `options` imports these renderers, so a renderer importing back into
#: `options` would be a cycle. `options` re-exports both names, which is the
#: import every other module already uses.
UNRESOLVED: Final = "UNRESOLVED"

#: §13: "If only one complete compliant solution is verified, output one and
#: flag ONLY_ONE_VERIFIED_CHOICE."
ONLY_ONE_VERIFIED_CHOICE: Final = "ONLY_ONE_VERIFIED_CHOICE"


def flags_cell(
    *,
    sole: bool,
    capacity: CapacityReport,
    why: str,
    tier: Sequence[str] = (),
) -> str:
    """§15's Status / Flags -- every unresolved fact this row has to declare.

    Joined in one cell because §15 gives the row one place to name them, and a
    reader filtering on any one flag has to find the row whatever else it also
    carries. Order is stable so two runs of the same cache compare byte for
    byte: §2A's tier flags, then §13's choice flag, then §10's capacity flags,
    then §12's reason.

    §2A's go first deliberately. `CONDITIONAL_CANDIDATE` changes what the whole
    row *is* -- a visibility candidate rather than an offer -- and a reader
    skimming a long cell should meet that before the detail of which gate is
    open.
    """
    parts: list[str] = list(tier)
    if sole:
        parts.append(ONLY_ONE_VERIFIED_CHOICE)
    parts.extend(capacity.flags)
    if why:
        parts.append(why)
    return "; ".join(parts) if parts else UNRESOLVED


def fit_cell(score: Score | None, report: GateReport) -> str:
    """§15 column 38, or §9's reason there is no number.

    §9: a row carrying an unresolved mandatory GMP condition "must not receive
    an ordinary compliant Technical Fit Score". So the cell states the gate
    status instead -- which is a fact about what was checked, where a number
    would be a compliance claim the evidence does not carry.
    """
    return report.status if score is None else str(score.total)


def compat_cell(report: GateReport, *gates: str) -> str:
    """§15's compatibility cell for one or more of §9's gates.

    Several of §15's columns cover more than one gate -- HVAC / Cleanroom /
    Containment is three -- so the cell states the *worst* outcome among them
    and names which gate produced it. A cell that summarised them any other way
    would hide a rejection behind two passes, which is the one thing a
    compatibility column must never do.

    `NOT_APPLICABLE` is reported only when every gate the column covers is
    inapplicable: a column with one binding gate has a real answer, and saying
    "not applicable" would throw it away.
    """
    verdicts = [report.of(gate) for gate in gates]
    for outcome, label in (("REJECT", "NOT_SUPPORTED"), ("UNRESOLVED", "HARD_GATE_UNRESOLVED")):
        found = next((verdict for verdict in verdicts if verdict.outcome == outcome), None)
        if found is not None:
            return f"{label}: {found.gate} -- {found.detail}"
    if all(verdict.outcome == "NOT_APPLICABLE" for verdict in verdicts):
        return "NOT_APPLICABLE"
    return "SUPPORTED"


def price_cell(model: VendorModel | None) -> object:
    """§15 column 13 -- one unit of the named model, as a number.

    §15 requires "a native numeric INR value for every emitted row", so this
    returns an ``int`` and not a formatted string: a column of text cannot be
    summed, and a capital figure that has to be retyped to be added up is one
    nobody checks.

    `UNRESOLVED` where §7A supports no figure -- see :func:`price.model_price`
    for the two ways that happens. §16's A22 counts those rows.
    """
    price = model_price(model)
    return UNRESOLVED if price is None else price


def price_status_cell(model: VendorModel | None) -> str:
    """§15 column 14 -- CONFIRMED or APPROXIMATE, and nothing else.

    Except on a row with no price at all, which states `UNRESOLVED`. §15 fixes
    two legal values for this column, but both are claims *about a figure*, and
    a row that named no model has none for either to describe -- writing
    APPROXIMATE there would be a confidence claim about something that does not
    exist.
    """
    rung = rung_of(model)
    return UNRESOLVED if rung is None else price_status(rung)


def confidence_cell(model: VendorModel | None) -> str:
    """§15 column 39 -- what this row's three kinds of fact rest on.

    `UNRESOLVED` for a row that named no model: there is nothing to have
    evidence *about*, and a composite cell reading `Technical UNSTATED /
    Dimensions UNSTATED / Price none` says the same thing at four times the
    length while looking like a measurement.
    """
    if model is None:
        return UNRESOLVED
    rung = rung_of(model)
    return confidence(
        technical=model.evidence_level or UNRESOLVED,
        dimensions=dimension_level(model.dimension_source),
        # `none` rather than a weaker rung: §7A refuses some bases outright, and
        # a rung is a claim about which of the six supported the figure.
        rung="none" if rung is None else rung,
        status=price_status_cell(model),
    )


def cost_cell(model: VendorModel | None, units: int | None) -> object:
    """§15 column 37 -- what the requirement costs, not what one machine does.

    The distinction is §7A's quantity rule and §16's A23 checks it: column 13
    "is per one model/configuration unit and is not multiplied by Number of
    Equipment Required", while this column "is the later
    requirement/configuration-level amount". Until the 24 Aug revision one
    column tried to be both, so a plant needing three of a machine was costed
    for one of it.
    """
    cost = indicative_cost(model_price(model), units)
    return UNRESOLVED if cost is None else cost


def cost_note(model: VendorModel | None) -> str:
    """§7A's rung, the band, the basis, and the URL where the basis claims one.

    Stated beside the figure rather than instead of it: a reader summing the
    column needs one number, and a reader challenging the sum needs to know
    which lines are published prices and which are engineering judgement.

    The rung leads because it is the fact §15 asks be preserved that the status
    column cannot carry. P3 and P6 are both APPROXIMATE and a reader treats
    them differently -- one is a real listing for this model, the other is
    somebody's arithmetic over three other machines.
    """
    if model is None:
        return ""
    rung = rung_of(model)
    parts = [
        f"price rung: {rung} ({price_status(rung)}) -- {describe(rung)}"
        if rung is not None
        else f"price rung: none -- {model.cost_basis} may not price a model (§7A)",
        f"cost basis: {model.cost_basis}",
    ]
    if model.cost_low_inr is not None and model.cost_high_inr is not None:
        parts.append(f"band {model.cost_low_inr:,}-{model.cost_high_inr:,} INR")
    if model.price_source_url:
        parts.append(model.price_source_url)
    if model.market_tier:
        parts.append(f"tier: {model.market_tier}")
    return "; ".join(parts) + ". "


def automation_cell(requirement: Requirement, report: GateReport) -> str:
    """§15 column 20 -- what this Option's machine is, and whether it fits.

    Two facts, because §13 asks for both: the Option-specific configuration
    delta ("what is different about this tier's machine") and §9's verdict on
    it. Before Stage C5 the cell carried only the verdict, which said whether
    the machine passed without ever saying which machine it was -- and all
    three Options carried the same one.
    """
    verdict = compat_cell(report, "automation / data integrity")
    stated = " ".join(requirement.automation.split())
    return f"{stated} -- {verdict}" if stated else verdict


# Moved here from `options.py`, which the 500-line rule put over budget when
# §15's two price columns arrived. Both belong here by this module's own
# rule -- each takes a finding and renders the one string §15 puts in a cell --
# and `options` was only their first home because that is where they were
# written.

def notes_cell(requirement: Requirement, model: VendorModel | None) -> str:
    """§15's Secondary Source / Notes -- and where an absence is explained.

    Two cases reach this cell and a reader has to be able to tell them apart:
    no cached answer for this cluster, or a cached answer whose only lead is a
    *comparable* model rather than a source. §6's cluster key is a pure
    function of Tab 1 (`cluster_for`), so there is no third case here where the
    key itself could not be built -- that failure mode belonged to the
    superseded `context_for`, which reached through Source Record IDs into
    Tab 2 for a Dosage Form and could come back empty-handed.

    **A comparable-model reference is not a source citation, and must not be
    handed back as though it were one.** `VendorModel.source_model_reference`
    is the superseded output's `Source Model/Reference` column (see
    `vendors.py`'s `COLUMNS`): the comparable model whose figures were
    borrowed, at §7's E4 evidence level -- "[p]rovisional capacity/dimensions
    only; never exact model claim." Returning it bare would answer "what is
    the source of this row's facts" with exactly the substitution §7
    forbids: "When exact-model primary evidence is inaccessible, do not
    silently copy specifications from a similar model or distributor
    listing." The actual citation belongs in column 40, `Primary
    Manufacturer Source`, which states it directly once the cache carries one.
    """
    if model is None:
        return f"{LOOKUP_FAILED}: no cached model for {requirement.rid} at this Choice."
    if model.source_model_reference:
        return (
            "Cached model borrows figures from a comparable model, "
            f"{model.source_model_reference} (§7 E4) -- not a primary source; "
            "Primary Manufacturer Source (column 40) carries the citation where "
            "the cache states one."
        )
    return (
        "Cached model records no primary manufacturer source; Primary Manufacturer "
        "Source (column 40) states so directly."
    )


def source_cell(model: VendorModel | None) -> str:
    """§15 column 40 -- the source, or what stopped it being one.

    §15: "A URL discovered but not substantively accessed must not be
    represented as E1 verification; record it with INTERACTIVE_ACCESS_SKIPPED
    or SOURCE_BLOCKED". So a row whose fetch was skipped or blocked states the
    status here rather than the address: a link a reader would follow and find
    nothing behind is worse than a word saying nobody followed it.
    """
    if model is None:
        return UNRESOLVED
    if model.source_status != STATUSES[0]:
        return model.source_status
    return model.source_url or UNRESOLVED
