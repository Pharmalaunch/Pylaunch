"""Deciding how many sheets File 2 is.

One sheet, unless the model has more than sixty rooms in a single building or
more than one building. Past either trigger the drawing becomes a hierarchical
set: a campus block diagram, one detailed floor plan per building, and a
legend/index sheet cross-referencing every Room_ID to its sheet. Every one of
them is a page inside the single File 2 output, never a separate file, and File 1
is unaffected either way.

The trigger is a fixed constant so the same input always yields the same split.
Note that it is *not* the same constant as §9's numbering threshold: sheets split
above sixty rooms, ids go composite above seventy-five. Two different numbers
that a single "when it gets big" constant would silently conflate.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import LimitExceeded
from pharma_layout.model.entities import Room, SheetPlan
from pharma_layout.model.panels import PANELS

__all__ = ["SheetPlanner"]

KIND_SINGLE = "single"
KIND_CAMPUS = "campus"
KIND_FLOOR_PLAN = "floor_plan"
KIND_LEGEND_INDEX = "legend_index"
KIND_PANEL = "panel"


@dataclass(frozen=True, slots=True)
class SheetPlanner:
    """Turns a room set into the sheet list File 2 will carry."""

    split_threshold: int
    split_on_multi_building: bool
    campus_sheet: bool
    legend_index_sheet: bool
    #: Whether §16n's reviewability panels publish. They exist because the
    #: master plan carries every mandatory layer at once, so a reader auditing
    #: one domain reads it through the others -- which is only a problem on a
    #: facility large enough to have split in the first place.
    panels: bool
    max_sheets: int

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> SheetPlanner:
        return cls(
            split_threshold=config.integer("sheets.split_threshold_rooms"),
            split_on_multi_building=config.flag("sheets.split_on_multi_building"),
            campus_sheet=config.flag("sheets.campus_sheet"),
            legend_index_sheet=config.flag("sheets.legend_index_sheet"),
            panels=config.flag("sheets.reviewability_panels"),
            max_sheets=config.integer("limits.max_sheets"),
        )

    def splits(self, rooms: Sequence[Room], *, buildings: int) -> bool:
        return len(rooms) > self.split_threshold or (buildings > 1 and self.split_on_multi_building)

    def plan(self, rooms: Sequence[Room], *, buildings: int = 1) -> tuple[SheetPlan, ...]:
        ids = tuple(r.room_id for r in rooms)
        sheets: tuple[SheetPlan, ...] = (
            self._set(ids, buildings)
            if self.splits(rooms, buildings=buildings)
            else self._one_sheet(ids)
        )

        if len(sheets) > self.max_sheets:
            raise LimitExceeded(
                "E-LIM-005",
                f"The sheet set would be {len(sheets)} sheets.",
                limit_key="limits.max_sheets",
                limit=self.max_sheets,
                observed=len(sheets),
            )
        return sheets

    def _one_sheet(self, ids: tuple[str, ...]) -> tuple[SheetPlan, ...]:
        """One floor plan, and §16n's panels beside it.

        The panels used to publish only when the set split, on the reasoning
        that reading one engineering domain through the others "is only a
        problem on a facility large enough to have split in the first place".
        §16n does not say that. Its trigger is whether "the complete master plan
        cannot be independently audited at the §18 legibility floor without
        hiding, merging or visually confusing engineering information" -- a
        congestion test over the domains drawn on one region, and a master plan
        carrying zoning, three flow layers, pressure, equipment and utilities at
        once fails it at any size.

        A room count was a proxy for that and a measurably wrong one: grouping
        rooms by function took this facility from 66 spaces to 31, under the
        split threshold, and seven panels stopped publishing without a single
        drawn object becoming easier to audit. The supplied reference plan is a
        30-room facility and carries seven.
        """
        return (
            SheetPlan(sheet_id="S01", index=1, kind=KIND_SINGLE, building_id="B1", room_ids=ids),
            *self._panels(ids, start=2),
        )

    def _panels(self, ids: tuple[str, ...], *, start: int) -> tuple[SheetPlan, ...]:
        """§16n's reviewability panels, numbered from ``start``."""
        return tuple(
            SheetPlan(
                sheet_id=f"S{start + offset:02d}",
                index=start + offset,
                kind=KIND_PANEL,
                building_id="B1",
                room_ids=ids,
                panel_code=view.code,
            )
            for offset, view in enumerate(PANELS if self.panels else ())
        )

    def _set(self, ids: tuple[str, ...], buildings: int) -> tuple[SheetPlan, ...]:
        """Campus sheet, one floor plan per building, then the index."""
        out: list[SheetPlan] = []
        index = 1
        if self.campus_sheet:
            out.append(
                SheetPlan(
                    sheet_id=f"S{index:02d}",
                    index=index,
                    kind=KIND_CAMPUS,
                    building_id=None,
                    room_ids=(),
                )
            )
            index += 1

        # One building today; the loop is what makes §8a's campus case a data
        # change rather than a code change when it arrives.
        for seq in range(1, buildings + 1):
            out.append(
                SheetPlan(
                    sheet_id=f"S{index:02d}",
                    index=index,
                    kind=KIND_FLOOR_PLAN,
                    building_id=f"B{seq}",
                    room_ids=ids,
                )
            )
            index += 1

        panels = self._panels(ids, start=index)
        out.extend(panels)
        index += len(panels)

        if self.legend_index_sheet:
            out.append(
                SheetPlan(
                    sheet_id=f"S{index:02d}",
                    index=index,
                    kind=KIND_LEGEND_INDEX,
                    building_id=None,
                    room_ids=ids,
                )
            )
        return tuple(out)
