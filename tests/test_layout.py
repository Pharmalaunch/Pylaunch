"""Packing, corridors, doors and renumbering.

Layout is where a plausible implementation produces a *wrong drawing* rather
than an error, so these tests are mostly about position: which row a card lands
in, which edge its door is on, and whether the id it ends up with is the one the
sheet reads in.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.derive.facility import build_facility
from pharma_layout.errors import LayoutError, LimitExceeded
from pharma_layout.layout.cells import Cell, CellSizer
from pharma_layout.layout.grid import GridBuilder, corridor_count, door_corridor, door_edge
from pharma_layout.layout.plan import build_layout
from pharma_layout.layout.routes import RouteBuilder
from pharma_layout.layout.rows import GapRule, RowPlanner, reception_jumps_a_change_room
from pharma_layout.layout.sheets import KIND_CAMPUS, KIND_LEGEND_INDEX, SheetPlanner
from pharma_layout.layout.site import SiteBuilder
from pharma_layout.layout.spatial import overlapping
from pharma_layout.model.entities import Placement, RoleTags
from pharma_layout.model.enums import (
    Confidence,
    Edge,
    FlowKind,
    RoomKind,
    RouteKind,
    SiteSlot,
    ZoneClass,
)
from pharma_layout.model.geometry import Rect, u
from pharma_layout.model.units import Scale, Units
from pharma_layout.pipeline import RunContext, extract, normalize
from tests.helpers import record, room

CNC = ZoneClass.UNCLASSIFIED_CNC


@pytest.fixture(scope="module")
def cfg():
    return load_config()


@pytest.fixture(scope="module")
def scale(cfg) -> Scale:
    return Scale(cfg.decimal("layout.units_per_metre"))


THREE_ROWS = (
    record(
        sid="EM-0001",
        drug="Alpha 10 mg",
        stage="Raw Material Receipt",
        operation="Goods Receipt & Verification",
        process_seq=10,
        cleanroom_grade_raw="Unclassified / Controlled-Not-Classified (CNC)",
        hvac_classification_raw="CNC - Ventilated",
    ),
    record(sid="EM-0002", drug="Alpha 10 mg", process_seq=120),
    record(
        sid="EM-0003",
        drug="Alpha 10 mg",
        stage="Finished Goods",
        operation="Controlled Storage (Post-Release)",
        process_seq=300,
        cleanroom_grade_raw="Unclassified / Controlled-Not-Classified (CNC)",
        hvac_classification_raw="CNC - Ventilated",
    ),
)


def placed(rows=THREE_ROWS, **kwargs):
    config = load_config(**kwargs)
    model = build_facility(rows, config, input_digest="test")
    return build_layout(model, config, Scale(config.decimal("layout.units_per_metre"))).model


@pytest.fixture(scope="module")
def real_model(tmp_path_factory):
    """The supplied workbook, placed. Skipped where it is not on this machine."""
    path = Path.home() / "Downloads" / "_Equipment_Matrix.xlsx"
    if not path.is_file():
        pytest.skip(f"the supplied Equipment Matrix is not at {path}")
    config = load_config()
    ctx = RunContext.build(config, tmp_path_factory.mktemp("real"))
    records = normalize(extract(path, ctx), ctx)
    derived = build_facility(records, config, input_digest="t")
    return build_layout(derived, config, ctx.scale).model


def cell(room_id: str, width: int, *, zone: str = "Warehouse", height: int = 130) -> Cell:
    return Cell(room=room(room_id, CNC, zone=zone), width=u(width), height=u(height))


class TestCellSizing:
    def test_a_card_is_proportional_to_its_room(self, cfg, scale) -> None:
        sizer = CellSizer.from_config(cfg, scale)
        small = sizer.size(room("R-01", CNC))
        assert small.width.value == room("R-01", CNC).dims.length.to_units(scale).value

    def test_the_floor_applies_only_below_it(self, cfg, scale) -> None:
        """A safeguard for an exceptional room, not the usual determinant."""
        sizer = CellSizer.from_config(cfg, scale)
        tiny = room("R-01", CNC)
        tiny = replace(tiny, dims=replace(tiny.dims, length=tiny.dims.length * Decimal("0.1")))
        assert sizer.size(tiny).width == sizer.min_width

    def test_height_grows_with_the_equipment_block_and_width_does_not(self, cfg, scale) -> None:
        """§13a extends only the height; width encodes the real footprint."""
        sizer = CellSizer.from_config(cfg, scale)
        bare = room("R-01", CNC)
        loaded = replace(bare, records=tuple(record(sid=f"EM-{i:04d}") for i in range(30)))
        assert sizer.size(loaded).height > sizer.size(bare).height
        assert sizer.size(loaded).width == sizer.size(bare).width

    def test_the_content_formula_matches_the_scale_calibration(self, cfg, scale) -> None:
        sizer = CellSizer.from_config(cfg, scale)
        assert sizer.content_height(0) == sizer.header
        assert sizer.content_height(4) == sizer.header + sizer.line_height * 4


class TestRowWrapping:
    def test_a_row_wraps_on_width(self, cfg) -> None:
        planner = RowPlanner.from_config(cfg)
        cells = tuple(cell(f"R-{i:02d}", 700) for i in range(1, 5))
        rows = planner.plan(cells, RoleTags())
        assert [len(r.cells) for r in rows] == [2, 2]
        assert rows[0].terminated_by == "row_width"

    def test_a_row_wraps_on_the_ten_room_cap(self, cfg) -> None:
        planner = RowPlanner.from_config(cfg)
        cells = tuple(cell(f"R-{i:02d}", 100) for i in range(1, 13))
        rows = planner.plan(cells, RoleTags())
        assert [len(r.cells) for r in rows] == [10, 2]
        assert rows[0].terminated_by == "room_count"

    def test_whichever_limit_comes_first_wins(self, cfg) -> None:
        """Ten narrow cards fit on width; ten wide ones do not."""
        planner = RowPlanner.from_config(cfg)
        narrow = planner.plan(tuple(cell(f"N-{i:02d}", 130) for i in range(10)), RoleTags())
        wide = planner.plan(tuple(cell(f"W-{i:02d}", 300) for i in range(10)), RoleTags())
        assert len(narrow) == 1
        assert len(wide) > 1

    def test_a_card_wider_than_the_row_is_refused(self, cfg) -> None:
        planner = RowPlanner.from_config(cfg)
        with pytest.raises(LayoutError) as exc:
            planner.plan((cell("R-01", 4000),), RoleTags())
        assert exc.value.code == "E-LAY-001"
        assert "layout.units_per_metre" in (exc.value.remediation or "")

    def test_the_two_tier_gap_widens_at_a_zone_boundary(self, cfg) -> None:
        gap = GapRule.from_config(cfg)
        same = gap.run_width((cell("A", 100), cell("B", 100)))
        across = gap.run_width((cell("A", 100), cell("B", 100, zone="Utilities")))
        assert across > same


class TestPinning:
    def test_material_reception_takes_row_one_column_one(self, cfg) -> None:
        planner = RowPlanner.from_config(cfg)
        cells = tuple(cell(f"R-{i:02d}", 200) for i in range(1, 8))
        rows = planner.plan(cells, RoleTags(material_reception="R-05"))
        assert rows[0].cells[0].room_id == "R-05"

    def test_the_terminus_pair_ends_its_row(self, cfg) -> None:
        planner = RowPlanner.from_config(cfg)
        cells = tuple(cell(f"R-{i:02d}", 200) for i in range(1, 9))
        rows = planner.plan(cells, RoleTags(terminus="R-03", internal_dispatch="R-04"))
        row = next(r for r in rows if "R-04" in [c.room_id for c in r.cells])
        assert row.cells[-1].room_id == "R-04"
        assert row.cells[-2].room_id == "R-03"

    def test_the_row_is_force_terminated_even_with_headroom(self, cfg) -> None:
        """Ordinary fill would leave Internal Dispatch mid-row on most runs."""
        planner = RowPlanner.from_config(cfg)
        cells = tuple(cell(f"R-{i:02d}", 120) for i in range(1, 9))
        rows = planner.plan(cells, RoleTags(terminus="R-03", internal_dispatch="R-04"))
        assert len(rows[0].cells) == 4
        assert rows[0].terminated_by == "forced_after_internal_dispatch"

    def test_a_pair_that_does_not_fit_starts_a_new_row(self, cfg) -> None:
        planner = RowPlanner.from_config(cfg)
        cells = (
            cell("R-01", 700),
            cell("R-02", 700),
            cell("R-03", 400),
            cell("R-04", 400),
        )
        rows = planner.plan(cells, RoleTags(terminus="R-03", internal_dispatch="R-04"))
        assert [c.room_id for c in rows[0].cells] == ["R-01", "R-02"]
        assert [c.room_id for c in rows[1].cells] == ["R-03", "R-04"]
        assert rows[0].terminated_by == "pinned_pair_overflow"

    def test_a_separated_pair_is_refused_rather_than_drawn_apart(self, cfg) -> None:
        planner = RowPlanner.from_config(cfg)
        cells = tuple(cell(f"R-{i:02d}", 200) for i in range(1, 6))
        with pytest.raises(LayoutError) as exc:
            planner.plan(cells, RoleTags(terminus="R-01", internal_dispatch="R-04"))
        assert exc.value.code == "E-LAY-002"
        assert "dispatch.zone_class" in (exc.value.remediation or "")


class TestCorridorsAndDoors:
    @pytest.mark.parametrize(
        ("rows", "expected"), [(1, 1), (2, 2), (3, 2), (4, 3), (5, 3), (10, 6)]
    )
    def test_corridor_count_follows_the_insertion_rule(self, rows: int, expected: int) -> None:
        """One above Row 1, then one after every complete pair.

        The spec's summary formula ceil(rows/2) omits the leading corridor and
        disagrees for an even row count; C7 records the reading taken.
        """
        assert corridor_count(rows) == expected

    def test_every_second_row_doors_downward(self) -> None:
        """The alternation is the point; a fixed edge is the defect §7e names."""
        assert [door_edge(i) for i in range(4)] == [
            Edge.TOP,
            Edge.BOTTOM,
            Edge.TOP,
            Edge.BOTTOM,
        ]

    def test_each_row_borders_exactly_one_corridor(self) -> None:
        assert [door_corridor(i) for i in range(5)] == [1, 2, 2, 3, 3]

    def test_a_trailing_single_row_doors_up_into_the_last_corridor(self) -> None:
        """R=5 makes three corridors; row 5 borders the third, from above."""
        assert door_edge(4) is Edge.TOP
        assert door_corridor(4) == corridor_count(5)

    def test_placed_doors_sit_on_the_edge_the_rule_names(self, cfg, scale) -> None:
        rows = RowPlanner.from_config(cfg).plan(
            tuple(cell(f"R-{i:02d}", 700) for i in range(1, 7)), RoleTags()
        )
        grid = GridBuilder.from_config(cfg, scale).build(rows)
        for placement in grid.placements:
            assert placement.door is not None
            edge = door_edge(placement.row - 1)
            expected = placement.rect.y if edge is Edge.TOP else placement.rect.bottom
            assert placement.door.hinge.y == expected

    def test_a_corridor_band_spans_the_grid(self, cfg, scale) -> None:
        rows = RowPlanner.from_config(cfg).plan((cell("R-01", 300), cell("R-02", 900)), RoleTags())
        grid = GridBuilder.from_config(cfg, scale).build(rows)
        assert all(c.band.width == grid.envelope.width for c in grid.corridors)

    def test_every_room_carries_exactly_one_door(self) -> None:
        model = placed()
        doors = [p.door for p in model.buildings[0].placements]
        assert all(d is not None for d in doors)
        assert len(doors) == len(model.rooms)


class TestPacking:
    def test_cards_do_not_overlap(self) -> None:
        model = placed()
        assert overlapping(model.buildings[0].placements).clean

    def test_x_is_the_running_sum_of_widths_and_gaps(self, cfg, scale) -> None:
        rows = RowPlanner.from_config(cfg).plan(
            (cell("R-01", 200), cell("R-02", 300), cell("R-03", 250)), RoleTags()
        )
        grid = GridBuilder.from_config(cfg, scale).build(rows)
        gap = GapRule.from_config(cfg).same_zone
        margin = Units(cfg.decimal("layout.sheet_margin_units"))
        xs = [p.rect.x for p in grid.placements]
        assert xs[0] == margin
        assert xs[1] == margin + u(200) + gap
        assert xs[2] == margin + u(200) + gap + u(300) + gap

    def test_a_row_is_as_tall_as_its_tallest_card(self, cfg, scale) -> None:
        """The next row starts below the tallest card, not the average one."""
        planner = RowPlanner.from_config(cfg)
        rows = planner.plan(
            (
                cell("R-01", 700, height=130),
                cell("R-02", 700, height=400),
                cell("R-03", 700, height=150),
            ),
            RoleTags(),
        )
        grid = GridBuilder.from_config(cfg, scale).build(rows)
        first_row = [p for p in grid.placements if p.row == 1]
        second_row = [p for p in grid.placements if p.row == 2]
        assert second_row[0].rect.y.value >= max(p.rect.bottom.value for p in first_row)

    def test_the_scan_finds_a_deliberate_overlap(self) -> None:
        """A packing check that cannot fail proves nothing."""
        same = Rect(u(0), u(0), u(100), u(100))
        pair = (
            Placement(room_id="R-01", rect=same, row=1, col=1, door=None),
            Placement(room_id="R-02", rect=same, row=1, col=2, door=None),
        )
        scan = overlapping(pair)
        assert scan.pairs == (("R-01", "R-02"),)

    def test_abutting_cards_are_not_an_overlap(self) -> None:
        pair = (
            Placement(
                room_id="R-01", rect=Rect(u(0), u(0), u(100), u(100)), row=1, col=1, door=None
            ),
            Placement(
                room_id="R-02", rect=Rect(u(100), u(0), u(100), u(100)), row=1, col=2, door=None
            ),
        )
        assert overlapping(pair).clean

    def test_the_index_stays_well_below_a_pairwise_scan(self) -> None:
        """§25b's complexity bound, as an assertion rather than a claim."""
        cards = tuple(
            Placement(
                room_id=f"R-{i:04d}",
                rect=Rect(u(i % 40 * 200), u(i // 40 * 200), u(180), u(180)),
                row=i // 40,
                col=i % 40,
                door=None,
            )
            for i in range(1200)
        )
        scan = overlapping(cards)
        assert scan.clean
        assert scan.comparisons < len(cards) * len(cards) // 4


class TestRenumbering:
    def test_ids_follow_the_packed_reading_order(self) -> None:
        """§9 numbers from the packed coordinates, never the candidate order."""
        model = placed()
        ordered = sorted(
            model.buildings[0].placements, key=lambda p: (p.rect.y.value, p.rect.x.value)
        )
        assert [p.room_id for p in ordered] == [f"R-{i:02d}" for i in range(1, len(ordered) + 1)]

    def test_reception_ends_up_as_room_one(self) -> None:
        model = placed()
        assert model.roles.material_reception == "R-01"

    def test_every_reference_is_rewritten(self) -> None:
        """A stale id surviving in one structure is the risk a rename pass runs."""
        model = placed()
        known = {r.room_id for r in model.rooms}
        assert {e.room_id for e in model.equipment} <= known
        assert {p.room_id for p in model.buildings[0].placements} == known
        assert {rid for r in model.rooms for rid in r.serves} <= known
        for role in (
            model.roles.material_reception,
            model.roles.terminus,
            model.roles.internal_dispatch,
        ):
            assert role is None or role in known

    def test_doors_are_renamed_with_their_rooms(self) -> None:
        for placement in placed().buildings[0].placements:
            assert placement.door is not None
            assert placement.door.room_id == placement.room_id

    def test_change_rooms_still_point_at_the_rooms_they_serve(self) -> None:
        model = placed()
        change = [r for r in model.rooms if r.kind is RoomKind.CHANGE]
        assert change
        for cr in change:
            assert cr.serves
            assert all(model.room(rid) for rid in cr.serves)


class TestSheetPlanning:
    def test_a_small_facility_is_one_sheet(self, cfg) -> None:
        rooms = tuple(room(f"R-{i:02d}", CNC) for i in range(10))
        assert len(SheetPlanner.from_config(cfg).plan(rooms)) == 1

    def test_crossing_the_threshold_produces_a_sheet_set(self, cfg) -> None:
        rooms = tuple(room(f"R-{i:03d}", CNC) for i in range(61))
        sheets = SheetPlanner.from_config(cfg).plan(rooms)
        kinds = [s.kind for s in sheets]
        assert kinds[0] == KIND_CAMPUS
        assert kinds[-1] == KIND_LEGEND_INDEX
        assert len(sheets) == 3

    def test_the_index_sheet_cross_references_every_room(self, cfg) -> None:
        rooms = tuple(room(f"R-{i:03d}", CNC) for i in range(61))
        index = SheetPlanner.from_config(cfg).plan(rooms)[-1]
        assert len(index.room_ids) == len(rooms)

    def test_the_sheet_ceiling_is_enforced(self) -> None:
        cfg = load_config(set_overrides=["limits.max_sheets=2"])
        rooms = tuple(room(f"R-{i:03d}", CNC) for i in range(61))
        with pytest.raises(LimitExceeded) as exc:
            SheetPlanner.from_config(cfg).plan(rooms)
        assert exc.value.code == "E-LIM-005"

    def test_the_sheet_threshold_is_not_the_numbering_threshold(self, cfg) -> None:
        """Sixty splits sheets; seventy-five switches ids. Conflating them would
        give composite ids to a facility that only needed a second sheet."""
        rooms = tuple(room(f"R-{i:03d}", CNC) for i in range(61))
        assert SheetPlanner.from_config(cfg).splits(rooms, buildings=1)
        assert cfg.integer("layout.flat_id_threshold") == 75


class TestPhase2:
    def test_it_never_moves_a_room_between_rows(self) -> None:
        """The swap-scope invariant, asserted directly."""
        config = load_config()
        model = build_facility(THREE_ROWS, config, input_digest="t")
        result = build_layout(model, config, Scale(config.decimal("layout.units_per_metre")))
        for row, planned in zip(result.model.buildings[0].rows, result.rows, strict=True):
            assert len(row.room_ids) == len(planned.cells)

    def test_it_runs_within_the_declared_pass_budget(self, cfg) -> None:
        config = load_config()
        model = build_facility(THREE_ROWS, config, input_digest="t")
        result = build_layout(model, config, Scale(config.decimal("layout.units_per_metre")))
        assert result.refinement.passes_run <= cfg.integer("layout.phase2_passes")
        assert len(result.refinement.swaps_applied) <= result.refinement.passes_run

    def test_it_never_makes_the_layout_worse(self) -> None:
        config = load_config()
        model = build_facility(THREE_ROWS, config, input_digest="t")
        result = build_layout(model, config, Scale(config.decimal("layout.units_per_metre")))
        assert result.refinement.final_cost <= result.refinement.initial_cost

    def test_what_it_did_is_disclosed(self) -> None:
        texts = " ".join(n.text for n in placed().assumptions)
        assert "Phase 2 refinement ran" in texts


class TestRealMatrix:
    def test_the_building_is_coherent(self, real_model) -> None:
        real_model.invariants()
        assert overlapping(real_model.buildings[0].placements).clean

    def test_the_row_and_corridor_counts_agree(self, real_model) -> None:
        building = real_model.buildings[0]
        assert len(building.corridors) == corridor_count(len(building.rows))
        assert real_model.counts.room_rows == len(building.rows)
        assert real_model.counts.corridors == len(building.corridors)

    def test_no_row_exceeds_the_ten_room_cap(self, real_model) -> None:
        assert all(len(r.room_ids) <= 10 for r in real_model.buildings[0].rows)

    def test_internal_dispatch_is_last_in_its_row(self, real_model) -> None:
        row = next(
            r
            for r in real_model.buildings[0].rows
            if real_model.roles.internal_dispatch in r.room_ids
        )
        assert row.room_ids[-1] == real_model.roles.internal_dispatch

    def test_the_terminus_immediately_precedes_it(self, real_model) -> None:
        row = next(
            r
            for r in real_model.buildings[0].rows
            if real_model.roles.internal_dispatch in r.room_ids
        )
        assert row.room_ids[-2] == real_model.roles.terminus

    def test_fifty_three_rooms_stay_on_one_sheet_with_flat_ids(self, real_model) -> None:
        assert len(real_model.rooms) == 53
        assert real_model.numbering_scheme == "flat"
        assert len(real_model.sheets) == 1

    def test_placing_twice_gives_the_same_geometry(self) -> None:
        path = Path.home() / "Downloads" / "_Equipment_Matrix.xlsx"
        if not path.is_file():
            pytest.skip("the supplied Equipment Matrix is not on this machine")
        config = load_config()
        ctx = RunContext.build(config, Path("/tmp"))
        records = normalize(extract(path, ctx), ctx)
        first = build_layout(
            build_facility(records, config, input_digest="t"), config, ctx.scale
        ).model
        second = build_layout(
            build_facility(records, config, input_digest="t"), config, ctx.scale
        ).model
        assert first.buildings == second.buildings


class TestPinningDisplacement:
    """Pinning reorders the sequence the change-room walk was computed against."""

    def test_the_ordinary_case_displaces_nothing(self) -> None:
        cells = (cell("R-01", 200), cell("R-02", 200))
        assert not reception_jumps_a_change_room(cells, RoleTags(material_reception="R-01"))

    def test_jumping_over_an_airlock_is_disclosed_not_absorbed(self) -> None:
        airlock = Cell(
            room=room("R-02", CNC, kind=RoomKind.CHANGE, name="Change Room"),
            width=u(200),
            height=u(130),
        )
        cells = (cell("R-01", 200), airlock, cell("R-03", 200))
        assert reception_jumps_a_change_room(cells, RoleTags(material_reception="R-03"))

    def test_no_reception_role_is_not_a_displacement(self) -> None:
        assert not reception_jumps_a_change_room((cell("R-01", 200),), RoleTags())


class TestSiteAndRoutes:
    def test_both_site_rows_are_generated(self) -> None:
        model = placed()
        slots = {e.slot for e in model.site}
        assert slots == {SiteSlot.CONTEXT_STRIP, SiteSlot.UTILITY_ROW}
        assert len([e for e in model.site if e.slot is SiteSlot.CONTEXT_STRIP]) == 4
        assert len([e for e in model.site if e.slot is SiteSlot.UTILITY_ROW]) == 3

    def test_the_default_sequence_keeps_its_left_to_right_order(self, cfg) -> None:
        model = placed()
        context = [e for e in model.site if e.slot is SiteSlot.CONTEXT_STRIP]
        assert [e.name for e in context] == [str(x) for x in cfg.seq("site.context_strip")]
        assert [e.rect.x.value for e in context] == sorted(e.rect.x.value for e in context)

    def test_site_boxes_are_tagged_assumed(self) -> None:
        """A versioned default is not something the input stated."""
        assert all(e.confidence is Confidence.ASSUMED for e in placed().site)

    def test_the_strip_sits_above_the_building_and_utilities_below(self) -> None:
        model = placed()
        envelope = model.buildings[0].envelope
        for element in model.site:
            if element.slot is SiteSlot.CONTEXT_STRIP:
                assert element.rect.bottom.value <= envelope.y.value
            else:
                assert element.rect.y.value >= envelope.bottom.value

    def test_both_routes_are_drawn(self) -> None:
        model = placed()
        assert {r.kind for r in model.routes} == {RouteKind.INBOUND, RouteKind.OUTBOUND}

    def test_a_route_never_crosses_a_card_or_a_site_box(self) -> None:
        """§7b requires a mechanical test, so this is one rather than a look."""
        model = placed()
        obstacles = tuple(p.rect for p in model.buildings[0].placements) + tuple(
            e.rect for e in model.site
        )
        for route in model.routes:
            assert not route.polyline.enters_any(obstacles)

    def test_the_boundary_line_never_crosses_anything_either(self) -> None:
        model = placed()
        obstacles = tuple(p.rect for p in model.buildings[0].placements) + tuple(
            e.rect for e in model.site
        )
        assert model.site_boundary is not None
        assert not model.site_boundary.enters_any(obstacles)

    def test_a_route_never_runs_diagonally(self) -> None:
        """Every turn on this drawing is orthogonal; a diagonal would be a
        shortcut across the outer margin toward the grid's face."""
        for route in placed().routes:
            for segment in route.polyline.segments():
                assert segment.a.x == segment.b.x or segment.a.y == segment.b.y

    def test_each_route_ends_at_its_role_room(self) -> None:
        model = placed()
        ends = {r.kind: r.endpoint_room_id for r in model.routes}
        assert ends[RouteKind.INBOUND] == model.roles.material_reception
        assert ends[RouteKind.OUTBOUND] == model.roles.internal_dispatch

    def test_inbound_and_outbound_differ_only_by_endpoint_and_label(self) -> None:
        model = placed()
        labels = {r.label for r in model.routes}
        assert len(labels) == 2
        assert all("Truck route" in label for label in labels)


class TestShutters:
    def test_both_roles_carry_one(self) -> None:
        model = placed()
        shuttered = {p.room_id for p in model.buildings[0].placements if p.shutter is not None}
        assert shuttered == {model.roles.material_reception, model.roles.internal_dispatch}

    def test_reception_faces_left_and_dispatch_right(self) -> None:
        """First column faces the far-left wall, last column the far-right."""
        model = placed()
        by_room = {p.room_id: p for p in model.buildings[0].placements}
        assert by_room[model.roles.material_reception].shutter.elevation is Edge.LEFT
        assert by_room[model.roles.internal_dispatch].shutter.elevation is Edge.RIGHT

    def test_a_shutter_sits_outside_its_room_never_inside(self) -> None:
        model = placed()
        for placement in model.buildings[0].placements:
            if placement.shutter is None:
                continue
            glyph = placement.shutter.glyph
            assert not glyph.overlaps(placement.rect)

    def test_a_shutter_never_collides_with_its_room_door(self) -> None:
        model = placed()
        for placement in model.buildings[0].placements:
            if placement.shutter is None or placement.door is None:
                continue
            assert not placement.shutter.glyph.contains(placement.door.hinge)

    def test_a_mid_row_role_gets_no_shutter_and_says_why(self) -> None:
        """§7b forbids forcing a route through the rooms beside it."""
        centre = Placement(
            room_id="R-02",
            rect=Rect(u(300), u(200), u(200), u(150)),
            row=1,
            col=2,
            door=None,
        )
        neighbours = (
            Placement(
                room_id="R-01", rect=Rect(u(50), u(200), u(200), u(150)), row=1, col=1, door=None
            ),
            centre,
            Placement(
                room_id="R-03", rect=Rect(u(550), u(200), u(200), u(150)), row=1, col=3, door=None
            ),
        )
        config = load_config()
        strips = SiteBuilder.from_config(config).build(
            Rect(u(50), u(200), u(700), u(150)), above=u(50), below=u(400)
        )
        result = RouteBuilder.from_config(config).build(
            neighbours,
            RoleTags(material_reception="R-02", terminus="R-03", internal_dispatch="R-03"),
            strips,
            Rect(u(50), u(200), u(700), u(150)),
        )
        assert not [p for p in result.placements if p.room_id == "R-02" and p.shutter]
        assert any("mid-row" in n.text for n in result.notes)

    def test_an_undetected_role_produces_no_route_and_a_note(self) -> None:
        config = load_config()
        envelope = Rect(u(50), u(200), u(700), u(150))
        strips = SiteBuilder.from_config(config).build(envelope, above=u(50), below=u(400))
        result = RouteBuilder.from_config(config).build(
            (
                Placement(
                    room_id="R-01",
                    rect=Rect(u(50), u(200), u(200), u(150)),
                    row=1,
                    col=1,
                    door=None,
                ),
            ),
            RoleTags(),
            strips,
            envelope,
        )
        assert result.routes == ()
        assert len(result.notes) == 2


class TestHeightMode:
    def test_uniform_gives_every_card_one_height(self, cfg, scale) -> None:
        sizer = CellSizer.from_config(cfg, scale)
        wide = room("R-01", CNC)
        narrow = replace(wide, dims=replace(wide.dims, width=wide.dims.width * Decimal("0.4")))
        assert sizer.size(wide).height == sizer.size(narrow).height

    def test_width_stays_proportional_under_uniform(self, cfg, scale) -> None:
        """The axis a reader compares along a row keeps its meaning."""
        sizer = CellSizer.from_config(cfg, scale)
        big = room("R-01", CNC)
        small = replace(big, dims=replace(big.dims, length=big.dims.length * Decimal("0.5")))
        assert sizer.size(small).width < sizer.size(big).width

    def test_uniform_height_is_a_floor_not_a_cap(self) -> None:
        """§13a forbids capping the equipment block, so a full card still grows."""
        config = load_config()
        sizer = CellSizer.from_config(config, Scale(config.decimal("layout.units_per_metre")))
        bare = room("R-01", CNC)
        loaded = replace(bare, records=tuple(record(sid=f"EM-{i:04d}") for i in range(40)))
        assert sizer.size(loaded).height > sizer.size(bare).height
        assert sizer.size(loaded).height == sizer.content_height(40)

    def test_scaled_restores_the_literal_reading(self) -> None:
        config = load_config(set_overrides=["card.height_mode=scaled"])
        sizer = CellSizer.from_config(config, Scale(config.decimal("layout.units_per_metre")))
        tall = room("R-01", CNC)
        short = replace(tall, dims=replace(tall.dims, width=tall.dims.width * Decimal("0.6")))
        assert sizer.size(short).height < sizer.size(tall).height

    def test_the_mode_changes_the_sheet_but_not_the_rows(self) -> None:
        """Height mode is a vertical decision; it must not re-wrap anything."""
        uniform = placed()
        scaled = placed(set_overrides=["card.height_mode=scaled"])
        assert [r.room_ids for r in uniform.buildings[0].rows] == [
            r.room_ids for r in scaled.buildings[0].rows
        ]
        assert uniform.buildings[0].envelope.height < scaled.buildings[0].envelope.height
        assert uniform.buildings[0].envelope.width == scaled.buildings[0].envelope.width


class TestFlowOverlay:
    def test_both_traces_are_drawn(self) -> None:
        kinds = {leg.kind for leg in placed().flows}
        assert kinds == {FlowKind.MATERIAL, FlowKind.PERSONNEL}

    def test_material_follows_ascending_process_sequence(self) -> None:
        model = placed()
        legs = [f for f in model.flows if f.kind is FlowKind.MATERIAL]
        chain = [legs[0].from_room_id, *[f.to_room_id for f in legs]]
        seqs = [
            model.room(rid).lead_process_seq
            for rid in chain
            if model.room(rid).lead_process_seq is not None
        ]
        assert seqs == sorted(seqs)

    def test_material_runs_from_reception_to_dispatch(self) -> None:
        model = placed()
        legs = [f for f in model.flows if f.kind is FlowKind.MATERIAL]
        assert legs[0].from_room_id == model.roles.material_reception
        assert legs[-1].to_room_id == model.roles.internal_dispatch

    def test_personnel_goes_up_the_grades_and_back_down(self) -> None:
        """In through the change rooms ascending, out through the same descending."""
        model = placed()
        legs = [f for f in model.flows if f.kind is FlowKind.PERSONNEL]
        chain = [legs[0].from_room_id, *[f.to_room_id for f in legs]]
        changes = [rid for rid in chain if model.room(rid).kind is RoomKind.CHANGE]
        half = len(changes) // 2
        assert changes[:half] == list(reversed(changes[half:]))
        classes = [int(model.room(rid).zone_class) for rid in changes[:half]]
        assert classes == sorted(classes)

    def test_personnel_reaches_the_cleanest_room(self) -> None:
        model = placed()
        legs = [f for f in model.flows if f.kind is FlowKind.PERSONNEL]
        chain = {legs[0].from_room_id, *[f.to_room_id for f in legs]}
        cleanest = max(int(model.room(rid).zone_class) for rid in chain)
        assert cleanest == max(int(r.zone_class) for r in model.rooms)

    def test_personnel_starts_at_reception(self) -> None:
        model = placed()
        legs = [f for f in model.flows if f.kind is FlowKind.PERSONNEL]
        assert legs[0].from_room_id == model.roles.material_reception

    def test_no_leg_crosses_a_card_or_a_site_box(self) -> None:
        model = placed()
        obstacles = tuple(p.rect for p in model.buildings[0].placements) + tuple(
            e.rect for e in model.site
        )
        for leg in model.flows:
            assert not leg.polyline.enters_any(obstacles)

    def test_no_leg_runs_diagonally(self) -> None:
        """A diagonal is precisely what the side-margin transit rule forbids."""
        for leg in placed().flows:
            for segment in leg.polyline.segments():
                assert segment.a.x == segment.b.x or segment.a.y == segment.b.y

    def test_every_leg_has_distinct_ends(self) -> None:
        """Both points are rendered, and a reader must be able to tell them apart."""
        for leg in placed().flows:
            assert leg.exit_point != leg.entry_point

    def test_legs_are_discrete_not_one_polyline(self) -> None:
        """Each leg is its own arrow; a single path would answer no question."""
        model = placed()
        material = [f for f in model.flows if f.kind is FlowKind.MATERIAL]
        assert len(material) > 1
        assert [f.ordinal for f in material] == list(range(1, len(material) + 1))

    def test_the_offset_is_taken_from_the_corridor_centreline(self, cfg) -> None:
        """The spec's own anti-bug clause: measuring from the door's edge would
        push the line into the room on every second row, since half the doors
        face up and half face down."""
        model = placed()
        offset = cfg.decimal("layout.flow_offset_from_centreline")
        bands = {c.number: c for c in model.buildings[0].corridors}
        by_room = {p.room_id: p for p in model.buildings[0].placements}
        checked = 0
        for leg in model.flows:
            door = by_room[leg.from_room_id].door
            assert door is not None and door.corridor is not None
            centre = bands[door.corridor].band.centre.y.value
            sign = -1 if leg.kind is FlowKind.MATERIAL else 1
            # The second vertex is where the leg meets its corridor lane.
            assert leg.polyline.points[1].y.value == centre + sign * offset
            checked += 1
        assert checked == len(model.flows)

    def test_a_cross_row_leg_transits_outside_the_envelope(self) -> None:
        """The only permitted route between corridors on different rows."""
        model = placed()
        right = model.buildings[0].envelope.right.value
        bands = {c.number: c for c in model.buildings[0].corridors}
        by_room = {p.room_id: p for p in model.buildings[0].placements}
        crossing = [
            leg
            for leg in model.flows
            if by_room[leg.from_room_id].door.corridor != by_room[leg.to_room_id].door.corridor
        ]
        assert crossing
        for leg in crossing:
            assert max(p.x.value for p in leg.polyline.points) > right
        assert bands

    def test_a_same_corridor_leg_stays_inside(self) -> None:
        model = placed()
        right = model.buildings[0].envelope.right.value
        by_room = {p.room_id: p for p in model.buildings[0].placements}
        inside = [
            leg
            for leg in model.flows
            if by_room[leg.from_room_id].door.corridor == by_room[leg.to_room_id].door.corridor
        ]
        assert inside
        for leg in inside:
            assert max(p.x.value for p in leg.polyline.points) <= right

    def test_a_facility_with_no_change_rooms_draws_no_personnel_trace(self) -> None:
        model = placed(set_overrides=["change_rooms.enabled=false"])
        assert not [f for f in model.flows if f.kind is FlowKind.PERSONNEL]
        assert any("no gowning transition" in n.text for n in model.open_items)
