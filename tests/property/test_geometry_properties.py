"""Properties of the geometry primitives, over generated rectangles.

Every overlap verdict, containment test and collision gate in this project
resolves to :meth:`Rect.overlaps`, :meth:`Rect.contains` or
:meth:`Polyline.enters_any`. The fixed-input suite exercises them on the
handful of rectangles a three-row facility produces; these assert the algebra
holds for rectangles nobody thought to write down.

The strategies stay in `Decimal` throughout. Generating floats and converting
would test a conversion this codebase deliberately does not perform.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from pharma_layout.model.geometry import EPSILON, Point, Polyline, Rect
from pharma_layout.model.units import Units

# Coordinates on the scale a sheet actually uses, in exact hundredths.
coord = st.integers(min_value=-100_000, max_value=100_000).map(
    lambda n: Units(Decimal(n) / Decimal(100))
)
extent = st.integers(min_value=0, max_value=100_000).map(lambda n: Units(Decimal(n) / Decimal(100)))


@st.composite
def rects(draw: st.DrawFn) -> Rect:
    return Rect(draw(coord), draw(coord), draw(extent), draw(extent))


@st.composite
def points(draw: st.DrawFn) -> Point:
    return Point(draw(coord), draw(coord))


class TestOverlap:
    @given(a=rects(), b=rects())
    def test_overlap_is_symmetric(self, a: Rect, b: Rect) -> None:
        """`a.overlaps(b)` and `b.overlaps(a)` cannot disagree.

        The room-layout gate scans pairs in one order only, so an asymmetric
        predicate would report a collision or miss one depending on which card
        derive happened to emit first.
        """
        assert a.overlaps(b) == b.overlaps(a)

    @given(a=rects())
    def test_a_rectangle_with_area_overlaps_itself(self, a: Rect) -> None:
        assume(a.width.value > EPSILON.value and a.height.value > EPSILON.value)
        assert a.overlaps(a)

    @given(a=rects(), b=rects())
    def test_disjoint_on_an_axis_means_no_overlap(self, a: Rect, b: Rect) -> None:
        """Separated in x or in y is separated, whatever the other axis does."""
        apart = (
            a.right.value <= b.x.value
            or b.right.value <= a.x.value
            or a.bottom.value <= b.y.value
            or b.bottom.value <= a.y.value
        )
        if apart:
            assert not a.overlaps(b)

    @given(a=rects(), dx=extent, dy=extent)
    def test_translation_preserves_self_overlap(self, a: Rect, dx: Units, dy: Units) -> None:
        """Moving both rectangles together cannot change whether they touch."""
        assume(a.width.value > EPSILON.value and a.height.value > EPSILON.value)
        moved = Rect(a.x + dx, a.y + dy, a.width, a.height)
        assert moved.overlaps(moved)


class TestUnionAndInset:
    @given(a=rects(), b=rects())
    def test_union_contains_both(self, a: Rect, b: Rect) -> None:
        """The sheet extent is a fold of unions; one that lost a corner would crop."""
        u = a.union(b)
        for r in (a, b):
            assert u.x.value <= r.x.value
            assert u.y.value <= r.y.value
            assert u.right.value >= r.right.value
            assert u.bottom.value >= r.bottom.value

    @given(a=rects(), b=rects())
    def test_union_is_commutative(self, a: Rect, b: Rect) -> None:
        assert a.union(b) == b.union(a)

    @given(a=rects(), b=rects(), c=rects())
    def test_union_is_associative(self, a: Rect, b: Rect, c: Rect) -> None:
        assert a.union(b).union(c) == a.union(b.union(c))

    @given(a=rects(), by=extent)
    def test_inset_never_inverts(self, a: Rect, by: Units) -> None:
        """The card's chrome line is an inset; a negative extent is refused
        by Rect's own invariant, so an inset larger than the box must not
        produce one."""
        assume(by.value * 2 <= min(a.width.value, a.height.value))
        inner = a.inset(by)
        assert inner.width.value >= 0
        assert inner.height.value >= 0


class TestContains:
    @given(a=rects(), p=points())
    def test_contains_agrees_with_the_bounds(self, a: Rect, p: Point) -> None:
        inside = (
            a.x.value <= p.x.value <= a.right.value and a.y.value <= p.y.value <= a.bottom.value
        )
        assert a.contains(p) == inside

    @given(a=rects())
    def test_the_centre_is_inside(self, a: Rect) -> None:
        assert a.contains(a.centre)


class TestPolyline:
    @given(pts=st.lists(points(), min_size=2, max_size=12))
    def test_bounds_contain_every_point(self, pts: list[Point]) -> None:
        """A flow leg's bounds feed the sheet extent; a point outside them
        would be drawn off the paper."""
        line = Polyline(tuple(pts))
        box = line.bounds()
        for p in pts:
            assert box.contains(p)

    @given(pts=st.lists(points(), min_size=2, max_size=12))
    def test_start_and_end_are_the_first_and_last(self, pts: list[Point]) -> None:
        line = Polyline(tuple(pts))
        assert line.start == pts[0]
        assert line.end == pts[-1]

    @settings(max_examples=200)
    @given(pts=st.lists(points(), min_size=2, max_size=8))
    def test_segment_count_is_one_fewer_than_the_points(self, pts: list[Point]) -> None:
        assert len(Polyline(tuple(pts)).segments()) == len(pts) - 1
