"""Step 3 §13 -- mapping, choice and ranking rules.

§13 gives the weighting outright -- "GMP/process fit 35%; capacity fit 20%;
evidence/facility-readiness confidence 20%; maintainability/service/qualification
support 10%; utility/environment fit 10%; commercial fit to Option 5%" -- so the
weights here are a transcription, not a tuning parameter. They are deliberately
**not** in the LUT: a configurable weight is a way to tune a run into
compliance, and §13 states these as the recommendation to follow.

§13's first rule is an ordering constraint rather than a formula: "Rank only
after hard gates." `fit_score` enforces it by returning ``None`` for any
candidate whose `GateReport` is not released, which is §9's "must not receive an
ordinary compliant Technical Fit Score" stated as a type rather than trusted to
a caller.

Nothing here reaches the network, and nothing reads a clock or a PRNG -- the
tie-break is a total order over values already on the candidate, so the same
pool orders the same way on every run.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Final

from pharma_layout.vendor.evidence import LEVELS
from pharma_layout.vendor.option3 import is_option3

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Sequence

    from pharma_layout.vendor.gates import GateReport
    from pharma_layout.vendor.model import Sizing, VendorModel

__all__ = [
    "OPTION3_WEIGHTS",
    "WEIGHTS",
    "Candidate",
    "Score",
    "fit_score",
    "tie_break",
    "weights_for",
]

#: §13's six for Options 1 and 2, verbatim. They sum to 100 and a change here is
#: a spec change.
WEIGHTS: Final[dict[str, int]] = {
    "gmp": 35,
    "capacity": 20,
    "evidence": 20,
    "service": 10,
    "utility": 10,
    "commercial": 5,
}

#: §13's six for Option 3, verbatim: "GMP/process evidence 30%; process/technology
#: and capacity plausibility 20%; established pharmaceutical-OEM capability 15%;
#: service/qualification support 15%; evidence/facility-planning usability 15%;
#: commercial fit 5%."
#:
#: Two tables rather than one with an override, because the *axes* differ and not
#: only their weights. Options 1 and 2 weigh utility/environment fit; Option 3
#: weighs established OEM capability and does not mention utilities. Folding them
#: into one table would need an axis weighted zero in each, and a zero-weighted
#: axis reads as "measured and found irrelevant" rather than "not on this tier's
#: list".
OPTION3_WEIGHTS: Final[dict[str, int]] = {
    "gmp": 30,
    "capacity": 20,
    "oem": 15,
    "service": 15,
    "evidence": 15,
    "commercial": 5,
}

#: §7's ladder as a score: E1 is an exact fact about the named model, E5 an
#: engineering bound. Anything unstated is absent from this map and scores zero
#: rather than a middling default -- "nobody asked" is not partial confidence.
_EVIDENCE: Final[dict[str, Decimal]] = {
    level: Decimal(len(LEVELS) - index) / Decimal(len(LEVELS))
    for index, level in enumerate(LEVELS)
}

_MAX_RATING: Final = Decimal(5)

#: Headroom past which more capacity stops being better. §9 asks for "practical
#: headroom" and a plant sized at several times its demand is over-bought, so
#: the score stops rewarding margin here rather than rising without limit.
_PRACTICAL_HEADROOM: Final = Decimal("0.5")

#: What an over-sized candidate keeps. Not zero: it does meet the demand, which
#: an undersized one does not.
_OVERSIZED = Decimal("0.75")

#: What a rate-limited candidate with no stated capacity keeps. Half, because
#: the demand may or may not be met and neither reading is established.
_UNKNOWN_CAPACITY = Decimal("0.5")


@dataclass(frozen=True, slots=True)
class Score:
    """§13's weighted total, and the parts it was built from.

    The parts travel with the total because a total alone cannot be argued
    with: a reader comparing two Choices needs to see which axis separated them.
    """

    total: int
    parts: dict[str, Decimal]


@dataclass(frozen=True, slots=True)
class Candidate:
    """One scored, gated candidate, in the shape §13's tie-break reads.

    Flattened out of `VendorModel` and `Sizing` on purpose: the tie-break is a
    §13 rule about five named quantities, and giving it exactly those five keeps
    it from quietly depending on a sixth.
    """

    choice: int
    total: int
    evidence: str
    margin: Decimal
    readiness: Decimal
    envelope: Decimal
    cost: int


def _gmp(report: GateReport) -> Decimal:
    """The share of *applicable* gates that passed.

    NOT_APPLICABLE gates leave the denominator rather than counting as passes:
    a warehouse rack with five inapplicable gates must not outscore a sterile
    filler that passed all eleven.
    """
    binding = [verdict for verdict in report.verdicts if verdict.outcome != "NOT_APPLICABLE"]
    if not binding:
        return Decimal(1)
    passed = sum(1 for verdict in binding if verdict.outcome == "PASS")
    return Decimal(passed) / Decimal(len(binding))


def _capacity(sizing: Sizing | None) -> Decimal:
    """How well the sizing answers aggregate plant demand.

    An unreconciled unit basis scores zero rather than being skipped: §9 treats
    it as a gate failure, and a score that ignored it would rank a machine whose
    rate nobody could compare against the demand.
    """
    if sizing is None or sizing.unit_mismatch:
        return Decimal(0)
    if sizing.effective_capacity is None:
        return Decimal(0) if sizing.rate_limited else _UNKNOWN_CAPACITY
    demand = sizing.demand_per_day
    if demand <= 0:
        return Decimal(1)
    installed = sizing.effective_capacity * Decimal(sizing.units)
    margin = (installed - demand) / demand
    if margin < 0:
        return Decimal(0)
    return Decimal(1) if margin <= _PRACTICAL_HEADROOM else _OVERSIZED


def _gate_share(report: GateReport, *gates: str) -> Decimal:
    """The share of the named gates that passed, ignoring inapplicable ones."""
    verdicts = [report.of(gate) for gate in gates]
    binding = [verdict for verdict in verdicts if verdict.outcome != "NOT_APPLICABLE"]
    if not binding:
        return Decimal(1)
    return Decimal(sum(1 for verdict in binding if verdict.outcome == "PASS")) / Decimal(
        len(binding)
    )


def capacity_margin(sizing: Sizing | None) -> Decimal:
    """Installed capacity over demand, less one -- §13's tie-break quantity.

    Zero where there is nothing to compare, which orders such a candidate below
    any that states a real margin without inventing a figure for it.
    """
    if sizing is None or sizing.unit_mismatch or sizing.effective_capacity is None:
        return Decimal(0)
    demand = sizing.demand_per_day
    if demand <= 0:
        return Decimal(0)
    return (sizing.effective_capacity * Decimal(sizing.units) - demand) / demand


def weights_for(option: str) -> dict[str, int]:
    """§13's weighting for this row's Option.

    Takes Tab 1's label rather than an ordinal so every caller reads the Option
    the same way -- `option3.ordinal` is the one place that knows `3 -
    Lowest-cost` is a three.
    """
    return OPTION3_WEIGHTS if is_option3(option) else WEIGHTS


def fit_score(
    model: VendorModel,
    *,
    report: GateReport,
    sizing: Sizing | None,
    option: str = "",
) -> Score | None:
    """§13's Technical Fit Score, or ``None`` where §9 forbids one.

    The requirement is not a parameter: everything §13 weighs about it is
    already folded into ``report``, and taking it again would invite a second,
    divergent reading of the same demand columns. ``option`` is the exception
    and has to be passed, because since the 24 Aug revision §13 weighs Option 3
    on a different six axes -- it defaults to Options 1 and 2's table so a
    caller that does not care still gets §13's original weighting rather than
    no score.

    Every part is computed whichever table applies, and the table decides which
    of them count. That is deliberate: a part is a measurement of the candidate
    and does not become untrue because this tier does not weigh it, and
    `Score.parts` is what a reader compares two Choices with.
    """
    if not report.released:
        return None
    parts: dict[str, Decimal] = {
        "gmp": _gmp(report),
        "capacity": _capacity(sizing),
        "evidence": _EVIDENCE.get(model.evidence_level, Decimal(0)),
        "service": _gate_share(report, "qualification"),
        "utility": _gate_share(report, "utilities", "environment"),
        "commercial": min(model.market_rating, _MAX_RATING) / _MAX_RATING,
        # §2A's eligibility indicator, which is a fact about the *manufacturer*
        # rather than about a gate -- so it is read off the record and not off
        # the report. `unknown` scores zero, which is what "no indicator was
        # visible" is worth: §2A says brand familiarity alone is insufficient.
        "oem": Decimal(1) if model.supports_oem_capability == "supported" else Decimal(0),
    }
    weights = weights_for(option)
    total = sum((parts[axis] * weights[axis] for axis in weights), start=Decimal(0))
    return Score(int(total.to_integral_value()), parts)


def tie_break(candidates: Sequence[Candidate]) -> tuple[Candidate, ...]:
    """§13's deterministic order: score, then its five named tie-breaks.

    "Tie-break deterministically: stronger primary evidence -> larger practical
    capacity margin -> stronger facility readiness -> smaller supported
    installed envelope -> lower supported commercial cost."

    Choice number is the final key. Every §13 key can tie, and without a total
    order the result would depend on the order the pool arrived in -- which is
    the reproducibility guarantee `tests/test_static_guards.py::TestDeterminism`
    exists to protect.
    """

    def key(candidate: Candidate) -> tuple[Decimal, ...]:
        return (
            -Decimal(candidate.total),
            -_EVIDENCE.get(candidate.evidence, Decimal(0)),
            -candidate.margin,
            -candidate.readiness,
            candidate.envelope,
            Decimal(candidate.cost),
            Decimal(candidate.choice),
        )

    return tuple(sorted(candidates, key=key))
