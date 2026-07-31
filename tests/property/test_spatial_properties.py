"""The spatial index against the brute-force scan it claims to be tested by.

`layout/spatial.py` says of itself:

    The brute-force pairwise scan is kept as the oracle the index is tested
    against rather than as the thing that ships -- an index and a reference
    implementation that agree on a thousand random rectangle sets is a
    stronger claim than either alone.

No such oracle existed. That sentence described a practice rather than a test,
which is the exact shape of claim the ledger elsewhere refuses. This is the
oracle, and the comparison it describes.

The index matters because it decides the zero-overlap gate. A false negative
there is two rooms occupying the same paper and every check passing.
"""

from __future__ import annotations

from decimal import Decimal
from itertools import combinations

from hypothesis import given, settings
from hypothesis import strategies as st

from pharma_layout.layout.spatial import RectIndex, overlapping
from pharma_layout.model.entities import Placement
from pharma_layout.model.geometry import Point, Polyline, Rect
from pharma_layout.model.units import Units

coord = st.integers(min_value=0, max_value=4_000).map(lambda n: Units(Decimal(n)))
side = st.integers(min_value=1, max_value=600).map(lambda n: Units(Decimal(n)))


@st.composite
def rects(draw: st.DrawFn) -> Rect:
    return Rect(draw(coord), draw(coord), draw(side), draw(side))


def placements(boxes: list[Rect]) -> tuple[Placement, ...]:
    return tuple(
        Placement(room_id=f"R-{i:03d}", rect=box, row=1, col=i + 1, door=None)
        for i, box in enumerate(boxes)
    )


def brute_force(boxes: list[Rect]) -> set[tuple[str, str]]:
    """Every overlapping pair, compared exhaustively. The reference answer."""
    names = [f"R-{i:03d}" for i in range(len(boxes))]
    found = set()
    for (i, a), (j, b) in combinations(list(enumerate(boxes)), 2):
        if a.overlaps(b):
            found.add(tuple(sorted((names[i], names[j]))))
    return found


class TestIndexAgreesWithBruteForce:
    @settings(max_examples=400, deadline=None)
    @given(boxes=st.lists(rects(), min_size=0, max_size=40))
    def test_the_index_finds_exactly_what_the_scan_finds(self, boxes: list[Rect]) -> None:
        """Neither a missed collision nor an invented one, on any arrangement."""
        scan = overlapping(placements(boxes))
        assert {tuple(sorted(pair)) for pair in scan.pairs} == brute_force(boxes)

    @settings(max_examples=120, deadline=None)
    @given(boxes=st.lists(rects(), min_size=2, max_size=30))
    def test_clean_means_no_pair_overlaps(self, boxes: list[Rect]) -> None:
        scan = overlapping(placements(boxes))
        assert scan.clean == (not brute_force(boxes))

    @settings(max_examples=120, deadline=None)
    @given(boxes=st.lists(rects(), min_size=1, max_size=25))
    def test_a_grid_with_gaps_is_always_clean(self, boxes: list[Rect]) -> None:
        """The packing rule's own guarantee: side by side with a gap cannot
        collide, whatever the sizes."""
        laid: list[Rect] = []
        x = Units(Decimal(0))
        for box in boxes:
            laid.append(Rect(x, Units(Decimal(0)), box.width, box.height))
            x = x + box.width + Units(Decimal(1))
        assert overlapping(placements(laid)).clean

    @settings(max_examples=100, deadline=None)
    @given(boxes=st.lists(rects(), min_size=2, max_size=20))
    def test_duplicated_rectangles_always_collide(self, boxes: list[Rect]) -> None:
        doubled = [*boxes, boxes[0]]
        assert not overlapping(placements(doubled)).clean


class TestRectIndexCrossing:
    @settings(max_examples=200, deadline=None)
    @given(boxes=st.lists(rects(), min_size=1, max_size=20), a=coord, b=coord)
    def test_crossed_by_agrees_with_an_exhaustive_check(
        self, boxes: list[Rect], a: Units, b: Units
    ) -> None:
        """`crossed_by` gates the flow overlay: a leg it wrongly clears is a
        line drawn across a card."""
        line = Polyline((Point(a, b), Point(b, a)))
        index = RectIndex.of(tuple(boxes))
        exhaustive = line.enters_any(tuple(boxes))
        assert index.crossed_by(line) == exhaustive
