"""Equipment drawn as bodies at true scale, from the one global transform.

§16a, on what an equipment body may never be:

    an equipment body is drawn by transforming its own approved plan
    coordinates and is never drawn relative to its room's rectangle, never
    sized to a fraction of a card, never packed into an equal-size icon grid
    and never fitted to a reserved inner area

The watermark this replaces was three of those four at once: a pictogram whose
extent is ``box.width * card.watermark.footprint_ratio``, laid out in a grid,
inside a reserved inner area of the card. It was never wrong about *what* was in
a room; it could not be right about how much of the room that thing took, which
is the question a floor plan exists to answer.

Every body here is ``dims x scale`` at ``room.origin + offset x scale``, from
`derive/placement.py`'s coordinates. The room rectangle is already that same
transform applied to the room's own dimensions, so a body inside it is one
transform and not two -- which is the whole of §16a and the reason this module
takes the room's drawn rect rather than computing its own.

**What is deliberately not drawn.** §16e also asks for the installed and service
envelope and each functional zone that binds the room's size -- operator working
zone, maintenance pull space, door-swing keep-clear. Every one of those needs
side-specific clearances, and `Equipment` carries a footprint and no clearance
data at all. Drawing an envelope at a guessed offset would be an invented
element under §1d, which is blocking; drawing none states what the input
supports. The bodies come first because they are what the input does support.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.metrics import FontMetrics, metrics_for
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.entities import Equipment, EquipmentPlacement
from pharma_layout.model.geometry import Point, Rect
from pharma_layout.model.units import Scale, Units
from pharma_layout.render.canvas import Canvas

__all__ = ["EquipmentPainter", "EquipmentStyle"]

#: Type sizes inside a body. Small: a body is a shape a reader measures, and the
#: identifier is what they check once they have found the one they want.
_ID_SIZE: Final = Decimal("6.2")
_DIM_SIZE: Final = Decimal("5.6")
#: Clear space inside the body's outline before its own type starts.
_PAD: Final = Decimal(3)
#: A body narrower or shallower than this carries no type at all. Not a
#: judgement about importance -- §16e permits relocating a *label* to a callout
#: and never permits shrinking the body it belongs to, so an unlabelled body is
#: the correct rendering of a small machine and a shrunken one is not.
_MIN_FOR_ID: Final = Decimal(26)
_MIN_FOR_DIM: Final = Decimal(20)


@dataclass(frozen=True, slots=True)
class EquipmentStyle:
    """Colours a body is drawn in. §18: neutral tone, solid outline, full stroke."""

    fill: str
    stroke: str
    ink: str
    ink_soft: str
    sans: str


@dataclass(frozen=True, slots=True)
class EquipmentPainter:
    """Draws every physical unit of one room inside that room's drawn rectangle."""

    scale: Scale
    metrics: FontMetrics
    formatter: DimFormatter

    @classmethod
    def from_config(
        cls, config: ResolvedConfig, scale: Scale, metrics: FontMetrics | None = None
    ) -> EquipmentPainter:
        return cls(
            scale=scale,
            metrics=metrics or metrics_for(config),
            formatter=DimFormatter.from_config(config),
        )

    @staticmethod
    def by_room(
        placements: Sequence[EquipmentPlacement],
    ) -> Mapping[str, tuple[EquipmentPlacement, ...]]:
        """The units of each room, grouped once for a whole sheet."""
        out: dict[str, list[EquipmentPlacement]] = {}
        for placement in placements:
            out.setdefault(placement.room_id, []).append(placement)
        return {room_id: tuple(units) for room_id, units in out.items()}

    def body_rect(self, room: Rect, placement: EquipmentPlacement, item: Equipment) -> Rect:
        """One body's drawn rectangle: the single transform, and nothing else.

        The room's own rectangle supplies the origin and is itself
        ``dims x scale``, so the offset added here is the second half of one
        transform rather than a second transform. §16a's ninety-degree case
        exchanges the equipment axes and leaves the room's alone, which is what
        ``rotated`` means and all it means.
        """
        along, across = item.dims.length, item.dims.width
        if placement.rotated:
            along, across = across, along
        return Rect(
            room.x + placement.origin_length.to_units(self.scale),
            room.y + placement.origin_width.to_units(self.scale),
            along.to_units(self.scale),
            across.to_units(self.scale),
        )

    def paint(
        self,
        canvas: Canvas,
        room: Rect,
        placements: Sequence[EquipmentPlacement],
        catalogue: Mapping[str, Equipment],
        *,
        style: EquipmentStyle,
    ) -> None:
        for placement in placements:
            item = catalogue.get(placement.sid)
            if item is None:
                continue
            self._body(canvas, self.body_rect(room, placement, item), placement, item, style=style)

    def _body(
        self,
        canvas: Canvas,
        rect: Rect,
        placement: EquipmentPlacement,
        item: Equipment,
        *,
        style: EquipmentStyle,
    ) -> None:
        owner = f"{placement.sid}#{placement.ordinal}"
        canvas.rect(
            "EQUIPMENT_BODY",
            rect,
            layer="EQUIPMENT",
            fill=style.fill,
            stroke=style.stroke,
            stroke_width=Decimal("1.1"),
            owner_id=owner,
        )
        if rect.width.value < _MIN_FOR_ID or rect.height.value < _MIN_FOR_ID:
            return
        baseline = rect.y + Units(_PAD + _ID_SIZE)
        canvas.text(
            "EQUIPMENT_BODY_ID",
            Point(rect.x + Units(_PAD), baseline),
            placement.sid,
            layer="EQUIPMENT_LABEL",
            size=_ID_SIZE,
            fill=style.ink,
            family=style.sans,
            advance=self.metrics.advance(placement.sid, _ID_SIZE, bold=True),
            weight="bold",
            owner_id=owner,
            verbatim=True,
        )
        text = (
            f"{self.formatter.number(item.dims.length)} x "
            f"{self.formatter.number(item.dims.width)} m"
        )
        advance = self.metrics.advance(text, _DIM_SIZE)
        room_left = rect.width.value - _PAD * 2
        if advance > room_left or rect.height.value < _MIN_FOR_ID + _MIN_FOR_DIM:
            return
        canvas.text(
            "EQUIPMENT_BODY_DIM",
            Point(rect.x + Units(_PAD), baseline + Units(_DIM_SIZE + Decimal(2))),
            text,
            layer="EQUIPMENT_LABEL",
            size=_DIM_SIZE,
            fill=style.ink_soft,
            family=style.sans,
            advance=advance,
            owner_id=owner,
            verbatim=True,
        )
