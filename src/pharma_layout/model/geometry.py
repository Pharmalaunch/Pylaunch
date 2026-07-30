"""Sheet-space geometry: points, rectangles, segments, polylines.

Everything here is in :class:`~pharma_layout.model.units.Units` and backed by
``Decimal``.  Two consequences worth stating.

**Emitted coordinates never touch a float.**  Byte-identical output then falls
out for free: ``Decimal`` formatting is exact and platform-independent, whereas
``repr`` of a float can differ in the last place between builds.  numpy is used
inside gate *predicates*, where a 1e-16 difference cannot change a boolean, and
its results never come back into a coordinate.

**Overlap means shared interior, not shared boundary.**  Cards abut corridor
bands by design -- the gap between a row and its corridor is zero in some skins
-- so a test that counted touching edges as overlapping would report a defect on
every correctly-drawn sheet.  :meth:`Rect.overlaps` uses strict inequality, with
an epsilon so a rounding artefact of a fraction of a unit does not register
either.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.errors import InvariantError
from pharma_layout.model.units import CONTEXT, Units, dec

__all__ = ["EPSILON", "Point", "Polyline", "Rect", "Segment"]

# Half a tenth of a unit: below the precision at which coordinates are emitted,
# so it can absorb rounding without hiding a real intersection.
EPSILON: Final = Units(Decimal("0.05"))

# An inset shrinks both opposite sides, so the total reduction is twice the amount.
_BOTH_SIDES: Final = 2


@dataclass(frozen=True, slots=True, order=True)
class Point:
    x: Units
    y: Units

    def moved(self, dx: Units | None = None, dy: Units | None = None) -> Point:
        return Point(self.x + dx if dx else self.x, self.y + dy if dy else self.y)

    def __str__(self) -> str:
        return f"({self.x},{self.y})"


@dataclass(frozen=True, slots=True)
class Rect:
    """An axis-aligned rectangle, stored by origin and extent.

    Origin-plus-size rather than two corners because every producer -- a packed
    card, a corridor band, a site box -- knows where it starts and how big it
    is, and deriving the far corner once here avoids each of them getting the
    arithmetic subtly different.
    """

    x: Units
    y: Units
    width: Units
    height: Units

    def __post_init__(self) -> None:
        if self.width.value < 0 or self.height.value < 0:
            raise InvariantError(
                "E-INV-020",
                f"Rectangle has negative extent: {self.width} x {self.height}.",
                context={"x": str(self.x), "y": str(self.y)},
            )

    @property
    def right(self) -> Units:
        return self.x + self.width

    @property
    def bottom(self) -> Units:
        return self.y + self.height

    @property
    def centre(self) -> Point:
        return Point(self.x + self.width / 2, self.y + self.height / 2)

    def edge_midpoint(self, edge: str) -> Point:
        """Midpoint of one side, where a door or shutter attaches."""
        match edge:
            case "TOP":
                return Point(self.x + self.width / 2, self.y)
            case "BOTTOM":
                return Point(self.x + self.width / 2, self.bottom)
            case "LEFT":
                return Point(self.x, self.y + self.height / 2)
            case "RIGHT":
                return Point(self.right, self.y + self.height / 2)
        raise InvariantError("E-INV-021", f"Unknown edge {edge!r}.", context={"edge": edge})

    def overlaps(self, other: Rect, *, eps: Units = EPSILON) -> bool:
        """True when the two share interior area.

        Touching edges do not count -- see the module docstring.
        """
        return (
            self.x.value < other.right.value - eps.value
            and other.x.value < self.right.value - eps.value
            and self.y.value < other.bottom.value - eps.value
            and other.y.value < self.bottom.value - eps.value
        )

    def contains(self, p: Point) -> bool:
        return (
            self.x.value <= p.x.value <= self.right.value
            and self.y.value <= p.y.value <= self.bottom.value
        )

    def inset(self, by: Units) -> Rect:
        """Shrink on all sides, clamped so the result is never inverted."""
        w = max(Decimal(0), CONTEXT.subtract(self.width.value, by.value * _BOTH_SIDES))
        h = max(Decimal(0), CONTEXT.subtract(self.height.value, by.value * _BOTH_SIDES))
        return Rect(self.x + by, self.y + by, Units(w), Units(h))

    def union(self, other: Rect) -> Rect:
        x = Units(min(self.x.value, other.x.value))
        y = Units(min(self.y.value, other.y.value))
        r = Units(max(self.right.value, other.right.value))
        b = Units(max(self.bottom.value, other.bottom.value))
        return Rect(x, y, r - x, b - y)

    def __str__(self) -> str:
        return f"[{self.x},{self.y} {self.width}x{self.height}]"


@dataclass(frozen=True, slots=True)
class Segment:
    a: Point
    b: Point

    @property
    def is_degenerate(self) -> bool:
        return self.a == self.b

    def enters(self, rect: Rect, *, eps: Units = EPSILON) -> bool:
        """True when the segment passes through a rectangle's interior.

        Liang-Barsky parametric clipping, kept exact in ``Decimal``.  This is
        the kernel behind two gates -- vehicle routes and the site boundary must
        never cross a card, and neither must a flow trace -- and both use it
        unchanged, which is what the spec means by an identical geometric test.

        The rectangle is inset by ``eps`` first, so a line drawn deliberately
        along a card's edge is not reported as passing through it.
        """
        if self.is_degenerate:
            return rect.inset(eps).contains(self.a)

        box = rect.inset(eps)
        if box.width.value <= 0 or box.height.value <= 0:
            return False

        x1, y1 = self.a.x.value, self.a.y.value
        dx = CONTEXT.subtract(self.b.x.value, x1)
        dy = CONTEXT.subtract(self.b.y.value, y1)

        t0, t1 = Decimal(0), Decimal(1)
        for p, q in (
            (-dx, CONTEXT.subtract(x1, box.x.value)),
            (dx, CONTEXT.subtract(box.right.value, x1)),
            (-dy, CONTEXT.subtract(y1, box.y.value)),
            (dy, CONTEXT.subtract(box.bottom.value, y1)),
        ):
            if p == 0:
                # Parallel to this edge pair: outside the slab means no crossing
                # is possible at all.
                if q < 0:
                    return False
                continue
            t = CONTEXT.divide(q, p)
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 >= t1:
                return False
        return t0 < t1

    def __str__(self) -> str:
        return f"{self.a}->{self.b}"


@dataclass(frozen=True, slots=True)
class Polyline:
    """An ordered chain of points.

    Routes and flow legs are polylines rather than free paths because every
    turn in this drawing is orthogonal, and keeping them as vertex lists means
    the intersection gates can test segment by segment without parsing path
    syntax back out of the emitted SVG.
    """

    points: tuple[Point, ...]

    def __post_init__(self) -> None:
        if len(self.points) < _BOTH_SIDES:
            raise InvariantError(
                "E-INV-022",
                f"A polyline needs at least two points, got {len(self.points)}.",
                context={"points": len(self.points)},
            )

    def segments(self) -> tuple[Segment, ...]:
        return tuple(Segment(a, b) for a, b in zip(self.points, self.points[1:], strict=False))

    def enters_any(self, rects: tuple[Rect, ...], *, eps: Units = EPSILON) -> bool:
        return any(s.enters(r, eps=eps) for s in self.segments() for r in rects)

    @property
    def start(self) -> Point:
        return self.points[0]

    @property
    def end(self) -> Point:
        return self.points[-1]

    def bounds(self) -> Rect:
        xs = [p.x.value for p in self.points]
        ys = [p.y.value for p in self.points]
        x, y = Units(min(xs)), Units(min(ys))
        return Rect(x, y, Units(max(xs)) - x, Units(max(ys)) - y)

    def __str__(self) -> str:
        return " ".join(str(p) for p in self.points)


def u(value: Decimal | int | str) -> Units:
    """Shorthand for constructing Units in tests and fixtures."""
    return Units(dec(value))
