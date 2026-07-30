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

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import numpy as np
from scipy.spatial import cKDTree

from pharma_layout.model.entities import Placement
from pharma_layout.model.geometry import EPSILON, Polyline, Rect

__all__ = ["OverlapScan", "RectIndex", "overlapping"]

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


@dataclass(frozen=True, slots=True)
class RectIndex:
    """Obstacles, queryable by a line rather than one at a time.

    Every line this drawing carries -- two truck routes, the site boundary, and
    one flow leg per step of the manufacturing sequence -- has to be tested
    against every room card and shutter. Done directly that is
    ``lines x rects x segments`` exact intersections in ``Decimal``, which at
    four hundred rooms already costs more than the rest of layout put together
    and grows as the square of the facility.

    The broad phase is a vectorised axis-aligned rejection in float, which is
    sound because it only ever *widens*: the query box is padded by the same
    epsilon the exact test insets by, so a rect the exact test would accept can
    never be excluded here. Everything that survives is decided in ``Decimal``
    by the same kernel as before, so the verdict is identical -- only the
    number of times it is computed changes.
    """

    rects: tuple[Rect, ...]
    _x0: Any
    _y0: Any
    _x1: Any
    _y1: Any

    @classmethod
    def of(cls, rects: Sequence[Rect]) -> RectIndex:
        boxes = np.array(
            [
                [
                    float(r.x.value),
                    float(r.y.value),
                    float(r.right.value),
                    float(r.bottom.value),
                ]
                for r in rects
            ],
            dtype=float,
        ).reshape(-1, 4)
        return cls(tuple(rects), boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3])

    def crossed_by(self, line: Polyline) -> bool:
        """Whether any segment passes through the interior of any obstacle."""
        if not self.rects:
            return False
        pad = float(EPSILON.value)
        for segment in line.segments():
            ax, bx = float(segment.a.x.value), float(segment.b.x.value)
            ay, by = float(segment.a.y.value), float(segment.b.y.value)
            lo_x, hi_x = min(ax, bx) - pad, max(ax, bx) + pad
            lo_y, hi_y = min(ay, by) - pad, max(ay, by) + pad
            near = np.nonzero(
                (self._x0 <= hi_x) & (self._x1 >= lo_x) & (self._y0 <= hi_y) & (self._y1 >= lo_y)
            )[0]
            if any(segment.enters(self.rects[int(i)]) for i in near):
                return True
        return False
