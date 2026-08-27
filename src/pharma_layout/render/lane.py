"""§16e's annotation lane: where a room's label goes when it cannot stay home.

    Where a band at its minimum size would cover any part of a true-scale
    equipment footprint, its pictogram, its identifier or its dimension
    annotation, the band content is relocated to a leader callout in the
    annotation lane rather than the band being allowed to overlay it, and rather
    than the equipment being moved or resized.                          -- §16e

Both escape routes are closed by name. The band may not overlay the machine, and
the machine may not be moved or resized to make space. §16a closes the third --
a band "does not reduce the drawing area available to equipment" -- so the band
cannot simply be given room the equipment would otherwise have had.

**Two attempts that measurement disproved, recorded because the numbers are the
argument.** Moving the card's text from a centred block into header and footer
bands took occlusion *up*, 290 to 482: equipment packs from the room's top-left
and a header band lands on the first shelf. Insetting the packing so the bands
had clear edges took it up again, 502 to 712, because an inset small enough to
cost no room its fit is far shallower than a band, and one deep enough to clear
a band costs about a fifth of the rooms their equipment. There is no arrangement
of type inside a full room that avoids this, which is presumably why §16e does
not offer one.

**A lane is a presentation object.** §16a lists "annotation bands, annotation
lanes and leader callouts" among the objects laid out in device space, carrying
zero physical area, "explicitly excluded from every engineering area,
dimensional-ratio and plot-derivation calculation". It may never be read as
building area, so it sits outside the building envelope and is drawn in a
register that cannot be mistaken for a wall.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.metrics import FontMetrics
from pharma_layout.model.geometry import Point, Rect
from pharma_layout.model.units import Units
from pharma_layout.render.canvas import Canvas

__all__ = ["AnnotationLane", "Callout", "LaneStyle"]

#: Clear space between the building and the lane, and inside the lane's own rule.
_GAP: Final = Decimal(56)
_PAD: Final = Decimal(10)
#: One entry's leading, and the space between entries.
_LEADING: Final = Decimal(11)
_ENTRY_GAP: Final = Decimal(7)
#: The leader is drawn thin and dashed. It crosses the drawing to reach its room
#: and must not be mistaken for a route, a flow or a wall on the way.
_LEADER_DASH: Final = "2 3"


@dataclass(frozen=True, slots=True)
class Callout:
    """One room's relocated annotation, and the point it points back to."""

    room_id: str
    #: Each line with the role the card would have drawn it under, not a role of
    #: the lane's own. §16e relocates the band *content*, so the dimension is
    #: still the dimension and `G17_DIMENSION_CONSISTENCY` still finds it -- a
    #: callout that renamed what it carried would leave every gate that looks
    #: for a field reporting it missing, which is the drawing losing content
    #: rather than moving it.
    lines: tuple[tuple[str, str], ...]
    anchor: Point


@dataclass(frozen=True, slots=True)
class LaneStyle:
    ink: str
    ink_soft: str
    ink_muted: str
    rule: str
    sans: str


@dataclass(frozen=True, slots=True)
class AnnotationLane:
    """The lane, its entries and the leaders that tie them to their rooms."""

    metrics: FontMetrics
    size: Decimal

    def width(self, callouts: Sequence[Callout]) -> Units:
        """What the lane needs, measured from its own content.

        Zero when nothing was relocated, so a drawing with no congestion carries
        no empty column -- the lane is a remedy rather than a fixture, and §16b's
        three structural records deliberately do not include it.
        """
        if not callouts:
            return Units(Decimal(0))
        widest = max(
            self.metrics.advance(text, self.size, bold=index == 0)
            for callout in callouts
            for index, (_, text) in enumerate(callout.lines)
        )
        return Units(widest + _PAD * Decimal(2))

    def depth(self, callouts: Sequence[Callout]) -> Units:
        rows = sum(len(c.lines) for c in callouts)
        return Units(
            Decimal(rows) * _LEADING + Decimal(max(0, len(callouts) - 1)) * _ENTRY_GAP + _PAD * 2
        )

    def box(self, building: Rect, callouts: Sequence[Callout]) -> Rect:
        """Where the lane sits: beside the building, never inside it."""
        return Rect(
            building.right + Units(_GAP),
            building.y,
            self.width(callouts),
            self.depth(callouts),
        )

    def paint(
        self,
        canvas: Canvas,
        building: Rect,
        callouts: Sequence[Callout],
        shift: Units,
        *,
        style: LaneStyle,
    ) -> None:
        if not callouts:
            return
        box = self.box(building, callouts)
        box = Rect(box.x, box.y + shift, box.width, box.height)
        canvas.rect(
            "ANNOTATION_LANE",
            box,
            layer="LABEL",
            fill="none",
            stroke=style.rule,
            stroke_width=Decimal("0.7"),
            dash=_LEADER_DASH,
            radius=Decimal(3),
        )
        cursor = box.y + Units(_PAD)
        for callout in callouts:
            self._entry(canvas, callout, box, cursor, shift, style=style)
            cursor = cursor + Units(Decimal(len(callout.lines)) * _LEADING + _ENTRY_GAP)

    def _entry(
        self,
        canvas: Canvas,
        callout: Callout,
        box: Rect,
        top: Units,
        shift: Units,
        *,
        style: LaneStyle,
    ) -> None:
        for index, (role, text) in enumerate(callout.lines):
            baseline = top + Units(_LEADING * Decimal(index + 1))
            canvas.text(
                role,
                Point(box.x + Units(_PAD), baseline),
                text,
                layer="LABEL",
                size=self.size,
                fill=style.ink if index == 0 else style.ink_soft,
                family=style.sans,
                weight="bold" if index == 0 else "normal",
                advance=self.metrics.advance(text, self.size, bold=index == 0),
                owner_id=callout.room_id,
                verbatim=True,
            )
        anchor = Point(callout.anchor.x, callout.anchor.y + shift)
        mid = top + Units(_LEADING / Decimal(2))
        canvas.path(
            "CALLOUT_LEADER",
            f"M{box.x.value},{mid.value} L{anchor.x.value},{anchor.y.value}",
            Rect(
                Units(min(anchor.x.value, box.x.value)),
                Units(min(anchor.y.value, mid.value)),
                Units(abs(box.x.value - anchor.x.value)),
                Units(abs(mid.value - anchor.y.value)),
            ),
            layer="LABEL",
            stroke=style.ink_muted,
            stroke_width=Decimal("0.6"),
            dash=_LEADER_DASH,
            fill="none",
            owner_id=callout.room_id,
        )
