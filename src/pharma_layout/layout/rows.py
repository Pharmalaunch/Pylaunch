"""Wrapping the room sequence into Room Rows, and the two pinning rules.

Rooms are appended to the current row until either the next card's width would
push the running width past the usable row width, or the row already holds ten
rooms -- whichever comes first. Both limits are versioned constants recomputed
against the run's own cards, never authored per project.

Two rooms escape the ordinary fill:

**Material Reception takes Row 1, Column 1.** Unconditionally. Its shutter faces
the inbound truck court, and the route can only reach a shutter on the building's
outer perimeter.

**The finished-goods terminus and Internal Dispatch are pinned as a unit to the
last columns of their row, and the row is force-terminated after them.** The
spec is explicit that ordinary sequential fill is *not* sufficient here: it would
put Internal Dispatch at a row end only by luck, and the outbound shutter needs
it there on every run. So the row ends after the pair whatever headroom remains.

Where the pair does not fit the current row's remaining width, the spec is
silent. ``layout.pinned_pair_overflow`` decides; the default starts a new row,
which keeps the pair adjacent, keeps Internal Dispatch at a row end, and keeps
the ten-room cap intact. Letting it overflow instead would push a card outside
the usable width, where the overlap gate would catch it only by accident --
nothing else is there to collide with.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import LayoutError
from pharma_layout.layout.cells import Cell
from pharma_layout.model.entities import RoleTags
from pharma_layout.model.enums import RoomKind
from pharma_layout.model.units import Units

__all__ = ["PlannedRow", "RowPlanner", "reception_jumps_a_change_room"]


def reception_jumps_a_change_room(cells: Sequence[Cell], roles: RoleTags) -> bool:
    """Whether pinning Material Reception moves it past an airlock.

    The change rooms were positioned by walking the candidate sequence and
    inserting one wherever the cleanliness scale changed. Pinning reordering
    that sequence is sanctioned by the spec, but if reception jumps *over* a
    change room then that airlock now gates a transition that has moved, and the
    drawing would show a personnel transition in the wrong place.

    On any ordinary input this is false: reception sits in the first zone
    cluster, which has no boundary before it. It becomes reachable when an
    operation name resolves reception into a later zone, and the honest response
    is to say so rather than to quietly redraw.
    """
    if roles.material_reception is None:
        return False
    ids = [c.room_id for c in cells]
    if roles.material_reception not in ids:
        return False
    before = cells[: ids.index(roles.material_reception)]
    return any(c.room.kind is RoomKind.CHANGE for c in before)


@dataclass(frozen=True, slots=True)
class PlannedRow:
    """One Room Row before coordinates are assigned."""

    number: int
    cells: tuple[Cell, ...]
    #: Why the row ended, carried through to the Row Occupancy gate's evidence.
    terminated_by: str

    def width(self, gap: GapRule) -> Units:
        return gap.run_width(self.cells)


@dataclass(frozen=True, slots=True)
class GapRule:
    """Two-tier horizontal spacing.

    Rooms in the same functional cluster sit at the tight gap; a cluster
    boundary within a row gets the wider one. Both are tight enough that the
    grid still reads as one building envelope.
    """

    same_zone: Units
    diff_zone: Units

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> GapRule:
        return cls(
            same_zone=Units(config.decimal("layout.gap_same_zone")),
            diff_zone=Units(config.decimal("layout.gap_diff_zone")),
        )

    def between(self, left: Cell, right: Cell) -> Units:
        return self.same_zone if left.zone == right.zone else self.diff_zone

    def run_width(self, cells: Sequence[Cell]) -> Units:
        if not cells:
            return Units(Decimal(0))
        total = cells[0].reserve_width
        for left, right in pairwise(cells):
            total = total + self.between(left, right) + right.reserve_width
        return total


@dataclass(frozen=True, slots=True)
class RowPlanner:
    """Wraps an ordered room sequence into rows."""

    usable_width: Units
    max_rooms: int
    gap: GapRule
    force_row_end_after_dispatch: bool
    pinned_pair_overflow: str

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> RowPlanner:
        return cls(
            usable_width=Units(config.decimal("layout.usable_row_width_units")),
            max_rooms=config.integer("layout.max_rooms_per_row"),
            gap=GapRule.from_config(config),
            force_row_end_after_dispatch=config.flag(
                "layout.force_row_end_after_internal_dispatch"
            ),
            pinned_pair_overflow=config.text("layout.pinned_pair_overflow"),
        )

    # ------------------------------------------------------------------ public

    def plan(self, cells: Sequence[Cell], roles: RoleTags) -> tuple[PlannedRow, ...]:
        """Wrap into rows, honouring both pinning rules."""
        ordered = self._reception_first(cells, roles)
        pinned = self._pinned_unit(ordered, roles)

        rows: list[PlannedRow] = []
        current: list[Cell] = []

        index = 0
        while index < len(ordered):
            if pinned and ordered[index].room_id == pinned[0].room_id:
                current, rows = self._place_pinned(pinned, current, rows)
                index += len(pinned)
                continue

            cell = ordered[index]
            self._check_fits_alone(cell)
            if current and not self._fits(current, cell):
                rows.append(self._row(len(rows) + 1, current, self._limit_reached(current, cell)))
                current = []
            current.append(cell)
            index += 1

        if current:
            rows.append(self._row(len(rows) + 1, current, "sequence_end"))
        return tuple(rows)

    # ----------------------------------------------------------------- pinning

    @staticmethod
    def _reception_first(cells: Sequence[Cell], roles: RoleTags) -> tuple[Cell, ...]:
        """Move Material Reception to the head of the sequence.

        Row 1 Column 1 is the first position the fill produces, so pinning is a
        reorder rather than a special case in the wrap loop.
        """
        if roles.material_reception is None:
            return tuple(cells)
        head = [c for c in cells if c.room_id == roles.material_reception]
        return (*head, *(c for c in cells if c.room_id != roles.material_reception))

    def _pinned_unit(self, cells: Sequence[Cell], roles: RoleTags) -> tuple[Cell, ...]:
        """The terminus and Internal Dispatch, which travel together."""
        if roles.terminus is None or roles.internal_dispatch is None:
            return ()
        ids = [c.room_id for c in cells]
        start, end = ids.index(roles.terminus), ids.index(roles.internal_dispatch)
        if end != start + 1:
            raise LayoutError(
                "E-LAY-002",
                f"{roles.terminus} and {roles.internal_dispatch} are separated by "
                f"{end - start - 1} room(s) in the candidate sequence.",
                remediation="The spec pins Internal Dispatch immediately after the "
                "finished-goods terminus and forbids an intervening zone. A change room lands "
                "between them when `dispatch.zone_class` differs from the terminus room's "
                "classification; set it to match.",
                context={
                    "terminus": roles.terminus,
                    "internal_dispatch": roles.internal_dispatch,
                    "between": end - start - 1,
                },
            )
        return (cells[start], cells[end])

    def _place_pinned(
        self, pinned: Sequence[Cell], current: list[Cell], rows: list[PlannedRow]
    ) -> tuple[list[Cell], list[PlannedRow]]:
        """Append the pinned pair, then force the row to end.

        The pair is subject to the same width limits as any other card. Pinning
        overrides *position*, not geometry -- and it is the one path where an
        over-wide card would go unnoticed, because the row it lands on has
        nothing else in it for the overlap gate to catch it against.
        """
        for cell in pinned:
            self._check_fits_alone(cell)

        candidate = [*current, *pinned]
        if current and self._overflows(candidate) and self.pinned_pair_overflow == "new_row":
            rows.append(self._row(len(rows) + 1, current, "pinned_pair_overflow"))
            candidate = list(pinned)
        self._check_pair_placeable(candidate, pinned)

        if self.force_row_end_after_dispatch:
            rows.append(self._row(len(rows) + 1, candidate, "forced_after_internal_dispatch"))
            return [], rows
        return candidate, rows

    def _overflows(self, cells: Sequence[Cell]) -> bool:
        return (
            self.gap.run_width(cells).value > self.usable_width.value or len(cells) > self.max_rooms
        )

    def _check_pair_placeable(self, candidate: Sequence[Cell], pinned: Sequence[Cell]) -> None:
        """Refuse a pinned pair that cannot sit on a row of its own.

        Two rules meet here and can contradict: §10 keeps the terminus and
        Internal Dispatch adjacent, and §7d ends the row after them. If the two
        together exceed the usable row width there is no arrangement that
        satisfies both, and silently overflowing would push the outbound shutter
        outside the building envelope it is supposed to sit on.
        """
        if self.pinned_pair_overflow != "new_row" or not self._overflows(candidate):
            return
        names = " + ".join(c.room_id for c in pinned)
        raise LayoutError(
            "E-LAY-006",
            f"The finished-goods pair ({names}) needs "
            f"{self.gap.run_width(pinned)} units on a row of its own, more than the usable row "
            f"width of {self.usable_width}.",
            remediation="The two rooms must stay adjacent and end their row, so neither can be "
            "moved. Lower `layout.units_per_metre` or raise `layout.usable_row_width_units`.",
            context={
                "pair": names,
                "pair_width": str(self.gap.run_width(pinned)),
                "usable_row_width": str(self.usable_width),
            },
        )

    # ------------------------------------------------------------------ wrap

    def _fits(self, current: Sequence[Cell], cell: Cell) -> bool:
        return not self._overflows([*current, cell])

    def _limit_reached(self, current: Sequence[Cell], cell: Cell) -> str:
        """Which of the two limits ended the row.

        Recorded rather than inferred: the Row Occupancy gate has to distinguish
        a legitimate wrap from a premature one, and it cannot re-derive the
        reason from the finished geometry alone.
        """
        if len(current) >= self.max_rooms:
            return "room_count"
        _ = cell
        return "row_width"

    def _check_fits_alone(self, cell: Cell) -> None:
        if cell.reserve_width.value > self.usable_width.value:
            raise LayoutError(
                "E-LAY-001",
                f"Room {cell.room_id} ({cell.room.name}) needs {cell.reserve_width} units, "
                f"wider than the usable row width of {self.usable_width}.",
                remediation="Lower `layout.units_per_metre` or raise "
                "`layout.usable_row_width_units`. Placing it anyway would push the card past the "
                "sheet edge, where nothing else sits for the overlap gate to catch it against.",
                context={
                    "room_id": cell.room_id,
                    "room": cell.room.name,
                    "card_width": str(cell.reserve_width),
                    "usable_row_width": str(self.usable_width),
                },
            )

    @staticmethod
    def _row(number: int, cells: Sequence[Cell], reason: str) -> PlannedRow:
        return PlannedRow(number=number, cells=tuple(cells), terminated_by=reason)
