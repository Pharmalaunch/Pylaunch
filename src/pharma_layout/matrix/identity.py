"""Plant-level requirement identity for Step 2.

Step 2's output is a plant equipment register, not a drug register. That change
is carried entirely by the three things in this module: a per-row traceability
id, an option-independent requirement family, and a stable identity for that
family that does not move between Option tiers.

**Nothing here reads a column by position.** Every accessor takes the header
index the caller built, because §1 forbids fixed column letters and a matrix
with one extra column inserted would otherwise be silently misread.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

__all__ = ["GMP_FIELDS", "GmpSignature", "gmp_signature", "source_record_ids"]

#: The hard-GMP architecture §3 groups on, restricted to what is tier-invariant.
#:
#: Measured across every drug-operation triple in the tracked portfolio: these
#: ten are identical in all three Options, and `Validation Requirement`,
#: `Automation Level`, `PLC Required` and `SCADA Compatible` are not. The four
#: excluded ones are still carried into Tab 1 as columns -- they describe the
#: configuration, which is what Option means -- but a key containing any of them
#: could not keep ER-0007 stable across Options, which §4 requires.
GMP_FIELDS: Final = (
    "Contact Product? (Yes/No)",
    "Material of Construction",
    "CIP Required",
    "SIP Required",
    "Cleaning Method",
    "Cleanroom Grade",
    "Differential Pressure Requirement",
    "Environmental Monitoring Requirement",
    "Utility Requirements",
    "HVAC Classification",
)


def _fold(value: object) -> str:
    """§1's comparison normalisation: trim, collapse runs, case-fold."""
    return " ".join(str("" if value is None else value).split()).casefold()


def _display(value: object) -> str:
    """Source cell as text, verbatim. Rewriting it for display is Tab 2's
    business, not this module's -- only comparison is normalised here."""
    return "" if value is None else str(value)


@dataclass(frozen=True, slots=True, eq=False)
class GmpSignature:
    """The part of a requirement that decides whether two rows may share a machine.

    Fields hold the source text verbatim -- rewriting it for display is Tab 2's
    business. Equality and hashing instead compare §1's folded normalisation of
    each field, so two rows that differ only by case or a run of spaces are the
    same requirement.
    """

    contact_product: str
    material: str
    cip_required: str
    sip_required: str
    cleaning_method: str
    cleanroom_grade: str
    containment: str
    environmental_monitoring: str
    utilities: str
    hvac: str

    def _folded(self) -> tuple[str, ...]:
        return tuple(
            _fold(value)
            for value in (
                self.contact_product,
                self.material,
                self.cip_required,
                self.sip_required,
                self.cleaning_method,
                self.cleanroom_grade,
                self.containment,
                self.environmental_monitoring,
                self.utilities,
                self.hvac,
            )
        )

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, GmpSignature):
            return NotImplemented
        return self._folded() == other._folded()

    def __hash__(self) -> int:
        return hash(self._folded())


def gmp_signature(
    row: tuple[object, ...],
    index: Mapping[str, int],
    *,
    sip: str | None = None,
) -> GmpSignature:
    """One row's tier-invariant GMP architecture.

    Fields keep the source text verbatim; §1's fold is applied only where
    equality is computed (see :meth:`GmpSignature._folded`), not here.

    ``sip`` overrides the source cell where §6.1's normalisation has decided the
    plant requirement differs from the product-level record. The override is
    stored already folded, because the key must group on the normalised value --
    otherwise an autoclave whose SIP was corrected lands in a different family
    from an identical one that needed no correction.
    """
    read = [_display(row[index[name]]) for name in GMP_FIELDS]
    if sip is not None:
        read[GMP_FIELDS.index("SIP Required")] = _fold(sip)
    return GmpSignature(*read)


def source_record_ids(rows: Sequence[tuple[object, ...]]) -> tuple[str, ...]:
    """§1's `SR-000001…`, one per row, in source order.

    Six digits rather than the minimum: an id that changes width partway down a
    portfolio sorts wrongly as text, and §0 puts the ceiling at 300+ products
    rather than at a number this can be fitted to.

    A counter is right here and wrong as durable identity -- inserting a row
    renumbers every row below it. :mod:`pharma_layout.model.lineid` is what
    survives an edit; this is what cites a position within one workbook.
    """
    return tuple(f"SR-{n:06d}" for n in range(1, len(rows) + 1))
