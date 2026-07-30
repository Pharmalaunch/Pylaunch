"""Finding overlapping cards without comparing every pair to every other.

A brute-force scan is 8 million comparisons at 4,000 rooms and 16 billion at the
declared ceiling. A spatial index makes it proportional to the number of cards
that are actually near each other.

**Two phases, and the split is the point.** The broad phase runs on a
``scipy.spatial.cKDTree`` over card centres in floating point, which is fine
because its only job is to *exclude* pairs that cannot possibly touch -- it is
queried with a radius no smaller than the true one, so a false positive costs an
extra exact test and a false negative is impossible. The narrow phase then
decides in ``Decimal`` using the same :meth:`Rect.overlaps` the model uses
everywhere else. No float ever reaches a verdict.

The comparison count comes back with the result so the complexity claim is an
assertion in the test suite rather than a paragraph in a document.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

import numpy as np
from scipy.spatial import cKDTree

from pharma_layout.model.entities import Placement

__all__ = ["OverlapScan", "overlapping"]

#: Below two cards there is no pair to test.
_MIN_PAIR = 2


@dataclass(frozen=True, slots=True)
class OverlapScan:
    """Overlapping card pairs, and what it cost to find them."""

    pairs: tuple[tuple[str, str], ...]
    comparisons: int
    cards: int

    @property
    def clean(self) -> bool:
        return not self.pairs


def overlapping(placements: tuple[Placement, ...]) -> OverlapScan:
    """Every pair of placements sharing interior area, in a stable order."""
    if len(placements) < _MIN_PAIR:
        return OverlapScan(pairs=(), comparisons=0, cards=len(placements))

    centres = np.array(
        [[float(p.rect.centre.x.value), float(p.rect.centre.y.value)] for p in placements],
        dtype=float,
    )
    # The largest distance between two centres that can still overlap is the sum
    # of their half-diagonals; using twice the maximum bounds every pair without
    # needing a per-pair radius.
    reach = 2.0 * max(
        float((p.rect.width.value + p.rect.height.value) / Decimal(2)) for p in placements
    )

    tree = cKDTree(centres)
    candidates = tree.query_pairs(r=reach, output_type="ndarray")

    hits: list[tuple[str, str]] = []
    for i, j in candidates:
        left, right = placements[int(i)], placements[int(j)]
        if left.rect.overlaps(right.rect):
            hits.append(tuple(sorted((left.room_id, right.room_id))))  # type: ignore[arg-type]

    return OverlapScan(
        pairs=tuple(sorted(set(hits))),
        comparisons=len(candidates),
        cards=len(placements),
    )
