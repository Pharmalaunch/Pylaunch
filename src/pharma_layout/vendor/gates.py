"""Step 3 §9 -- the eleven hard technical/GMP gates.

§9 is a comparison, and each gate needs both sides: what the requirement
demands (Tab 1's GMP columns) and what the candidate supports (Stage C3's
`supports_*` fields on `VendorModel`). Two of the eleven need neither --
complete function is decided by §4's structure, and capacity by the sizing
already computed -- which is why `gate_report` takes both.

**Four outcomes, not two.** §9 names rejection and HARD_GATE_UNRESOLVED as
distinct outcomes, and the register forces a third distinction on top: measured
on the tracked register, 27 of its 90 requirements are non-contact and
unclassified, so five of the eleven gates have nothing to bind on there.
Calling that a pass claims a compliance nobody established; calling it
unresolved withholds every warehouse rack in the plant forever.
`NOT_APPLICABLE` is the honest answer and does not block release.

**REJECT outranks UNRESOLVED.** A candidate with one established failure and
one unestablished gate is rejected, not unresolved: the failure is a fact, and
a gap elsewhere does not soften it.

**A missing candidate is UNRESOLVED, never REJECT.** `VendorCache.ranked`
returns ``None`` wherever a cluster was not researched. That is a gap in the
research, not a finding about a machine, and reporting it as a rejection would
put a fabricated verdict on a model nobody ever named -- which is exactly what
§16's A5 AUTHENTICITY forbids.

Nothing here reaches the network.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from pharma_layout.vendor.model import SUPPORT_UNKNOWN

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Callable

    from pharma_layout.matrix.plantsource import Requirement
    from pharma_layout.vendor.model import Sizing, VendorModel

__all__ = ["GATES", "OUTCOMES", "GateReport", "GateVerdict", "gate_report"]

#: §9's table, in §9's order.
GATES: Final[tuple[str, ...]] = (
    "complete function",
    "capacity",
    "product contact / MOC",
    "cleaning / CIP",
    "sterilization / SIP",
    "aseptic barrier / sterile path",
    "containment",
    "automation / data integrity",
    "utilities",
    "environment",
    "qualification",
)

OUTCOMES: Final[tuple[str, ...]] = ("PASS", "REJECT", "UNRESOLVED", "NOT_APPLICABLE")

#: Which `supports_*` field answers which gate. The two gates absent from this
#: map -- complete function and capacity -- are decided structurally, because no
#: statement by a vendor settles either: whether the requirement is a composite
#: is §4's finding, and whether the demand is met is arithmetic.
_FIELDS: Final[dict[str, str]] = {
    "product contact / MOC": "supports_moc",
    "cleaning / CIP": "supports_cleaning",
    "sterilization / SIP": "supports_sterilisation",
    "aseptic barrier / sterile path": "supports_barrier",
    "containment": "supports_containment",
    "automation / data integrity": "supports_automation",
    "utilities": "supports_utilities",
    "environment": "supports_environment",
    "qualification": "supports_qualification",
}

_VERDICTS: Final[dict[str, str]] = {
    "supported": "PASS",
    "not_supported": "REJECT",
    SUPPORT_UNKNOWN: "UNRESOLVED",
}

#: What a gate says when there is no candidate to judge.
_NO_CANDIDATE: Final = "no candidate was researched for this cluster."

_YES: Final = "y"

#: How a register spells "this room carries no classification".
_UNCLASSIFIED_MARKERS: Final[tuple[str, ...]] = ("unclassified", "not-classified", "cnc")

#: Grades at which §9's aseptic-barrier gate binds. An isolator or RABS is
#: mandated by the sterile zone, not by the machine.
_ASEPTIC_MARKERS: Final[tuple[str, ...]] = ("grade a", "grade b", "iso 5")


def _states(value: str) -> bool:
    return value.strip().casefold().startswith(_YES)


def _classified(grade: str) -> bool:
    """Whether a `Cleanroom Grade` cell names an actual classification."""
    folded = " ".join(grade.split()).casefold()
    return bool(folded) and not any(marker in folded for marker in _UNCLASSIFIED_MARKERS)


@dataclass(frozen=True, slots=True)
class GateVerdict:
    """One gate's outcome, and why.

    The detail travels with the outcome because a rejected gate is a purchasing
    decision: a reader needs the reason, not only the verdict.
    """

    gate: str
    outcome: str
    detail: str


@dataclass(frozen=True, slots=True)
class GateReport:
    """§9's eleven, judged together."""

    verdicts: tuple[GateVerdict, ...]

    @property
    def status(self) -> str:
        """§9's own words for the three states a candidate can end in."""
        outcomes = {verdict.outcome for verdict in self.verdicts}
        if "REJECT" in outcomes:
            return "REJECTED"
        if "UNRESOLVED" in outcomes:
            return "HARD_GATE_UNRESOLVED"
        return "RELEASED"

    @property
    def released(self) -> bool:
        """Whether §13 may rank this candidate at all.

        §13: "Rank only after hard gates"; §9: a row carrying an unresolved
        mandatory condition "must not receive an ordinary compliant Technical
        Fit Score or be ranked as a released Choice".
        """
        return self.status == "RELEASED"

    def of(self, gate: str) -> GateVerdict:
        """One named gate, for the §15 columns built from a subset of them."""
        return next(verdict for verdict in self.verdicts if verdict.gate == gate)


def _aseptic(requirement: Requirement) -> bool:
    """Whether the room mandates an isolator, RABS or closed sterile path.

    Read off the grade rather than the machine: the barrier is required by the
    zone the machine stands in, not by the machine's own datasheet.
    """
    folded = requirement.grade.casefold()
    return any(marker in folded for marker in _ASEPTIC_MARKERS)


#: Which requirement fact makes each gate bind. Gates absent from this map bind
#: everywhere on purpose: the register states automation, utilities and
#: qualification on every row it writes, and every machine a plant buys has to
#: be controlled, serviced and qualified.
_BINDS_ON: Final[dict[str, Callable[[Requirement], bool]]] = {
    "product contact / MOC": lambda r: _states(r.contact_product),
    "cleaning / CIP": lambda r: _states(r.cip),
    "sterilization / SIP": lambda r: _states(r.sip),
    "aseptic barrier / sterile path": _aseptic,
    # Containment is weakened by what the product touches or by the room it is
    # touched in, so either alone is enough to bind the gate.
    "containment": lambda r: _states(r.contact_product) or _classified(r.grade),
    "environment": lambda r: _classified(r.grade),
}


def _applicable(gate: str, requirement: Requirement) -> bool:
    """Whether §9's gate has anything to bind on for this requirement."""
    binds = _BINDS_ON.get(gate)
    return True if binds is None else binds(requirement)


def _structural(
    gate: str, structure: str, sizing: Sizing | None, model: VendorModel | None
) -> GateVerdict:
    """§9's two gates that no `supports_*` field answers."""
    if gate == "complete function":
        if model is None:
            return GateVerdict(gate, "UNRESOLVED", _NO_CANDIDATE)
        if structure == "COMPOSITE_MANDATORY":
            return GateVerdict(
                gate,
                "UNRESOLVED",
                "§4 composite: every mandatory component must pass independently, "
                "and one cached record describes one machine.",
            )
        return GateVerdict(gate, "PASS", f"§4 structure {structure} is satisfied by one record.")
    if sizing is None:
        return GateVerdict(gate, "UNRESOLVED", "no sizing was computed for this row.")
    if sizing.unit_mismatch:
        return GateVerdict(gate, "UNRESOLVED", f"unit basis unreconciled: {sizing.unit_mismatch}.")
    return GateVerdict(gate, "PASS", f"{sizing.units} unit(s) meet aggregate plant demand.")


def gate_report(
    requirement: Requirement,
    model: VendorModel | None,
    *,
    structure: str,
    sizing: Sizing | None,
) -> GateReport:
    """§9's eleven gates for one candidate against one requirement."""
    verdicts: list[GateVerdict] = []
    for gate in GATES:
        if gate not in _FIELDS:
            verdicts.append(_structural(gate, structure, sizing, model))
            continue
        if not _applicable(gate, requirement):
            verdicts.append(
                GateVerdict(gate, "NOT_APPLICABLE", "the requirement states no such demand.")
            )
            continue
        if model is None:
            verdicts.append(GateVerdict(gate, "UNRESOLVED", _NO_CANDIDATE))
            continue
        stated = getattr(model, _FIELDS[gate])
        verdicts.append(GateVerdict(gate, _VERDICTS[stated], f"candidate states {stated}."))
    return GateReport(tuple(verdicts))
