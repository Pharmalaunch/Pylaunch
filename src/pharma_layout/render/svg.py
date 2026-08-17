"""A minimal SVG writer for the planning drawings.

Not :class:`~pharma_layout.render.canvas.Canvas`: that one keeps the geometry
ledger the placement gates read, and these drawings have no placements to gate.
What is shared is the one thing that matters -- ``fmt``, the single
number-to-string path that makes the bytes exact and platform-independent.

**No transforms, no groups.** The rasteriser that produces the PNG fallback walks
the element tree flat and ignores ``<g transform>``, so a drawing that leaned on
one would be correct as vector and wrong as raster -- and most readers see the
raster. Every shape carries absolute coordinates.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.model.geometry import Point, Rect
from pharma_layout.render.canvas import escape, fmt

__all__ = ["INK", "PAPER", "SOFT", "Box", "Projection", "Svg"]

INK: Final = "#22262B"
SOFT: Final = "#8A8F96"
PAPER: Final = "#FFFFFF"
CORRIDOR: Final = "#F1EFEA"
SITE: Final = "#E8EDF0"

_ARROW: Final = Decimal(7)
#: How wide a plan-skeleton drawing is before it is scaled to the page. Wide
#: enough that a forty-room plan keeps its room numbers legible in the raster.
PLAN_WIDTH: Final = Decimal(1400)
PLAN_MARGIN: Final = Decimal(40)


@dataclass(frozen=True, slots=True)
class Box:
    """One rectangle of a drawing, in the drawing's own coordinates."""

    x: Decimal
    y: Decimal
    width: Decimal
    height: Decimal

    @property
    def centre_x(self) -> Decimal:
        return self.x + self.width / 2

    @property
    def bottom(self) -> Decimal:
        return self.y + self.height


class Svg:
    """A minimal element list with a fixed serialisation.

    Not :class:`~pharma_layout.render.canvas.Canvas`: that one keeps a geometry
    ledger the placement gates read, and these drawings have no placements to
    gate. What is shared is the one thing that matters -- ``fmt``, the single
    number-to-string path that makes the bytes exact.
    """

    def __init__(self, width: Decimal, height: Decimal) -> None:
        self.width = width
        self.height = height
        self._parts: list[str] = []

    def rect(
        self,
        box: Box,
        *,
        fill: str,
        stroke: str = INK,
        width: Decimal = Decimal("1.2"),
        radius: Decimal = Decimal(0),
        dash: str = "",
    ) -> None:
        extra = f' stroke-dasharray="{dash}"' if dash else ""
        rounded = f' rx="{fmt(radius)}"' if radius else ""
        self._parts.append(
            f'<rect x="{fmt(box.x)}" y="{fmt(box.y)}" width="{fmt(box.width)}" '
            f'height="{fmt(box.height)}"{rounded} fill="{fill}" stroke="{stroke}" '
            f'stroke-width="{fmt(width)}"{extra}/>'
        )

    def text(
        self,
        x: Decimal,
        y: Decimal,
        value: str,
        *,
        size: Decimal,
        anchor: str = "start",
        fill: str = INK,
        bold: bool = False,
    ) -> None:
        if not value.strip():
            return
        weight = ' font-weight="bold"' if bold else ""
        self._parts.append(
            f'<text x="{fmt(x)}" y="{fmt(y)}" font-size="{fmt(size)}" '
            f'text-anchor="{anchor}" fill="{fill}"{weight}>{escape(value)}</text>'
        )

    def path(self, d: str, *, stroke: str, width: Decimal = Decimal("1.6"), dash: str = "") -> None:
        extra = f' stroke-dasharray="{dash}"' if dash else ""
        self._parts.append(
            f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="{fmt(width)}"{extra}/>'
        )

    def arrowhead(self, tip: Point | tuple[Decimal, Decimal], *, colour: str, down: bool) -> None:
        x, y = (tip.x.value, tip.y.value) if isinstance(tip, Point) else tip
        sign = _ARROW if down else -_ARROW
        d = (
            f"M{fmt(x - _ARROW)},{fmt(y - sign)} L{fmt(x)},{fmt(y)} "
            f"L{fmt(x + _ARROW)},{fmt(y - sign)} Z"
        )
        self._parts.append(f'<path d="{d}" fill="{colour}" stroke="none"/>')

    def bytes(self) -> bytes:
        body = "".join(self._parts)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{fmt(self.width)}" '
            f'height="{fmt(self.height)}" viewBox="0 0 {fmt(self.width)} {fmt(self.height)}">'
            f'<rect x="0" y="0" width="{fmt(self.width)}" height="{fmt(self.height)}" '
            f'fill="{PAPER}" stroke="none"/>{body}</svg>'
        ).encode()


@dataclass(frozen=True, slots=True)
class Projection:
    """Sheet coordinates onto the drawing, by one translation and one scale."""

    origin: Rect
    factor: Decimal

    def box(self, rect: Rect) -> Box:
        x, y = self.point(rect.x.value, rect.y.value)
        return Box(x, y, rect.width.value * self.factor, rect.height.value * self.factor)

    def point(self, x: Decimal, y: Decimal) -> tuple[Decimal, Decimal]:
        return (
            (x - self.origin.x.value) * self.factor + PLAN_MARGIN,
            (y - self.origin.y.value) * self.factor + PLAN_MARGIN,
        )

    def at(self, point: Point) -> tuple[Decimal, Decimal]:
        return self.point(point.x.value, point.y.value)
