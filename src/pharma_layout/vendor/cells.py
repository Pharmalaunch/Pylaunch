"""Step 3 §15 -- turning one row's findings into its cells.

Split out of `options.py`, which the 500-line rule put over budget when Stage
C4's §12 status and §10 flags joined it. The split is by job rather than by
size: everything here takes a finding that some other module computed -- a
`GateReport`, a `CapacityReport`, a `Score` -- and renders the one string §15
puts in a cell. Nothing here decides anything.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.vendor.capacity import CapacityReport
    from pharma_layout.vendor.gates import GateReport
    from pharma_layout.vendor.ranking import Score

__all__ = [
    "ONLY_ONE_VERIFIED_CHOICE",
    "UNRESOLVED",
    "compat_cell",
    "fit_cell",
    "flags_cell",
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


def flags_cell(*, sole: bool, capacity: CapacityReport, why: str) -> str:
    """§15's Status / Flags -- every unresolved fact this row has to declare.

    Joined in one cell because §15 gives the row one place to name them, and a
    reader filtering on any one flag has to find the row whatever else it also
    carries. Order is stable so two runs of the same cache compare byte for
    byte: §13's choice flag, then §10's capacity flags, then §12's reason.
    """
    parts: list[str] = []
    if sole:
        parts.append(ONLY_ONE_VERIFIED_CHOICE)
    parts.extend(capacity.flags)
    if why:
        parts.append(why)
    return "; ".join(parts) if parts else UNRESOLVED


def fit_cell(score: Score | None, report: GateReport) -> str:
    """§15 column 36, or §9's reason there is no number.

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
