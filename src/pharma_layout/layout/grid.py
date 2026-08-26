"""Coordinates, corridor bands and doors.

Positions come straight from the spec's formula: a card's x is the running sum
of the widths and gaps before it in its row, and a row's y is the running sum of
the heights before it, where a row's height is its tallest card. Zero overlap
then holds by construction rather than by a later check -- the check exists to
prove the construction was not broken, not to establish it.

**Corridor cadence.** Corridor 1 sits above Room Row 1; thereafter one is
inserted after every complete pair of rows, including the last pair even when no
row follows it -- the second row of a group doors *downward*, so a missing
trailing corridor would leave those doors opening into nothing. A final odd row
gets no corridor of its own and doors upward into the one above. That yields
``1 + floor(rows / 2)`` corridors.

The spec also states ``K = ceil(rows / 2)``, which disagrees for an even row
count: it omits the leading corridor. The insertion rule is the operative text --
it is concrete, and §7e's door geometry depends on it -- so it governs, with the
discrepancy recorded as conformance item C7.

**Door edges alternate, and that is the point.** Within each pair of rows the
first doors on its top edge and the second on its bottom, because each borders
exactly one corridor. A fixed edge is the specific defect the rule exists to
prevent: every second row's door would open onto the wall it shares with its
neighbour. The edge is therefore derived from the row's index, never defaulted.

**Zone runs are reserved here, not drawn here.** A run's header band is part of
the stack -- it takes vertical space above its row, and a band the renderer
invented at draw time would sit on top of the corridor above it. So the run is
measured where the row's coordinates are assigned, and the renderer paints the
rectangle it is handed, the same arrangement the card and its sizer have.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import LayoutError
from pharma_layout.layout.cells import ZONE_ON_RUN_HEADER, Cell
from pharma_layout.layout.rows import GapRule, PlannedRow
from pharma_layout.layout.zones import RunSizer
from pharma_layout.metrics import FontMetrics, metrics_for
from pharma_layout.model.entities import Corridor, Door, Placement, RoomRow, ZoneRun
from pharma_layout.model.enums import Edge
from pharma_layout.model.geometry import Point, Rect
from pharma_layout.model.units import Metres, Scale, Units

__all__ = ["Grid", "GridBuilder", "corridor_count", "door_corridor", "door_edge"]

_PAIR = 2
#: The one termination reason that means nothing followed the row, so there is
#: no wall on its right for it to reach. Every other reason means the row was
#: cut with rooms still to place, and can honestly be stretched back out.
_NEVER_JUSTIFY = "sequence_end"
#: Fraction along an edge where a door's hinge sits. A quarter in from the
#: leading corner keeps the leaf clear of a neighbouring card's own door.
_HINGE_AT = Decimal("0.25")
#: How far into the room the swing arc may reach, as a fraction of the room's
#: depth. The arc is a drawing convention -- §16a classes the *opening* as
#: physical and the symbol over it as presentation -- so bounding it costs no
#: engineering truth, while an unbounded one sweeps out through the back wall of
#: a shallow room. Half the depth keeps the quarter-circle inside the room it
#: belongs to at every aspect ratio on the tracked fixtures.
_SWING_DEPTH = Decimal("0.5")


def corridor_count(rows: int) -> int:
    """Corridors for a given row count, per the insertion rule."""
    return 0 if rows == 0 else 1 + rows // _PAIR


def door_edge(row_index: int) -> Edge:
    """Which edge of its card a room in row ``row_index`` doors onto."""
    return Edge.TOP if row_index % _PAIR == 0 else Edge.BOTTOM


def door_corridor(row_index: int) -> int:
    """The one corridor band a row borders, numbered from 1."""
    return row_index // _PAIR + (1 if row_index % _PAIR == 0 else _PAIR)


@dataclass(frozen=True, slots=True)
class _Span:
    """A zone run's horizontal extent, before the row's y is known."""

    zone: str
    ordinal: int
    room_ids: tuple[str, ...]
    x: Units
    width: Units


@dataclass(frozen=True, slots=True)
class Grid:
    """The placed building: cards, corridor bands, rows and the envelope."""

    placements: tuple[Placement, ...]
    corridors: tuple[Corridor, ...]
    rows: tuple[RoomRow, ...]
    envelope: Rect
    zone_runs: tuple[ZoneRun, ...] = ()


@dataclass(frozen=True, slots=True)
class GridBuilder:
    """Assigns coordinates to planned rows."""

    gap: GapRule
    row_gap: Units
    margin: Units
    corridor_height: Units
    door_leaf: Units
    #: The scale, kept so the door leaf can be drawn to the room's own door
    #: opening rather than a fixed schematic width.
    scale: Scale
    #: Whether the door leaf's width follows the room's door dimension. On by
    #: default; off restores the fixed schematic leaf of `layout.door_leaf_m`.
    proportional_leaf: bool
    corridor_role: str
    zone_headers: bool
    #: SPEC-v2 §8b. When true, even rows (Row 2, 4, ...) are laid out right to
    #: left, so the fill direction alternates and consecutive rooms across a row
    #: boundary are physical neighbours. Off is SPEC-v1 straight fill.
    serpentine: bool
    runs: RunSizer
    zone_order: tuple[str, ...]

    @classmethod
    def from_config(
        cls, config: ResolvedConfig, scale: Scale, metrics: FontMetrics | None = None
    ) -> GridBuilder:
        metrics = metrics or metrics_for(config)
        return cls(
            gap=GapRule.from_config(config),
            row_gap=Units(config.decimal("layout.row_gap_units")),
            margin=Units(config.decimal("layout.sheet_margin_units")),
            corridor_height=Metres(config.decimal("layout.corridor_width_m")).to_units(scale),
            door_leaf=Metres(config.decimal("layout.door_leaf_m")).to_units(scale),
            scale=scale,
            proportional_leaf=config.flag("doors.proportional_leaf"),
            corridor_role=_corridor_role(config),
            zone_headers=(config.text("conformance.C8_zone_label_placement") == ZONE_ON_RUN_HEADER),
            serpentine=config.flag("layout.serpentine_fill"),
            runs=RunSizer.from_config(config, metrics),
            zone_order=tuple(str(z) for z in config.seq("zones.sequence")),
        )

    def build(self, rows: Sequence[PlannedRow], top: Units | None = None) -> Grid:
        """Stack corridors and rows, then place every card in its row."""
        if not rows:
            raise LayoutError(
                "E-LAY-003",
                "No Room Rows were planned, so there is no building to place.",
                remediation="This follows an empty room set, which derive already refuses; "
                "reaching it means a row planner returned nothing for a non-empty model.",
                context={"rows": 0},
            )

        width = Units(max(self.gap.run_width(r.cells).value for r in rows))
        start = top if top is not None else self.margin
        y = start

        bands: list[Corridor] = []
        placements: list[Placement] = []
        placed_rows: list[RoomRow] = []
        runs: list[ZoneRun] = []

        bands.append(self._band(1, y, width))
        y = y + self.corridor_height

        for index, row in enumerate(rows):
            y = y + self.row_gap
            # The columns are laid out before the row's y is final, because the
            # header band's depth depends on how wide each run is and the cards
            # then start below it. x never depended on y, so nothing circular
            # here -- but computing the spans from the same list the cards are
            # placed from is what keeps a header over the rooms it names.
            # Even rows (0-based index odd = Row 2, 4, ...) fill right to left.
            columns = self._columns(row, width, reverse=self.serpentine and index % _PAIR == 1)
            spans = self._spans(row, columns)
            header_y = y
            depth = self._header_depth(spans, row.number)
            y = y + depth
            height = Units(max(c.reserve_height.value for c in row.cells))
            edge = door_edge(index)
            corridor = door_corridor(index)
            cards = self._row_cards(
                row, y, columns, index=index, edge=edge, corridor=corridor, height=height
            )
            placements.extend(cards)
            runs.extend(self._runs(row, spans, header_y, depth))
            placed_rows.append(
                RoomRow(
                    number=row.number,
                    room_ids=tuple(c.room_id for c in row.cells),
                    corridor=corridor,
                    door_edge=edge,
                )
            )
            y = y + height
            if index % _PAIR == 1:
                y = y + self.row_gap
                bands.append(self._band(len(bands) + 1, y, width))
                y = y + self.corridor_height

        envelope = Rect(self.margin, start, width, y - start)
        self._assert_corridor_count(bands, rows)
        cells = {cell.room_id: cell for row in rows for cell in row.cells}
        return Grid(
            placements=tuple(placements),
            corridors=tuple(self._served(band, placements, cells) for band in bands),
            rows=tuple(placed_rows),
            envelope=envelope,
            zone_runs=tuple(runs),
        )

    # ----------------------------------------------------------------- private

    def _served(
        self,
        corridor: Corridor,
        placements: Sequence[Placement],
        cells: Mapping[str, Cell],
    ) -> Corridor:
        """What the rooms doring onto this band make of it.

        Read from the doors rather than from adjacency. A corridor is not simply
        the band nearest a row -- the second row of a pair doors *downward*, so
        the band a room uses is two rows away from the band it happens to sit
        beside, and a corridor annotated from proximity would name the wrong
        rooms for half the sheet.
        """
        served = sorted(
            (p for p in placements if p.door is not None and p.door.corridor == corridor.number),
            key=lambda p: p.rect.x.value,
        )
        if not served:
            return corridor
        rooms = [cells[p.room_id].room for p in served if p.room_id in cells]
        ordinals = tuple(dict.fromkeys(self._ordinal(r.zone) for r in rooms))
        sequence = [r.lead_process_seq for r in rooms if r.lead_process_seq is not None]
        flows = None if len(sequence) < _PAIR else sequence[-1] > sequence[0]
        return replace(corridor, serves=ordinals, flows_right=flows)

    def _band(self, number: int, y: Units, width: Units) -> Corridor:
        return Corridor(
            number=number,
            role=self.corridor_role,
            band=Rect(self.margin, y, width, self.corridor_height),
        )

    def _columns(
        self, row: PlannedRow, width: Units, *, reverse: bool = False
    ) -> tuple[Units, ...]:
        """The left edge of every card in the row, aligned to ``row.cells``.

        Computed once and handed to both the cards and the zone-run spans. Two
        walks of the same arithmetic is how a header comes to sit half a card
        left of the rooms it covers.

        ``reverse`` places the cells right to left (SPEC-v2 §8b, even rows): the
        first-filled cell ends up at the right margin. The walk runs over the
        physical order and the result is mapped back to fill order, so the
        caller still indexes by ``row.cells`` position.

        A reversed row is **right-anchored**. A justified row already spans the
        full content width, so this is a no-op for it; but the last row is not
        justified -- it keeps its natural end like the last line of a paragraph
        -- and a short *reversed* last row would otherwise hug the left margin,
        putting its first-filled room at the opposite side from the previous
        row's last, which is the corner-to-corner jump §8b exists to remove. A
        short *odd* last row hugs the left correctly, so only reversed rows shift.
        """
        physical = list(reversed(row.cells)) if reverse else list(row.cells)
        lefts: list[Units] = []
        x = self.margin
        stretch = self._justification(row, width)
        for column, cell in enumerate(physical):
            if column:
                x = x + self.gap.between(physical[column - 1], cell) + stretch
            lefts.append(x)
            x = x + cell.reserve_width
        if not reverse:
            return tuple(lefts)
        shift = (self.margin + width) - (lefts[-1] + physical[-1].reserve_width)
        return tuple(reversed([left + shift for left in lefts]))

    def _row_cards(
        self,
        row: PlannedRow,
        y: Units,
        columns: Sequence[Units],
        *,
        index: int,
        edge: Edge,
        corridor: int,
        height: Units,
    ) -> list[Placement]:
        """Every card in the row, each at its own true size, fronting the corridor.

        The row is as deep as its deepest card *reserves*, and every card used to
        be drawn to that depth -- which put a second scale on the drawing, and
        one that was invisible precisely because it was uniform. Two rooms 5.4 m
        and 6.3 m deep came out the same 197 units, seventy-five such pairs in
        one facility, every one of them individually plausible.

        The argument for it was real and is answered elsewhere: equal heights put
        every room's dimensions on one line across the row, and ragged heights
        put them on five. A footer band is a presentation object, so it can be
        aligned in device space without the rectangle being stretched to meet it.

        A card shorter than its row sits flush against the corridor its door
        opens onto, which is where a room actually is: the slack falls at the
        back wall, not between the room and the corridor serving it.
        """
        out: list[Placement] = []
        for column, (cell, x) in enumerate(zip(row.cells, columns, strict=True)):
            top = y if edge is Edge.TOP else y + height - cell.height
            rect = Rect(x, top, cell.width, cell.height)
            out.append(
                Placement(
                    room_id=cell.room_id,
                    rect=rect,
                    row=index + 1,
                    col=column + 1,
                    door=self._door(cell, rect, edge, corridor),
                    band=Rect(x, y, cell.reserve_width, height),
                )
            )
        return out

    def _spans(self, row: PlannedRow, columns: Sequence[Units]) -> list[_Span]:
        """Break the row into stretches of one zone, and measure each one.

        The span covers the cards themselves rather than the gaps beyond them,
        so a run's width is a fact about the rooms under it. Where the row's
        justification has widened the gaps, the last card's right edge is where
        the run ends.
        """
        if not self.zone_headers:
            return []
        out: list[_Span] = []
        start = 0
        for index in range(1, len(row.cells) + 1):
            if index < len(row.cells) and row.cells[index].zone == row.cells[start].zone:
                continue
            # min/max over the span rather than [start]..[index-1], because a
            # serpentine (even) row's columns descend in fill order, so the
            # left edge is not the first cell's. A fill-contiguous stretch is
            # physically contiguous either way, so the extent is well defined.
            members = range(start, index)
            left = min(columns[k] for k in members)
            right = max(columns[k] + row.cells[k].reserve_width for k in members)
            zone = row.cells[start].zone
            out.append(
                _Span(
                    zone=zone,
                    ordinal=self._ordinal(zone),
                    room_ids=tuple(c.room_id for c in row.cells[start:index]),
                    x=left,
                    width=right - left,
                )
            )
            start = index
        return out

    def _header_depth(self, spans: Sequence[_Span], row: int) -> Units:
        """One depth for the row, taken from its deepest header."""
        if not spans:
            return Units(Decimal(0))
        return self.runs.row_depth(
            [
                self.runs.header(s.zone, s.ordinal, s.width, row=row if index == 0 else 0)
                for index, s in enumerate(spans)
            ]
        )

    def _runs(
        self, row: PlannedRow, spans: Sequence[_Span], y: Units, depth: Units
    ) -> list[ZoneRun]:
        return [
            ZoneRun(
                row=row.number,
                zone=span.zone,
                ordinal=span.ordinal,
                room_ids=span.room_ids,
                band=Rect(span.x, y, span.width, depth),
                leads_row=index == 0,
            )
            for index, span in enumerate(spans)
        ]

    def _ordinal(self, zone: str) -> int:
        """Where the zone sits in the declared process order, from one.

        Absence is refused rather than defaulted to the end of the ramp: a zone
        outside ``zones.sequence`` would take a colour that says it comes last
        in a process it is not part of, and derive already rejects one, so
        reaching this means the sequence was edited out from under a placed
        model.
        """
        try:
            return self.zone_order.index(zone) + 1
        except ValueError:
            raise LayoutError(
                "E-LAY-005",
                f"Zone {zone!r} is not in `zones.sequence`, so it has no place in the "
                f"process order the zone-run spine colours.",
                remediation=f"Add it to `zones.sequence`, which currently reads: "
                f"{', '.join(self.zone_order)}.",
                context={"zone": zone},
            ) from None

    def _justification(self, row: PlannedRow, width: Units) -> Units:
        """How much to add to each gap so the row finishes flush on the right.

        Every row is justified except the one the room sequence simply ran out
        on, which keeps its natural end the way the last line of a paragraph is
        not stretched to the margin. Widening the gaps rather than the cards is
        what keeps this presentational: card width still encodes the room's own
        length, which is the one thing on the sheet that width is allowed to
        mean.

        **The forced row has to be justified, and it is not a matter of taste.**
        It used to be excluded along with the last one, on the reasoning that a
        row the planner cut short for a reason of its own should keep its
        natural end. That reasoning defeats the rule it sits beside. Internal
        Dispatch is pinned to the last column of its row for one purpose --
        §7h wants its roller shutter on the building's *outer* wall -- and an
        unjustified row makes "last column" and "the envelope's edge" two
        different places. On the workbook this was calibrated against -- not the
        tracked fixture, so the figure is history rather than a claim you can
        re-derive -- they were 230 units apart:
        the shutter was drawn on an interior wall and the outbound truck route
        turned back inside the building envelope to reach it. G09 now measures
        that rather than trusting this comment.

        ``sequence_end`` is reachable by exactly one row, the trailing one, so
        naming it is naming the last row without having to be told which it is.
        """
        if row.terminated_by == _NEVER_JUSTIFY or len(row.cells) < _PAIR:
            return Units(Decimal(0))
        slack = width - self.gap.run_width(row.cells)
        if slack.value <= 0:
            return Units(Decimal(0))
        return slack / Decimal(len(row.cells) - 1)

    def _door(self, cell: Cell, rect: Rect, edge: Edge, corridor: int) -> Door:
        """One door on the edge that borders the corridor, at its approved width.

        §16a lists "doors and openings" among the physical objects that take the
        one global transform, so the opening in the wall is the room's approved
        door dimension through that transform and nothing else.

        It used to be clamped to a quarter of the room's width, and on the
        tracked equipment matrix that silently narrowed 29 of 43 doors --
        `R-34`'s 4.6 m opening was drawn at 2.4 m with "4.6 m" printed beside
        it. §16a's fifth invariant is written against exactly that: a wrongly
        drawn object must not be "legitimised by a correct label". Measured
        before the clamp came off: no door on any tracked fixture is wider than
        its own wall, the widest being 63% of it.

        The swing arc is the presentation half and keeps a bound, because an arc
        is a convention rather than a measurement and one that sweeps out
        through the back wall of a shallow room states nothing true either. The
        hinge yields where it must: a door wide enough that a quarter-width
        offset would push its far jamb past the corner is hung back from the
        corner instead, which moves a symbol and no geometry.

        A door wider than its own wall is drawn at its width and overhangs it.
        No tracked input produces one, and if one arrives the drawing should say
        so: §16a's rule for a body that does not fit its room is that the defect
        "is never resolved by scaling, cropping, moving or omitting", and a door
        quietly narrowed to fit is all four at once.
        """
        opening = (
            cell.room.door.length.to_units(self.scale)
            if self.proportional_leaf and cell.room.door is not None
            else self.door_leaf
        )
        quarter = Units(rect.width.value * _HINGE_AT)
        offset = max(Units(Decimal(0)), min(quarter, rect.width - opening))
        swing = min(opening, Units(rect.height.value * _SWING_DEPTH))
        y = rect.y if edge is Edge.TOP else rect.bottom
        hinge = Point(rect.x + offset, y)
        return Door(
            room_id=cell.room_id,
            corridor=corridor,
            peer_room_id=None,
            edge=edge,
            hinge=hinge,
            leaf_end=Point(hinge.x + opening, y),
            arc_radius=swing.value,
        )

    @staticmethod
    def _assert_corridor_count(bands: Sequence[Corridor], rows: Sequence[PlannedRow]) -> None:
        expected = corridor_count(len(rows))
        if len(bands) != expected:
            raise LayoutError(
                "E-LAY-004",
                f"Placed {len(bands)} corridor band(s) for {len(rows)} Room Row(s); "
                f"the insertion rule requires {expected}.",
                remediation="This is an internal disagreement between the stacking loop and "
                "`corridor_count`, which the Corridor Sequencing gate also checks. Report it.",
                context={"rows": len(rows), "placed": len(bands), "expected": expected},
            )


def _corridor_role(config: ResolvedConfig) -> str:
    """The corridor's declared flow role.

    The dual-corridor rule and the one-door-per-room rule cannot both hold, and
    the register explicitly permits a blank for mixed flow -- so the default
    labels one band as carrying both, rather than silently implying a
    differentiation the geometry does not have.
    """
    if config.text("corridors.role_model") == "mixed":
        return config.text("corridors.name_template_mixed")
    return ""
