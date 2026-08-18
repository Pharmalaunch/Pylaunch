"""Step 4 §2.1 -- the plant layout schematic, one per option.

§2.1 asks for a logical plant layout showing the flow of materials and personnel,
with production, storage, quality control, utilities and support organised the
way current practice organises them. §0.10 then says what that drawing must
*not* become as the matrix grows: *"diagrams summarize by zone/equipment
category with total unit counts, never by attempting to enumerate all N drugs on
the diagram itself."*

So the drawing is a zone-block schematic. One block per manufacturing stage, in
process order, carrying the equipment categories in it and how many units of
each. Two hundred drugs produce the same drawing shape as two, because the
blocks are stages and a stage does not multiply with the product count -- only
the unit counts inside it do.

**The stages are the matrix's own.** Not a zone vocabulary resolved from
keywords: the Manufacturing Stage column already names them, and their order is
the lowest process sequence any of their steps carries. A drawing that re-derived
the process order could disagree with the process flow of the document beside it.

**This is not the facility floor plan.** The facility stage draws that, from a placed
layout with real dimensions. This is the block diagram a reader needs to see
which functional areas the option implies and how material and people move
between them, before anyone has decided where a wall goes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise
from typing import Final

from pharma_layout.render.canvas import fmt as _n
from pharma_layout.render.svg import INK, SITE, SOFT, Box, Svg
from pharma_layout.tiers.model import Line, OptionPlan

__all__ = ["Zone", "layout_svg", "zones_of"]

_WIDTH: Final = Decimal(760)
_MARGIN: Final = Decimal(30)
_BLOCK_W: Final = Decimal(420)
_GAP: Final = Decimal(26)
_LINE_H: Final = Decimal(13)
_HEAD_H: Final = Decimal(26)
_PAD: Final = Decimal(10)
_TITLE: Final = Decimal(13)
_SMALL: Final = Decimal("9.5")
_RADIUS: Final = Decimal(5)
#: The corridor the material flow runs down, and the aisle personnel enter by.
_MATERIAL: Final = "#2F5D7C"
_PERSONNEL: Final = "#6FA36B"
_ARROW_GAP: Final = Decimal(9)


@dataclass(frozen=True, slots=True)
class Zone:
    """One manufacturing stage, and the equipment it holds."""

    stage: str
    sequence: int
    #: Category to total unit count, sorted by category so the block is stable.
    equipment: tuple[tuple[str, int], ...]

    @property
    def units(self) -> int:
        return sum(count for _, count in self.equipment)

    @property
    def height(self) -> Decimal:
        return _HEAD_H + _PAD + _LINE_H * Decimal(max(len(self.equipment), 1))


def zones_of(plan: OptionPlan) -> tuple[Zone, ...]:
    """The option's stages in process order, each with its equipment counts."""
    grouped: dict[str, list[Line]] = {}
    order: dict[str, int] = {}
    for line in plan.lines:
        stage = line.rows[0].stage.strip() or "Unassigned"
        grouped.setdefault(stage, []).append(line)
        lowest = min(row.sequence for row in line.rows)
        order[stage] = min(order.get(stage, lowest), lowest)

    zones: list[Zone] = []
    for stage in sorted(grouped, key=lambda name: (order[name], name)):
        counts: dict[str, int] = {}
        for line in grouped[stage]:
            category = line.category.strip() or line.name.strip()
            counts[category] = counts.get(category, 0) + line.qty
        zones.append(
            Zone(
                stage=stage,
                sequence=order[stage],
                equipment=tuple(sorted(counts.items())),
            )
        )
    return tuple(zones)


def layout_svg(plan: OptionPlan) -> bytes:
    """§2.1 -- the option's zone blocks, with the two flows drawn beside them."""
    zones = zones_of(plan)
    height = _MARGIN * 2 + sum(zone.height + _GAP for zone in zones) + Decimal(40)
    svg = Svg(_WIDTH, height)

    left = _MARGIN + Decimal(60)
    y = _MARGIN + Decimal(30)
    svg.text(_MARGIN, _MARGIN + _TITLE, f"{plan.tier_label} — functional zones, in process order",
             size=_TITLE, bold=True)
    svg.text(
        _MARGIN,
        _MARGIN + _TITLE + Decimal(14),
        f"{len(zones)} zone(s), {plan.units} equipment unit(s). Counts are consolidated across "
        f"every product the line serves.",
        size=_SMALL,
        fill=SOFT,
    )

    placed: list[tuple[Zone, Box]] = []
    for zone in zones:
        box = Box(left, y, _BLOCK_W, zone.height)
        placed.append((zone, box))
        _block(svg, zone, box)
        y += zone.height + _GAP

    _material_flow(svg, placed)
    _personnel_flow(svg, placed)
    return svg.bytes()


def _block(svg: Svg, zone: Zone, box: Box) -> None:
    svg.rect(box, fill=SITE, stroke=INK, width=Decimal("1.1"), radius=_RADIUS)
    svg.text(box.x + _PAD, box.y + _TITLE + Decimal(5), zone.stage, size=_TITLE, bold=True)
    svg.text(
        box.x + box.width - _PAD,
        box.y + _TITLE + Decimal(5),
        f"{zone.units} unit(s)",
        size=_SMALL,
        anchor="end",
        fill=SOFT,
    )
    offset = box.y + _HEAD_H + _LINE_H
    for category, count in zone.equipment:
        svg.text(box.x + _PAD, offset, f"{count} x {category}", size=_SMALL, fill=INK)
        offset += _LINE_H


def _material_flow(svg: Svg, placed: Sequence[tuple[Zone, Box]]) -> None:
    """Receipt to dispatch, down the right-hand side, one arrow per transition."""
    if not placed:
        return
    x = placed[0][1].x + placed[0][1].width + Decimal(22)
    for (_, upper), (_, lower) in pairwise(placed):
        top = upper.y + upper.height
        svg.path(
            f"M{_n(x)},{_n(top)} L{_n(x)},{_n(lower.y - _ARROW_GAP)}",
            stroke=_MATERIAL,
            width=Decimal(2),
        )
        svg.arrowhead((x, lower.y - Decimal(2)), colour=_MATERIAL, down=True)
    svg.text(x + Decimal(8), placed[0][1].y + Decimal(6), "material", size=_SMALL,
             fill=_MATERIAL)


def _personnel_flow(svg: Svg, placed: Sequence[tuple[Zone, Box]]) -> None:
    """Personnel enter each zone from the corridor on the left, through gowning.

    Drawn as an entry tick per zone rather than a chain, because people do not
    flow from one stage to the next the way material does -- they enter the zone
    they work in and leave the way they came.
    """
    if not placed:
        return
    x = placed[0][1].x - Decimal(22)
    first, last = placed[0][1], placed[-1][1]
    svg.path(
        f"M{_n(x)},{_n(first.y)} L{_n(x)},{_n(last.y + last.height)}",
        stroke=_PERSONNEL,
        width=Decimal(2),
        dash="5 3",
    )
    for _, box in placed:
        middle = box.y + box.height / 2
        svg.path(
            f"M{_n(x)},{_n(middle)} L{_n(box.x - Decimal(3))},{_n(middle)}",
            stroke=_PERSONNEL,
            width=Decimal("1.4"),
        )
    svg.text(x - Decimal(6), first.y - Decimal(6), "personnel", size=_SMALL,
             anchor="end", fill=_PERSONNEL)
