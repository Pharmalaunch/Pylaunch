"""Step 3 §12 and §14 -- row-level Facility Use Status and the release gate.

§12 asks one question of every row: may the facility stage size a room from
this. Three answers, and the ladder errs downward by design -- PROVISIONAL's
bound "must not understate likely space", and NOT_READY "must not silently drive
final room dimensions".

**VERIFIED_FOR_LAYOUT is unreachable on an estimated dimension, and that is the
point.** §12 requires body dimensions "verified from primary manufacturer
evidence". Measured on the Stage C3 cache, `dimension_source` is a professional
estimate on 50 of 56 models and a comparable model on the other 6, with no E1
evidence anywhere -- so every row lands PROVISIONAL or NOT_READY. §14 still
admits the configuration, because it accepts "conservatively bounded
PROVISIONAL_FOR_LAYOUT"; what it does not admit is a row claiming more than it
has.

Nothing here reaches the network.
"""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Sequence

    from pharma_layout.matrix.plantsource import Requirement
    from pharma_layout.vendor.capacity import CapacityReport
    from pharma_layout.vendor.envelope import Envelope
    from pharma_layout.vendor.gates import GateReport
    from pharma_layout.vendor.model import VendorModel

__all__ = ["RELEASES", "STATUSES", "release_of", "status_of"]

#: §12's table, best first.
STATUSES: Final[tuple[str, ...]] = (
    "VERIFIED_FOR_LAYOUT",
    "PROVISIONAL_FOR_LAYOUT",
    "NOT_READY_FOR_LAYOUT",
)

#: What `dimension_source` has to say before §12 calls a dimension verified.
_PRIMARY_DIMENSION: Final = "manufacturer datasheet"

#: §7's level at which a fact is about the named model rather than a family or
#: an estimate. §12 wants identity *and* dimensions verified, so this and
#: :data:`_PRIMARY_DIMENSION` must both hold -- they answer different halves,
#: and either alone leaves the other unestablished.
_PRIMARY_EVIDENCE: Final = "E1"


def status_of(
    requirement: Requirement,
    model: VendorModel | None,
    *,
    report: GateReport,
    capacity: CapacityReport,
    envelope: Envelope | None,
    structure: str,
) -> tuple[str, str]:
    """§12's status for one row, and the reason it landed there.

    ``requirement`` is accepted and unused: everything §12 weighs about it is
    already folded into ``report`` and ``capacity``, and reading its GMP columns
    again here would be a second, divergent judgement of the same facts. It
    stays in the signature because §12 is a per-requirement rule and a caller
    holding a row should not have to know which of its parts this needs.
    """
    del requirement
    if model is None:
        return STATUSES[2], "No candidate was researched for this cluster."
    if not report.released:
        return STATUSES[2], (
            f"§9's gates did not release this candidate ({report.status}); it is not a "
            "layout input at all until they do."
        )

    # §12's closing veto, gathered before the promotion rather than after: each
    # of these "could enlarge the room", so neither may be outvoted by the other
    # being clean.
    #
    # §12 names a third -- "missing mandatory composite component" -- which is
    # deliberately absent here because it cannot be reached: §9's complete
    # function gate returns UNRESOLVED for every COMPOSITE_MANDATORY structure,
    # so such a row fails `report.released` above and never arrives. Repeating
    # the check would be a branch no test could exercise. `structure` stays in
    # the signature because §12 states the rule and a reader looking for it
    # should find this note rather than an absence.
    del structure
    vetoes: list[str] = []
    if capacity.units is None:
        # Reachable where §9's capacity gate passes but no quantity follows: a
        # rate-limited model with no effective capacity and no unit mismatch.
        # The mismatch case is caught upstream by that gate.
        vetoes.append("quantity is unresolved")
    if envelope is None:
        vetoes.append(
            "no bounded installed envelope -- clearance direction is not determinable"
        )

    if len(vetoes) > 1:
        return STATUSES[2], (
            "Two or more facility-defining facts are unresolved: "
            + "; ".join(vetoes)
            + ". §12 permits PROVISIONAL only where a conservative, transparent bound "
            "makes conceptual planning safe, and two gaps are not a bound."
        )
    if vetoes:
        return STATUSES[1], (
            f"Bounded for conceptual planning, but {vetoes[0]} -- §12 forbids VERIFIED "
            "while that could enlarge the room."
        )
    verified = (
        model.dimension_source.strip().casefold() == _PRIMARY_DIMENSION
        and model.evidence_level == _PRIMARY_EVIDENCE
    )
    if not verified:
        stated = model.dimension_source.strip() or "no stated basis"
        return STATUSES[1], (
            f"Dimensions rest on {stated} at evidence {model.evidence_level}, not on "
            "primary manufacturer evidence; the installed envelope is a conservative "
            "bound and is labelled as one."
        )
    return STATUSES[0], (
        "Model identity and body dimensions are verified from primary manufacturer "
        "evidence; quantity and installed envelope are both resolved."
    )


#: §14's table, best first.
RELEASES: Final[tuple[str, ...]] = (
    "FACILITY_INPUT_READY",
    "CONCEPTUAL_ONLY",
    "BLOCKED",
)

#: The Choice §14 calls "selected/leading". §13 ranks Choice 1 highest, and a
#: requirement that released only one candidate states that one -- so wherever a
#: row exists at all, the leading row is Choice 1.
_LEADING: Final = 1


@cache
def _at(column: str) -> int:
    """The index of one §15 column.

    `OPTION_COLUMNS` is imported inside the function, not at module scope, and
    that is load-bearing: `options.py` imports :func:`status_of` from here, so a
    module-level import back into `options` is a cycle Python refuses. The
    constant is a plain tuple with no initialisation of its own, so reading it
    on first use is safe; `lru_cache` means each column name pays the lookup
    once for the life of the process rather than once per row.
    """
    from pharma_layout.vendor.options import OPTION_COLUMNS  # noqa: PLC0415

    return OPTION_COLUMNS.index(column)


def _configuration(row: Sequence[object]) -> tuple[str, str, str]:
    """§18's join key minus the Choice -- the configuration §14 releases."""
    return (
        str(row[_at("Equipment Requirement ID")]),
        str(row[_at("Option")]),
        str(row[_at("Configuration Variant")]),
    )


def release_of(
    rows: Sequence[Sequence[object]],
) -> dict[tuple[str, str, str], tuple[str, str]]:
    """§14's release status per requirement configuration, and why.

    Reads **only the leading row**. §14's EFFICIENCY RULE is explicit that the
    gate "is based on equipment that may actually be selected", and its opening
    forbids the alternative directly: the gate "must not be replaced by a simple
    average of row statuses". A NOT_READY Choice 2 is a rejected alternate, not
    a finding about the plant.

    A configuration with no leading row is **absent from the result** rather
    than BLOCKED: no equipment was selected, so §14 has nothing to judge, and
    inventing a status would hide the gap that §16's A12 exists to report.
    """
    leading = {
        _configuration(row): row
        for row in rows
        if str(row[_at("Choice")]).strip() == str(_LEADING)
    }
    found: dict[tuple[str, str, str], tuple[str, str]] = {}
    for key, row in leading.items():
        fit = str(row[_at("Technical Fit Score")])
        status = str(row[_at("Facility Use Status")])
        if not fit.isdigit():
            # §14: CONCEPTUAL_ONLY requires "No selected row may have an
            # unresolved hard GMP gate", and §9 forbids ranking one at all --
            # so a leading row without a score has not passed the gates.
            found[key] = (RELEASES[2], f"Leading row has an unresolved hard GMP gate ({fit}).")
        elif status == STATUSES[2]:
            found[key] = (
                RELEASES[2],
                "Leading row is NOT_READY_FOR_LAYOUT and cannot be safely bounded.",
            )
        elif status == STATUSES[1]:
            found[key] = (
                RELEASES[1],
                "Leading row is a labelled conservative bound; vendor confirmation is "
                "required before final room freeze or procurement.",
            )
        else:
            found[key] = (RELEASES[0], "Leading row is verified for layout.")
    return found
