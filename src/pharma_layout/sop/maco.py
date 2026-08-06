"""Step 4 §0.3 -- worst-case bracketing, and the comparison data behind each pick.

§0.3 makes bracketing the default rather than the fallback, and gives the reason
in arithmetic: a cluster of 40 shared products has 1,560 directed pairs, and no
cleaning-validation programme at that scale is run pairwise. One governing MACO
per cluster, from the worst-case product, applied to every changeover on that
equipment.

**The ladder is the section's, in the section's order.** Lowest PDE first; a
0.001 x MTD surrogate where no PDE exists; difficulty to clean from Engineering
Notes; and last, the smallest recommended batch size, which is the worst
dilution case for whatever runs next.

**Nothing is invented at the top of the ladder.** No input to this pipeline
carries a PDE or an MTD -- not the drugs file, not the matrix, not the Vendor
List -- so on this data the ladder falls through to criteria (c) and (d) every
time, and each cluster says so. A concept package that printed a milligram PDE
would be handing a cleaning limit to somebody entitled to assume it had been
derived from toxicological data.

**Every pick shows its working.** §0.3: *"never present a worst-case pick without
the comparison data behind it"*. So a selection carries the value of every
candidate on the criterion that decided it, and QA can disagree with the
criterion rather than with the conclusion.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.plan.model import parse_quantity
from pharma_layout.sop.sharing import Cluster
from pharma_layout.sop.source import Row, Source

__all__ = ["Candidate", "MacoResult", "Selection", "build_maco"]

#: §0.3's ladder, in its order. The id is what a cluster reports as the criterion
#: that triggered it, so a reader can tell a toxicological selection from a
#: batch-size one at a glance -- they carry very different confidence.
PDE: Final = "PDE / health-based exposure limit"
MTD: Final = "0.001 x MTD surrogate"
DIFFICULTY: Final = "difficulty to clean (Engineering Notes)"
BATCH: Final = "smallest recommended batch size"
NONE_APPLIED: Final = "no criterion could be applied"

#: What Engineering Notes has to say for a product to be read as hard to clean.
#: Keywords rather than a parsed field, because no column states it: §0.3 points
#: at the notes, and this is what pointing at free text amounts to.
_DIFFICULT: Final = (
    "insoluble",
    "poorly soluble",
    "low solubility",
    "difficult to clean",
    "hard to clean",
    "tenacious",
    "adherent",
    "sticky",
    "residue",
)


@dataclass(frozen=True, slots=True)
class Candidate:
    """One product in a cluster, and what is known about cleaning it."""

    drug: str
    section: str
    batch_size: Decimal | None
    daily_dose: Decimal | None
    pde: Decimal | None
    mtd: Decimal | None
    notes: str

    @property
    def is_difficult(self) -> bool:
        lowered = self.notes.casefold()
        return any(word in lowered for word in _DIFFICULT)

    def value_on(self, criterion: str) -> str:
        """What this candidate scored on the criterion that decided the cluster."""
        if criterion == PDE:
            return "not stated" if self.pde is None else str(self.pde)
        if criterion == MTD:
            return "not stated" if self.mtd is None else str(self.mtd)
        if criterion == DIFFICULTY:
            return "difficult to clean" if self.is_difficult else "no difficulty noted"
        if criterion == BATCH:
            return "not stated" if self.batch_size is None else str(self.batch_size)
        return "not assessed"


@dataclass(frozen=True, slots=True)
class Selection:
    """Which product brackets a cluster, and the comparison that chose it."""

    worst_case: Candidate | None
    criterion: str
    candidates: tuple[Candidate, ...]

    @property
    def reasoning(self) -> str:
        if self.worst_case is None:
            return (
                "No criterion in the §0.3 ladder could be applied: the inputs state no "
                "health-based exposure limit, no maximum tolerated dose, no difficulty-to-clean "
                "note and no batch size for any product on this equipment. The worst case must "
                "be selected by the cleaning-validation team from toxicological data."
            )
        return (
            f"{self.worst_case.drug} brackets this cluster on {self.criterion}. "
            f"Every product on the equipment was compared on that criterion; the values are "
            f"shown beside each."
        )


@dataclass(frozen=True, slots=True)
class MacoResult:
    """One cluster's governing acceptance limit, or an honest absence of one."""

    cluster: Cluster
    selection: Selection
    #: The next product the residue is carried into: the smallest batch among
    #: the others, which is the worst dilution case §0.3 names.
    next_product: Candidate | None

    @property
    def is_derivable(self) -> bool:
        """Whether a numeric MACO can be computed at all from what is stated.

        It cannot, on any input this pipeline has: MACO needs a confirmed PDE,
        the next product's batch size and its largest daily dose, and no source
        states a PDE. §21k of the planning package reaches the same conclusion
        and carries the same placeholder.
        """
        return self.selection.worst_case is not None and self.selection.worst_case.pde is not None

    @property
    def governing_limit(self) -> str:
        if self.is_derivable:  # pragma: no cover - unreachable until a PDE is supplied
            worst = self.selection.worst_case
            assert worst is not None and worst.pde is not None
            return f"{worst.pde} (from the confirmed PDE)"
        return "To be confirmed"

    @property
    def basis(self) -> str:
        """The formula the limit will be computed from once the data exists."""
        return (
            "MACO = PDE(worst case) x minimum batch size(next product) / maximum daily "
            "dose(next product). The PDE is not stated by any input to this pipeline, so the "
            "figure is carried as a placeholder per WHO TRS 1010 Annex 3 rather than estimated."
        )


def build_maco(
    source: Source, option: str, clusters: tuple[Cluster, ...]
) -> tuple[MacoResult, ...]:
    """§0.3 -- one governing MACO per shared cluster, with its reasoning."""
    facts = _candidates(source, option)
    return tuple(
        _result(cluster, facts) for cluster in clusters if cluster.is_shared
    )


def _candidates(source: Source, option: str) -> dict[str, Candidate]:
    """What is known about each drug, for the ladder to compare on."""
    by_drug: dict[str, Row] = {}
    notes: dict[str, list[str]] = {}
    for row in source.for_option(option):
        by_drug.setdefault(row.drug, row)
        if row.notes.strip():
            notes.setdefault(row.drug, []).append(row.notes.strip())

    return {
        drug: Candidate(
            drug=drug,
            section="",
            batch_size=parse_quantity(row.batch_size),
            daily_dose=parse_quantity(row.daily),
            # No input to this pipeline states either. Read rather than assumed
            # so that supplying them later changes the answer without changing
            # the code that consumes it.
            pde=None,
            mtd=None,
            notes=" ".join(sorted(set(notes.get(drug, ())))),
        )
        for drug, row in by_drug.items()
    }


def _result(cluster: Cluster, facts: dict[str, Candidate]) -> MacoResult:
    candidates = tuple(
        _with_section(facts[drug], cluster) for drug in cluster.drugs if drug in facts
    )
    selection = _select(candidates)
    return MacoResult(
        cluster=cluster,
        selection=selection,
        next_product=_next_product(candidates, selection.worst_case),
    )


def _with_section(candidate: Candidate, cluster: Cluster) -> Candidate:
    usage = next((u for u in cluster.usages if u.drug == candidate.drug), None)
    return Candidate(
        drug=candidate.drug,
        section=usage.section if usage else "",
        batch_size=candidate.batch_size,
        daily_dose=candidate.daily_dose,
        pde=candidate.pde,
        mtd=candidate.mtd,
        notes=candidate.notes,
    )


def _select(candidates: tuple[Candidate, ...]) -> Selection:
    """Walk §0.3's ladder and stop at the first criterion that discriminates.

    A criterion no candidate answers cannot select, and a criterion every
    candidate answers identically has not discriminated -- both fall through to
    the next rung rather than picking arbitrarily, because an arbitrary pick
    presented as a worst case is worse than an honest absence of one.
    """
    if not candidates:
        return Selection(worst_case=None, criterion=NONE_APPLIED, candidates=())

    for criterion, key in ((PDE, "pde"), (MTD, "mtd")):
        stated = [c for c in candidates if getattr(c, key) is not None]
        if stated:
            worst = min(stated, key=lambda c: (getattr(c, key), c.drug))
            return Selection(worst_case=worst, criterion=criterion, candidates=candidates)

    difficult = [c for c in candidates if c.is_difficult]
    if difficult and len(difficult) < len(candidates):
        return Selection(
            worst_case=min(difficult, key=lambda c: c.drug),
            criterion=DIFFICULTY,
            candidates=candidates,
        )

    sized = [c for c in candidates if c.batch_size is not None]
    if sized:
        worst = min(sized, key=lambda c: (c.batch_size or Decimal(0), c.drug))
        return Selection(worst_case=worst, criterion=BATCH, candidates=candidates)

    return Selection(worst_case=None, criterion=NONE_APPLIED, candidates=candidates)


def _next_product(
    candidates: tuple[Candidate, ...], worst_case: Candidate | None
) -> Candidate | None:
    """The product the residue is carried into: the smallest batch among the rest.

    §0.3 -- "the cluster's smallest-batch/highest-daily-dose next product". The
    worst case is excluded because a product does not contaminate itself; where
    it is the only one with a stated batch size, there is no next product to
    name and the cluster says so.
    """
    others = [
        c for c in candidates if c.batch_size is not None and (
            worst_case is None or c.drug != worst_case.drug
        )
    ]
    if not others:
        return None
    return min(others, key=lambda c: (c.batch_size or Decimal(0), c.drug))
