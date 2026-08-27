"""Packing, corridors, doors and renumbering.

Layout is where a plausible implementation produces a *wrong drawing* rather
than an error, so these tests are mostly about position: which row a card lands
in, which edge its door is on, and whether the id it ends up with is the one the
sheet reads in.
"""

from __future__ import annotations

import random
import time
from dataclasses import replace
from decimal import Decimal
from itertools import combinations, pairwise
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
from pharma_layout.layout.spatial import RectIndex, overlapping
from pharma_layout.layout.zones import RunSizer
from pharma_layout.model.dim import Dim
from pharma_layout.model.entities import DEDICATION_SEPARATOR, Placement, RoleTags
from pharma_layout.model.enums import (
    Confidence,
    Edge,
    FlowKind,
    RoomKind,
    RouteKind,
    SiteSlot,
    ZoneClass,
)
from pharma_layout.model.geometry import Point, Polyline, Rect, u
from pharma_layout.model.units import Metres, Scale, Units
from pharma_layout.pipeline import RunContext, extract, normalize
from tests.conftest import write_matrix
from tests.helpers import record, room

CNC = ZoneClass.UNCLASSIFIED_CNC

#: No Equipment Register dimensions. The sizer takes the map rather than
#: defaulting it, so a caller cannot measure against one set of strings while
#: the renderer draws another; an empty map here says these tests are about the
#: bands, not about what the detail lines say.
NO_DIMS: dict[str, str] = {}


def _distinct_items(count: int) -> tuple:
    """``count`` register rows the detail block will draw as ``count`` lines.

    Each carries a different equipment name. Rows identical in name and
    dimensions now collapse to one line -- a shared room lists one row per
    product and the card should say "one machine, these products" -- so a block
    built from repeats of a single record is one line however many rows go in,
    and a test asserting the card grows with it would be asserting nothing.
    """
    return tuple(
        record(sid=f"EM-{i:04d}", equipment_name=f"Machine {i:02d}") for i in range(count)
    )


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
def real_model(real: Path, tmp_path_factory):
    """The supplied workbook, placed."""
    config = load_config()
    ctx = RunContext.build(config, tmp_path_factory.mktemp("real"))
    records = normalize(extract(real, ctx), ctx)
    derived = build_facility(records, config, input_digest="t")
    return build_layout(derived, config, ctx.scale).model


def cell(room_id: str, width: int, *, zone: str = "Warehouse", height: int = 130) -> Cell:
    """A cell whose reserve is its rectangle: these tests are about packing.

    The two are separate in the model because §16a makes them separate -- the
    rectangle is physical and the reserve is device space -- but a test about
    row wrapping or pinning has nothing to say about annotation bands, and
    giving it a reserve larger than the card would only make its arithmetic
    harder to read.
    """
    return Cell(
        room=room(room_id, CNC, zone=zone),
        width=u(width),
        height=u(height),
        reserve_width=u(width),
        reserve_height=u(height),
    )


class TestCellSizing:
    def test_a_card_is_proportional_to_its_room(self, cfg, scale) -> None:
        sizer = CellSizer.from_config(cfg, scale)
        small = sizer.size(room("R-01", CNC), NO_DIMS)
        assert small.width.value == room("R-01", CNC).dims.length.to_units(scale).value

    def test_the_floor_reserves_space_and_never_widens_the_card(self, cfg, scale) -> None:
        """The legibility floor moved off the rectangle and onto the reserve.

        It was `max(length x scale, min_width)`, which is a second scale on a
        physical object and §16a forbids it by name. A card that is not its
        room's width is not a drawing of that room, however legible.

        The floor still exists, because the reason for it does: an exceptional
        room drawn at four units wide is a sliver nobody can read. It now
        reserves the space rather than filling it, so the slot is legible and
        the rectangle inside it stays true.
        """
        sizer = CellSizer.from_config(cfg, scale)
        tiny = room("R-01", CNC)
        tiny = replace(tiny, dims=replace(tiny.dims, length=tiny.dims.length * Decimal("0.1")))
        cell = sizer.size(tiny, NO_DIMS)
        assert cell.width == tiny.dims.length.to_units(scale)
        assert cell.width < sizer.min_width, "the fixture must be below the floor"
        assert cell.reserve_width == sizer.min_width

    def test_a_dedicated_room_names_the_product_it_serves(self, cfg, scale) -> None:
        """The chip's whole purpose, and the case §12 actually describes."""
        sizer = CellSizer.from_config(cfg, scale)
        one = room("R-01", CNC)
        one = replace(one, key=replace(one.key, dedication_token="Artesunate 110 mg/vial"))
        lines = sizer.dedication_lines(one, sizer.width_of(one))
        assert " ".join(lines) == "for Artesunate 110 mg/vial"

    def test_a_room_dedicated_to_a_group_counts_rather_than_lists(self, cfg, scale) -> None:
        """A room is dedicated to a compatibility group, not always to one product.

        Where five of fifty products match a §12c segregation stem the other
        forty-five share one room, and naming all forty-five ran to eighty-two
        lines -- six times the card's own height. The key still holds every
        member, because it is an identity; the card states the size.
        """
        sizer = CellSizer.from_config(cfg, scale)
        members = [f"Drug {chr(65 + i)} injection 10 mg/mL" for i in range(45)]
        many = room("R-01", CNC)
        many = replace(
            many, key=replace(many.key, dedication_token=DEDICATION_SEPARATOR.join(members))
        )
        lines = sizer.dedication_lines(many, sizer.width_of(many))
        assert len(lines) <= 3, lines
        assert "44 more products" in " ".join(lines)
        # The leading member is kept: a product is in exactly one group, so it
        # tells two equally-sized rooms apart where a bare count would not.
        assert members[0] in " ".join(lines)

    def test_the_group_chip_stays_shorter_than_the_list_it_replaces(self, cfg, scale) -> None:
        """And it is not vacuous: listing them really was the taller option."""
        sizer = CellSizer.from_config(cfg, scale)
        members = [f"Drug {chr(65 + i)} injection 10 mg/mL" for i in range(45)]
        base = room("R-01", CNC)
        summarised = replace(
            base, key=replace(base.key, dedication_token=DEDICATION_SEPARATOR.join(members))
        )
        listed = replace(base, key=replace(base.key, dedication_token=" ".join(members)))
        assert len(sizer.dedication_lines(summarised, sizer.width_of(base))) < len(
            sizer.dedication_lines(listed, sizer.width_of(base))
        )

    def test_the_equipment_block_grows_the_reserve_and_never_the_card(self, scale) -> None:
        """§13a's growth moved off the rectangle too, for the same reason.

        The card used to grow downward to hold its own detail block. §16a: an
        annotation band "does not reduce the drawing area available to equipment
        or create a nested coordinate space" -- content is presentation and may
        not size a physical object. So thirty items and none give one rectangle,
        and the difference falls on the reserve, where the row planner sees it.

        Both axes are checked. Width never moved, and this is what proves the
        height stopped moving with it rather than the assertion being dropped.
        """
        config = load_config(set_overrides=["card.equipment_block=on_card"])
        sizer = CellSizer.from_config(config, scale)
        bare = room("R-01", CNC)
        loaded = replace(bare, records=_distinct_items(30))
        assert sizer.size(loaded, NO_DIMS).height == sizer.size(bare, NO_DIMS).height
        assert sizer.size(loaded, NO_DIMS).width == sizer.size(bare, NO_DIMS).width
        assert sizer.size(loaded, NO_DIMS).reserve_height > sizer.size(bare, NO_DIMS).reserve_height

    def test_the_schedule_takes_the_card_back_to_one_line(self, scale) -> None:
        """A room with forty items and one with none get the same card.

        The detail block is in the Equipment Schedule, so what the card carries
        is a count and a pointer -- one line either way. This is what buys the
        space the room's own identity and its pictogram were being squeezed out
        of.
        """
        config = load_config(set_overrides=["card.equipment_block=schedule"])
        sizer = CellSizer.from_config(config, scale)
        bare = room("R-01", CNC)
        loaded = replace(bare, records=_distinct_items(40))
        assert sizer.size(loaded, NO_DIMS).height == sizer.size(bare, NO_DIMS).height
        assert not sizer.bands(loaded, sizer.width_of(loaded), NO_DIMS).items
        # ...and it still says how many, so an empty room is not mistaken for a
        # room whose contents moved.
        assert "40" in sizer.summary_of(loaded)
        assert "Schedule" not in sizer.summary_of(bare)

    def test_the_content_formula_is_summed_from_the_bands(self, scale) -> None:
        """Every band the card draws, and one line per item on top of them.

        The header used to be a single measured constant, which meant a change
        to a type size moved what the renderer drew without moving what layout
        reserved. It is summed from the type scale now, so this states the sum
        rather than restating a number.
        """
        config = load_config(
            set_overrides=[
                "card.detail_level=rich",
                "card.equipment_block=on_card",
                "conformance.C8_zone_label_placement=card",
            ]
        )
        sizer = CellSizer.from_config(config, scale)
        bare = room("R-01", CNC, name="Short")
        width = sizer.width_of(bare)
        bands = sizer.bands(bare, width, NO_DIMS)

        header = (
            sizer.pad
            + sizer.pill_height(sizer.tag_size)
            + sizer.gap
            + sizer.line_box(sizer.zone_size) * len(bands.zone_lines)
            + sizer.line_box(sizer.name_size) * len(bands.name_lines)
            + sizer.rule_gap * 2
        )
        assert bands.zone_lines and bands.name_lines
        assert not bands.badge_on_own_line
        assert sizer.content_height(bare, width, NO_DIMS) == header + sizer.footer + sizer.pad

        loaded = replace(bare, records=_distinct_items(4))
        items = sizer.bands(loaded, width, NO_DIMS).items
        assert len(items) == 4
        assert sizer.content_height(loaded, width, NO_DIMS) == sizer.content_height(
            bare, width, NO_DIMS
        ) + sizer.line_height * sum(item.count for item in items)

    def test_the_rich_card_reserves_a_line_for_the_door_dimension(self, scale) -> None:
        """The door line is the rich card's alone, and it is reserved so the
        painter that draws it can never overrun the footer below."""
        sizer = CellSizer.from_config(load_config(set_overrides=["card.detail_level=rich"]), scale)
        door = Dim(Metres(Decimal("3.1")), Metres(Decimal("2.4")))
        with_door = room("R-01", CNC, door=door)
        without = room("R-01", CNC)
        reserved = sizer.content_height(with_door, sizer.width_of(with_door), NO_DIMS)
        bare = sizer.content_height(without, sizer.width_of(without), NO_DIMS)
        assert reserved - bare == sizer.line_height

    def test_the_spec_card_reserves_no_door_line(self, cfg, scale) -> None:
        """The four-field spec card leaves the door to the register, so a door
        on the room changes nothing about its footprint."""
        sizer = CellSizer.from_config(cfg, scale)
        door = Dim(Metres(Decimal("3.1")), Metres(Decimal("2.4")))
        with_door = room("R-01", CNC, door=door)
        without = room("R-01", CNC)
        assert sizer.content_height(
            with_door, sizer.width_of(with_door), NO_DIMS
        ) == sizer.content_height(without, sizer.width_of(without), NO_DIMS)

    def test_the_zone_line_is_never_abbreviated_to_a_code(self, scale) -> None:
        """The defect this replaced: `SD` where `SAMPLING / DISPENSING` belongs.

        The zone used to share the topline with the room tag, the Zone Class
        badge and the pressure pair, and lost -- degrading first to a two-letter
        code and then to nothing. Under `card` placement it has a band of its
        own, so the only question left is how many lines it takes.
        """
        config = load_config(
            set_overrides=["card.detail_level=rich", "conformance.C8_zone_label_placement=card"]
        )
        sizer = CellSizer.from_config(config, scale)
        wide = room("R-01", CNC, zone="Sampling & Dispensing")
        for width in (sizer.min_width, sizer.min_width * 3):
            lines = sizer.zone_lines(wide, width)
            joined = " ".join(lines)
            assert joined == sizer.zone_label(wide)
            assert joined == "SAMPLING / DISPENSING"

    def test_the_run_header_takes_the_zone_off_the_card_without_losing_it(self, cfg, scale) -> None:
        """Under `run_header` the card is silent and the header speaks, in full.

        The two halves are one setting, so there is no combination that leaves
        the zone unstated -- which is the only way moving it off the card is a
        saving rather than a deletion.
        """
        sizer = CellSizer.from_config(cfg, scale)
        wide = room("R-01", CNC, zone="Sampling & Dispensing")
        assert sizer.zone_lines(wide, sizer.min_width) == ()

        runs = RunSizer.from_config(cfg)
        for width in (sizer.min_width, sizer.min_width * 3):
            header = runs.header("Sampling & Dispensing", 2, width)
            assert " ".join(header.label_lines) == "SAMPLING / DISPENSING"

    def test_a_narrow_run_wraps_its_label_and_deepens_rather_than_shortening_it(self, cfg) -> None:
        """The widest label is wider than the narrowest run; nothing is cut.

        The stage note is what gives way, because the Legend carries the whole
        sequence in full and the zone name is the field the spec asks for.
        """
        runs = RunSizer.from_config(cfg)
        longest = "Finished Goods & Dispatch"
        narrow = runs.header(longest, 8, Units(Decimal(190)))
        wide = runs.header(longest, 8, Units(Decimal(900)))

        assert " ".join(narrow.label_lines) == runs.label_of(longest)
        assert len(narrow.label_lines) > len(wide.label_lines)
        assert narrow.depth.value > wide.depth.value
        assert narrow.ordinal_text == ""
        assert wide.ordinal_text == "STAGE 8 OF 10"

    def test_a_badge_that_cannot_share_the_row_takes_its_own_line(self, cfg, scale) -> None:
        """No text is lost when the identity row overflows; the card grows."""
        sizer = CellSizer.from_config(cfg, scale)
        subject = room("B12-AS-001", CNC)
        assert sizer.bands(subject, sizer.min_width, NO_DIMS).badge_on_own_line
        assert not sizer.bands(subject, sizer.min_width * 3, NO_DIMS).badge_on_own_line
        assert (
            sizer.content_height(subject, sizer.min_width, NO_DIMS)
            > sizer.content_height(subject, sizer.min_width * 3, NO_DIMS) - sizer.line_height
        )

    def test_a_wrapped_name_adds_height_rather_than_being_cut(self, cfg, scale) -> None:
        """The defect this replaced: two rooms differing only in their closing
        words rendered as the same truncated string."""
        sizer = CellSizer.from_config(cfg, scale)
        short = room("R-01", CNC, name="Bulk Hold")
        long = room("R-02", CNC, name="Change Room (Unclassified / CNC to Grade B)")
        # The narrowest card the floor permits, which is where a long name has
        # to wrap rather than shorten.
        width = sizer.min_width
        assert len(sizer.name_lines(long, width)) > len(sizer.name_lines(short, width))
        assert sizer.content_height(long, width, NO_DIMS) > sizer.content_height(
            short, width, NO_DIMS
        )
        assert "".join(sizer.name_lines(long, width)).replace(" ", "") == long.name.replace(" ", "")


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

    def _cell(self, room_id: str, door_m: str) -> Cell:
        door = Dim(Metres(Decimal(door_m)), Metres(Decimal("2.4")))
        return Cell(room(room_id, CNC, door=door), u(2000), u(200), u(2000), u(200))

    def test_an_opening_is_its_approved_width_and_nothing_else(self, cfg, scale) -> None:
        """§16a lists doors among the objects the one transform governs.

        Asserted on the opening rather than the arc, because the opening is the
        physical object and the arc is the convention drawn over it. The two
        were one number while the opening was clamped, and the clamp is what
        made 29 of 43 doors on the tracked matrix narrower than their labels.
        """
        builder = GridBuilder.from_config(cfg, scale)
        roomy = Rect(u(0), u(0), u(2000), u(200))
        wide = builder._door(self._cell("R-01", "3.0"), roomy, Edge.TOP, 1)
        narrow = builder._door(self._cell("R-02", "1.0"), roomy, Edge.TOP, 1)
        assert wide.leaf_end.x - wide.hinge.x == Metres(Decimal("3.0")).to_units(scale)
        assert narrow.leaf_end.x - narrow.hinge.x == Metres(Decimal("1.0")).to_units(scale)

    def test_the_swing_is_bounded_and_the_opening_is_not(self, cfg, scale) -> None:
        """The clamp moved off the physical half and onto the presentation half.

        An arc that sweeps out through the back wall of a shallow room states
        nothing true either, so the swing keeps a bound -- half the room's depth.
        The opening keeps none: this door is 6.0 m in a 200-unit room and is
        drawn at 6.0 m, overhanging its own wall, because §16a's rule for a body
        that does not fit is that the defect "is never resolved by scaling,
        cropping, moving or omitting" and a silently narrowed door is all four.
        No tracked input produces one; this is the synthetic case that says what
        would happen if one did.
        """
        builder = GridBuilder.from_config(cfg, scale)
        tight = Rect(u(0), u(0), u(200), u(200))
        boxed = Cell(
            room("R-03", CNC, door=Dim(Metres(Decimal("6.0")), Metres(Decimal("2.4")))),
            u(200),
            u(200),
            u(200),
            u(200),
        )
        door = builder._door(boxed, tight, Edge.TOP, 1)
        assert door.leaf_end.x - door.hinge.x == Metres(Decimal("6.0")).to_units(scale)
        assert door.hinge.x == tight.x, "hung at the corner rather than off the wall"
        assert door.arc_radius == tight.height.value * Decimal("0.5")

    def test_the_fixed_leaf_returns_when_proportional_is_off(self, scale) -> None:
        """Off restores one schematic width for every door, from layout.door_leaf_m."""
        builder = GridBuilder.from_config(
            load_config(set_overrides=["doors.proportional_leaf=false"]), scale
        )
        roomy = Rect(u(0), u(0), u(2000), u(200))
        door = builder._door(self._cell("R-01", "3.0"), roomy, Edge.TOP, 1)
        assert door.arc_radius == builder.door_leaf.value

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
        """SPEC-v2 §8f: ids follow the fill order, top to bottom by Room Row and
        within a row the direction it was actually filled.

        Under straight fill this is a (y, x) sort; under serpentine an even row's
        ids descend in x. Either way the reading order is the flattened rows.
        """
        model = placed()
        b = model.buildings[0]
        reading = [rid for row in b.rows for rid in row.room_ids]
        # Transitions carry their own sequence, so the reading order is two
        # interleaved runs rather than one. Each is still contiguous and in
        # order, which is the guarantee -- an id says where a thing sits.
        rooms = [r for r in reading if r.startswith("R-")]
        crossings = [r for r in reading if r.startswith("T-")]
        assert rooms == [f"R-{i:02d}" for i in range(1, len(rooms) + 1)]
        assert crossings == [f"T-{i:03d}" for i in range(1, len(crossings) + 1)]
        assert len(rooms) + len(crossings) == len(reading)

    def test_consecutive_ids_are_physical_neighbours(self) -> None:
        """The §8b guarantee serpentine exists for: R-k and R-(k+1) are adjacent.

        Across a row boundary the last room of one row sits directly above or
        below the first of the next, so no consecutive pair jumps corner to
        corner across the sheet.
        """
        model = placed(**{"set_overrides": ["layout.serpentine_fill=true"]})
        b = model.buildings[0]
        place = {p.room_id: p.rect for p in b.placements}
        for a, c in zip(b.rows, b.rows[1:], strict=False):
            last_a, first_c = a.room_ids[-1], c.room_ids[0]
            dx = abs(place[last_a].x.value - place[first_c].x.value)
            assert dx < place[last_a].width.value + 60, (
                f"{last_a}->{first_c} is a diagonal jump of {dx} units"
            )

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
    def test_a_small_facility_is_one_floor_plan(self, cfg) -> None:
        """One *geometry* sheet. §16n's panels are appended beside it whatever
        the facility's size -- their trigger is whether the master plan can be
        audited at the legibility floor, not how many rooms it has."""
        from pharma_layout.layout.sheets import KIND_PANEL  # noqa: PLC0415

        rooms = tuple(room(f"R-{i:02d}", CNC) for i in range(10))
        planned = SheetPlanner.from_config(cfg).plan(rooms)
        assert len([p for p in planned if p.kind != KIND_PANEL]) == 1

    def test_crossing_the_threshold_produces_a_sheet_set(self, cfg) -> None:
        """Campus, one floor plan per building, §16n's panels, then the index.

        Counted by structure rather than by a total: the panel set is a
        publication decision that has already changed once, and a magic number
        here would have to be edited every time it changes again -- which turns
        a deliberate addition into a test failure that says nothing.
        """
        from pharma_layout.layout.sheets import KIND_PANEL  # noqa: PLC0415
        from pharma_layout.model.panels import PANELS  # noqa: PLC0415

        rooms = tuple(room(f"R-{i:03d}", CNC) for i in range(61))
        sheets = SheetPlanner.from_config(cfg).plan(rooms)
        kinds = [s.kind for s in sheets]
        assert kinds[0] == KIND_CAMPUS
        assert kinds[-1] == KIND_LEGEND_INDEX
        assert kinds.count(KIND_PANEL) == len(PANELS)
        assert len(sheets) == 2 + 1 + len(PANELS)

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

    def test_the_calibration_facility_has_the_shape_it_is_pinned_to(self, real_model) -> None:
        """A pinned count, against a workbook the repository actually holds.

        The point of the number is that it moves when the engines change. It
        could not do that while the workbook lived outside the repo -- the test
        skipped instead.
        """
        assert len(real_model.rooms) == 31
        assert real_model.numbering_scheme == "flat"
        # One *geometry* sheet; §16n's panels are appended beside it.
        from pharma_layout.layout.sheets import KIND_PANEL  # noqa: PLC0415

        assert len([p for p in real_model.sheets if p.kind != KIND_PANEL]) == 1
        assert sum(1 for r in real_model.rooms if len(r.drugs) > 1) == 16, (
            "the two products must share, or the sweep stops exercising sharing"
        )

    def test_placing_twice_gives_the_same_geometry(self) -> None:
        path = Path(__file__).parent / "fixtures" / "calibration.xlsx"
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
            reserve_width=u(200),
            reserve_height=u(130),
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

    def test_the_resolved_sequence_keeps_its_left_to_right_order(self, cfg) -> None:
        """Entry, road, then the interfaces -- the order a vehicle meets them.

        The row used to be `site.context_strip` verbatim. §8n resolves it from
        the facility's own logistics role tags now, so what is asserted is the
        order rather than the list: two runs over one facility must draw the
        same row in the same order.
        """
        from pharma_layout.derive.sitecontext import resolve_site_context  # noqa: PLC0415

        model = placed()
        context = [e for e in model.site if e.slot is SiteSlot.CONTEXT_STRIP]
        resolved = resolve_site_context(model.roles, cfg)
        assert [e.name for e in context] == [e.name for e in resolved]
        assert [e.rect.x.value for e in context] == sorted(e.rect.x.value for e in context)

    def test_a_site_box_says_whether_it_was_resolved_or_defaulted(self, cfg) -> None:
        """The tag is the only thing telling a reviewer which of the two it is.

        This fixture is the honest case for both answers: its role tags resolve,
        so the context strip is DERIVED, and its records carry no utility text,
        so the utility row falls back to the configured list and stays ASSUMED.
        A blanket assertion either way would have been wrong about one of them.
        """
        from pharma_layout.derive.sitecontext import resolve_site_context  # noqa: PLC0415
        from pharma_layout.derive.utilities import resolve_utilities  # noqa: PLC0415

        model = placed()
        expected = {
            SiteSlot.CONTEXT_STRIP: bool(resolve_site_context(model.roles, cfg)),
            SiteSlot.UTILITY_ROW: bool(resolve_utilities(model.rooms, cfg).elements),
        }
        assert model.site
        for element in model.site:
            want = Confidence.DERIVED if expected[element.slot] else Confidence.ASSUMED
            assert element.confidence is want, element.name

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

    def test_each_role_faces_the_wall_it_physically_borders(self) -> None:
        """SPEC-v2 §9: the shutter is on the room's actual row-extremity edge.

        Reception is Row 1's first column, always the far left. Dispatch is the
        last room of its row and borders whichever side the serpentine fill
        direction leaves it on -- left on an even row, right on an odd one -- so
        its side is asserted against its own physical position, not fixed.
        """
        model = placed()
        b = model.buildings[0]
        by_room = {p.room_id: p for p in b.placements}
        assert by_room[model.roles.material_reception].shutter.elevation is Edge.LEFT
        dispatch = by_room[model.roles.internal_dispatch]
        row_xs = [p.rect.x.value for p in b.placements if p.row == dispatch.row]
        expected = Edge.LEFT if dispatch.rect.x.value == min(row_xs) else Edge.RIGHT
        assert dispatch.shutter.elevation is expected
        assert dispatch.rect.x.value in (min(row_xs), max(row_xs)), "dispatch is not at a row end"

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
    def test_uniform_gives_one_reserve_and_never_one_card(self, cfg, scale) -> None:
        """The mode governs the reserve now. The card is its room, always.

        It used to give every card one height, and that is exactly §16a's
        degenerate-uniformity failure: two rooms of different depth drawn at one
        depth, each individually plausible. Seventy-five such pairs were on the
        tracked facility and nothing could see them, because uniformity is
        invisible precisely when it is complete.

        What the setting bought -- an even row pitch -- is a device-space
        concern, so it moved there and kept its name.
        """
        sizer = CellSizer.from_config(cfg, scale)
        wide = room("R-01", CNC)
        narrow = replace(wide, dims=replace(wide.dims, width=wide.dims.width * Decimal("0.4")))
        assert sizer.size(wide, NO_DIMS).height != sizer.size(narrow, NO_DIMS).height
        floor = Units(cfg.decimal("card.uniform_height_units"))
        assert sizer.size(wide, NO_DIMS).reserve_height >= floor
        assert sizer.size(narrow, NO_DIMS).reserve_height >= floor

    def test_width_stays_proportional_under_uniform(self, cfg, scale) -> None:
        """The axis a reader compares along a row keeps its meaning."""
        sizer = CellSizer.from_config(cfg, scale)
        big = room("R-01", CNC)
        small = replace(big, dims=replace(big.dims, length=big.dims.length * Decimal("0.5")))
        assert sizer.size(small, NO_DIMS).width < sizer.size(big, NO_DIMS).width

    def test_uniform_height_is_a_floor_not_a_cap(self) -> None:
        """§13a forbids capping the equipment block, so a full card still grows.

        On the reserve, which is where growth lives now. §13a's rule is about
        what the drawing shows -- no `+N more`, nothing dropped -- and that is
        satisfied by reserving the room for all forty lines. What it never
        required was that the room's own rectangle grow to hold them, and §16a
        forbids that reading directly.
        """
        config = load_config(set_overrides=["card.equipment_block=on_card"])
        sizer = CellSizer.from_config(config, Scale(config.decimal("layout.units_per_metre")))
        bare = room("R-01", CNC)
        loaded = replace(bare, records=_distinct_items(40))
        assert sizer.size(loaded, NO_DIMS).reserve_height > sizer.size(bare, NO_DIMS).reserve_height
        assert sizer.size(loaded, NO_DIMS).reserve_height == sizer.content_height(
            loaded, sizer.width_of(loaded), NO_DIMS
        )
        assert sizer.size(loaded, NO_DIMS).height == sizer.size(bare, NO_DIMS).height

    def test_scaled_restores_the_literal_reading(self) -> None:
        config = load_config(set_overrides=["card.height_mode=scaled"])
        sizer = CellSizer.from_config(config, Scale(config.decimal("layout.units_per_metre")))
        tall = room("R-01", CNC)
        short = replace(tall, dims=replace(tall.dims, width=tall.dims.width * Decimal("0.6")))
        assert sizer.size(short, NO_DIMS).height < sizer.size(tall, NO_DIMS).height

    def test_the_mode_moves_no_card_and_re_wraps_no_row(self) -> None:
        """Height mode is a reserve decision, and reaches nothing physical.

        It used to change the sheet's height, because it changed every card's.
        Now it can only raise a reserve that is already below the uniform value,
        and on this facility it binds eleven of forty-three cells without
        changing any row's depth -- every one of them sits in a row whose
        deepest cell reserves more.

        The measured equality is the assertion, not an incidental. If a change
        makes the mode move the envelope again, that is worth stopping on: the
        only way it can is by reaching something physical, which is the thing
        §16a forbids.
        """
        uniform = placed()
        scaled = placed(set_overrides=["card.height_mode=scaled"])
        assert [r.room_ids for r in uniform.buildings[0].rows] == [
            r.room_ids for r in scaled.buildings[0].rows
        ]
        assert uniform.buildings[0].envelope == scaled.buildings[0].envelope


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

    def test_personnel_traces_the_same_path_as_material(self) -> None:
        """SPEC-v2 §11: personnel follows the same reading-order sequence as
        material, reception to dispatch, not an isolated change-room circuit."""
        model = placed()

        def chain(kind):
            legs = [f for f in model.flows if f.kind is kind]
            return [legs[0].from_room_id, *[f.to_room_id for f in legs]]

        assert chain(FlowKind.PERSONNEL) == chain(FlowKind.MATERIAL)

    def test_spec_v1_personnel_still_walks_the_change_rooms_up_and_down(self) -> None:
        """The old circuit, selectable: in ascending, out descending."""
        model = placed(set_overrides=["layout.flow_model=spec_v1"])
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

    def test_personnel_is_drawn_even_with_no_change_rooms(self) -> None:
        """SPEC-v2 §11: personnel traces the whole sequence, so it does not
        depend on a change room existing -- the SPEC-v1 defect where a facility
        with no grade boundary drew no personnel trace at all."""
        model = placed(set_overrides=["change_rooms.enabled=false"])
        assert [f for f in model.flows if f.kind is FlowKind.PERSONNEL]

    def test_spec_v1_draws_no_personnel_trace_without_change_rooms(self) -> None:
        """The old behaviour, selectable: no change rooms, no personnel circuit."""
        model = placed(
            set_overrides=["layout.flow_model=spec_v1", "change_rooms.enabled=false"]
        )
        assert not [f for f in model.flows if f.kind is FlowKind.PERSONNEL]
        assert any("no gowning transition" in n.text for n in model.open_items)


class TestPinnedPairGeometry:
    """Pinning overrides position, never geometry.

    This is the one path where an over-wide card would go unnoticed: the pair
    lands on a row of its own, so there is nothing beside it for the overlap
    gate to catch it against.
    """

    def test_a_pinned_card_wider_than_the_row_is_refused(self, cfg) -> None:
        planner = RowPlanner.from_config(cfg)
        with pytest.raises(LayoutError) as exc:
            planner.plan(
                (cell("R-01", 4000), cell("R-02", 200)),
                RoleTags(terminus="R-01", internal_dispatch="R-02"),
            )
        assert exc.value.code == "E-LAY-001"

    def test_a_pair_that_cannot_share_a_row_is_refused(self, cfg) -> None:
        """§10 keeps them adjacent and §7d ends the row after them; if they do
        not fit together, no arrangement satisfies both."""
        planner = RowPlanner.from_config(cfg)
        with pytest.raises(LayoutError) as exc:
            planner.plan(
                (cell("R-01", 200), cell("R-02", 1200), cell("R-03", 1200)),
                RoleTags(terminus="R-02", internal_dispatch="R-03"),
            )
        assert exc.value.code == "E-LAY-006"
        assert "layout.usable_row_width_units" in (exc.value.remediation or "")

    def test_a_pair_that_does_fit_is_placed(self, cfg) -> None:
        planner = RowPlanner.from_config(cfg)
        rows = planner.plan(
            (cell("R-01", 200), cell("R-02", 700), cell("R-03", 700)),
            RoleTags(terminus="R-02", internal_dispatch="R-03"),
        )
        # All three fit, so the pair simply ends the row it was already in.
        assert [c.room_id for c in rows[-1].cells][-2:] == ["R-02", "R-03"]
        assert rows[-1].terminated_by == "forced_after_internal_dispatch"

    def test_no_row_ever_exceeds_the_usable_width(self, cfg) -> None:
        gap = GapRule.from_config(cfg)
        limit = cfg.decimal("layout.usable_row_width_units")
        model = placed()
        by_row: dict[int, list] = {}
        for p in model.buildings[0].placements:
            by_row.setdefault(p.row, []).append(p)
        for ps in by_row.values():
            span = max(p.rect.right.value for p in ps) - min(p.rect.x.value for p in ps)
            assert span <= limit
        assert gap


class TestNothingSharesSpace:
    """Overlap checks the packing does not perform, run against the finished model."""

    def test_no_card_sits_on_a_corridor_band(self) -> None:
        model = placed()
        bands = [c.band for c in model.buildings[0].corridors]
        for p in model.buildings[0].placements:
            assert not any(p.rect.overlaps(b) for b in bands)

    def test_no_card_sits_on_a_site_box(self) -> None:
        model = placed()
        boxes = [e.rect for e in model.site]
        for p in model.buildings[0].placements:
            assert not any(p.rect.overlaps(b) for b in boxes)

    def test_no_shutter_sits_on_any_card(self) -> None:
        """Not just its own room's -- a shutter projects into the margin, and a
        neighbouring row's card must not be there."""
        model = placed()
        cards = [p.rect for p in model.buildings[0].placements]
        for p in model.buildings[0].placements:
            if p.shutter is not None:
                assert not any(p.shutter.glyph.overlaps(c) for c in cards)

    def test_a_truck_route_never_enters_a_corridor(self) -> None:
        """§7b: the perimeter only, never through interior circulation."""
        model = placed()
        bands = tuple(c.band for c in model.buildings[0].corridors)
        for route in model.routes:
            assert not route.polyline.enters_any(bands)

    def test_the_three_line_conventions_keep_separate_lanes(self) -> None:
        """Boundary, truck routes and flow transits all run the outer margin.

        At the stroke widths in use, two lanes closer than about eight units
        read as one line -- which defeats the point of giving each convention
        its own colour.
        """
        model = placed()
        envelope = model.buildings[0].envelope
        lanes: dict[str, set] = {}
        for route in model.routes:
            for point in route.polyline.points:
                if point.x.value > envelope.right.value:
                    lanes.setdefault("truck", set()).add(point.x.value)
        for leg in model.flows:
            for point in leg.polyline.points:
                if point.x.value > envelope.right.value:
                    lanes.setdefault(leg.kind.value, set()).add(point.x.value)

        values = sorted((x, name) for name, xs in lanes.items() for x in xs)
        for (x, a), (y, b) in pairwise(values):
            if a != b:
                assert y - x >= 8, f"{a} and {b} lanes are {y - x} units apart"

    def test_the_boundary_stays_outside_every_route(self) -> None:
        """A truck route drawn beyond the property line would be off the plot."""
        model = placed()
        assert model.site_boundary is not None
        left = min(p.x.value for p in model.site_boundary.points)
        right = max(p.x.value for p in model.site_boundary.points)
        for route in model.routes:
            for point in route.polyline.points:
                assert left <= point.x.value <= right


class TestSpatialIndexAgreesWithBruteForce:
    """The index is only worth having if it says what the pairwise scan says."""

    @staticmethod
    def _cards(rng: random.Random, count: int) -> tuple[Placement, ...]:
        return tuple(
            Placement(
                room_id=f"R-{i:03d}",
                # Deliberately anisotropic: a set of very wide and very tall
                # rectangles is what stresses a radius-based broad phase.
                rect=Rect(
                    u(rng.randint(0, 800)),
                    u(rng.randint(0, 800)),
                    u(rng.choice([rng.randint(20, 60), rng.randint(300, 400)])),
                    u(rng.choice([rng.randint(20, 60), rng.randint(300, 400)])),
                ),
                row=1,
                col=i,
                door=None,
            )
            for i in range(count)
        )

    def test_two_hundred_random_sets_agree(self) -> None:
        rng = random.Random(7)
        for _ in range(200):
            cards = self._cards(rng, rng.randint(2, 25))
            truth = {
                tuple(sorted((a.room_id, b.room_id)))
                for a, b in combinations(cards, 2)
                if a.rect.overlaps(b.rect)
            }
            assert set(overlapping(cards).pairs) == truth

    def test_the_broad_phase_excludes_most_pairs(self) -> None:
        """If it excluded nothing it would be a pairwise scan with extra steps."""
        rng = random.Random(11)
        cards = tuple(
            Placement(
                room_id=f"R-{i:04d}",
                rect=Rect(u(i % 50 * 250), u(i // 50 * 250), u(180), u(180)),
                row=i // 50,
                col=i % 50,
                door=None,
            )
            for i in range(1000)
        )
        scan = overlapping(cards)
        assert scan.clean
        assert scan.comparisons < len(cards) * (len(cards) - 1) // 20
        assert rng


class TestMarginLanes:
    """Four conventions share the right margin at fixed offsets.

    Shutter face, material trace, personnel trace, truck route -- in that order
    outward. The shutter is the binding one: it projects from the building edge
    by its own depth, and a transit lane inside that depth crosses it whenever
    the dispatch room happens to sit flush with the widest row.
    """

    @staticmethod
    def _lines(model):
        return (
            *((f"flow {leg.kind.value}", leg.polyline) for leg in model.flows),
            *((f"route {r.kind.value}", r.polyline) for r in model.routes),
        )

    @pytest.mark.parametrize(
        "overrides",
        [
            [],
            ["layout.max_rooms_per_row=4"],
            ["layout.usable_row_width_units=2448.0"],
            ["layout.max_rooms_per_row=3", "layout.usable_row_width_units=900.0"],
            ["card.height_mode=scaled"],
            ["layout.units_per_metre=60.0"],
        ],
    )
    def test_no_line_is_ever_drawn_across_a_shutter(self, overrides) -> None:
        """The defect this class exists for: at a four-room cap the dispatch
        card sits flush with the envelope edge and its shutter reaches into the
        transit lane."""
        model = placed(set_overrides=overrides)
        shutters = tuple(
            p.shutter.glyph for p in model.buildings[0].placements if p.shutter is not None
        )
        assert shutters
        for label, line in self._lines(model):
            assert not line.enters_any(shutters), label

    def test_a_route_still_reaches_its_own_shutter(self) -> None:
        """Terminating at the outer face is not entering it."""
        model = placed()
        by_room = {p.room_id: p for p in model.buildings[0].placements}
        for route in model.routes:
            shutter = by_room[route.endpoint_room_id].shutter
            assert shutter is not None
            end = route.polyline.end
            assert end.x in (shutter.glyph.x, shutter.glyph.right)

    def test_a_truck_route_approaches_its_shutter_from_outside(self) -> None:
        """Every truck route reaches its shutter from the exterior margin.

        The lane-ordering the SPEC-v1 test asserted (shutter, then material, then
        truck, all on the right) assumed a single margin; SPEC-v2 §8b can put a
        shutter on either side and split the lanes across both, so the durable
        invariant is asserted per route instead: the route's run in the margin
        lies further out than its own shutter face -- beyond the right edge for a
        right shutter, beyond the left for a left one -- never between the
        shutter and the building. Overlap and interior-crossing are covered by
        gates G02/G09/G21; this pins the one geometric fact those rest on.
        """
        model = placed()
        by_room = {p.room_id: p for p in model.buildings[0].placements}
        checked = 0
        for route in model.routes:
            shutter = by_room[route.endpoint_room_id].shutter
            assert shutter is not None
            margin_xs = [p.x.value for p in route.polyline.points]
            if shutter.elevation is Edge.RIGHT:
                assert max(margin_xs) >= shutter.glyph.right.value
            else:
                assert min(margin_xs) <= shutter.glyph.x.value
            checked += 1
        assert checked >= 1, "no truck route was exercised"


#: Configurations the geometry invariants must hold under. Each one reaches a
#: branch the default never does; the shutter-crossing defect lived in the
#: four-room cap and was invisible at every other setting.
SWEEP: tuple[tuple[str, dict], ...] = (
    ("default", {}),
    ("scaled heights", {"set_overrides": ["card.height_mode=scaled"]}),
    ("permissive sharing", {"sharing_policy": "permissive-shared"}),
    ("directed boundaries", {"set_overrides": ["change_rooms.boundary_key=directed"]}),
    ("airlock takes upper class", {"set_overrides": ["change_rooms.class_from=higher"]}),
    ("no change rooms", {"set_overrides": ["change_rooms.enabled=false"]}),
    ("no internal dispatch", {"set_overrides": ["dispatch.generate_internal=false"]}),
    ("synonyms merged", {"set_overrides": ["operation_synonyms.enabled=true"]}),
    ("narrow rows", {"set_overrides": ["layout.usable_row_width_units=1500.0"]}),
    ("wide rows", {"set_overrides": ["layout.usable_row_width_units=2448.0"]}),
    ("four-room cap", {"set_overrides": ["layout.max_rooms_per_row=4"]}),
    (
        "three-room cap, narrow",
        {"set_overrides": ["layout.max_rooms_per_row=3", "layout.usable_row_width_units=900.0"]},
    ),
    ("coarse scale", {"set_overrides": ["layout.units_per_metre=30.0"]}),
    ("fine scale", {"set_overrides": ["layout.units_per_metre=60.0"]}),
    ("no refinement", {"set_overrides": ["layout.phase2_passes=0"]}),
    ("wide margin", {"set_overrides": ["layout.sheet_margin_units=200.0"]}),
    ("no row gap", {"set_overrides": ["layout.row_gap_units=0.0"]}),
    (
        "scaled heights, four-room cap",
        {"set_overrides": ["card.height_mode=scaled", "layout.max_rooms_per_row=4"]},
    ),
)


class TestGeometryHoldsAcrossConfigurations:
    """Every spatial invariant, under every configuration that changes shape.

    A sweep rather than a case: the interesting failures are the ones that only
    appear when two settings interact, and no single default exercises them.
    """

    @staticmethod
    def _placed(real: Path, overrides: dict):
        config = load_config(**overrides)
        ctx = RunContext.build(config, Path("/tmp"))
        records = normalize(extract(real, ctx), ctx)
        derived = build_facility(records, config, input_digest="t")
        return build_layout(derived, config, ctx.scale).model

    @pytest.mark.parametrize(("label", "overrides"), SWEEP, ids=[s[0] for s in SWEEP])
    def test_nothing_overlaps_and_no_line_crosses_anything(
        self, real: Path, label: str, overrides: dict
    ) -> None:
        model = self._placed(real, overrides)
        model.invariants()
        building = model.buildings[0]
        cards = [p.rect for p in building.placements]
        bands = [c.band for c in building.corridors]
        boxes = [e.rect for e in model.site]
        shutters = [p.shutter.glyph for p in building.placements if p.shutter is not None]

        for a, b in combinations(cards, 2):
            assert not a.overlaps(b), label
        for a, b in combinations(bands, 2):
            assert not a.overlaps(b), label
        for a, b in combinations(boxes, 2):
            assert not a.overlaps(b), label
        for card in cards:
            assert not any(card.overlaps(band) for band in bands), label
            assert not any(card.overlaps(box) for box in boxes), label
        for glyph in shutters:
            assert not any(glyph.overlaps(card) for card in cards), label
            assert not any(glyph.overlaps(band) for band in bands), label

        obstacles = tuple(cards) + tuple(boxes) + tuple(shutters)
        for line in (
            *(r.polyline for r in model.routes),
            *(f.polyline for f in model.flows),
            *([model.site_boundary] if model.site_boundary else []),
        ):
            assert not line.enters_any(obstacles), label

    @pytest.mark.parametrize(("label", "overrides"), SWEEP, ids=[s[0] for s in SWEEP])
    def test_every_room_is_placed_doored_and_within_its_row(
        self, real: Path, label: str, overrides: dict
    ) -> None:
        model = self._placed(real, overrides)
        config = load_config(**overrides)
        building = model.buildings[0]
        by_room = {p.room_id: p for p in building.placements}
        assert set(by_room) == {r.room_id for r in model.rooms}, label

        for placement in building.placements:
            assert placement.door is not None, label
            assert placement.door.edge is door_edge(placement.row - 1), label

        assert len(building.corridors) == corridor_count(len(building.rows)), label
        limit = config.decimal("layout.usable_row_width_units")
        cap = config.integer("layout.max_rooms_per_row")
        for row in building.rows:
            rects = [by_room[rid].rect for rid in row.room_ids]
            span = max(r.right.value for r in rects) - min(r.x.value for r in rects)
            assert span <= limit, f"{label}: row {row.number}"
            assert len(row.room_ids) <= cap, f"{label}: row {row.number}"

    @pytest.mark.parametrize(("label", "overrides"), SWEEP, ids=[s[0] for s in SWEEP])
    def test_placing_twice_gives_identical_geometry(
        self, real: Path, label: str, overrides: dict
    ) -> None:
        first, second = self._placed(real, overrides), self._placed(real, overrides)
        assert first.buildings == second.buildings, label
        assert first.flows == second.flows, label


class TestScale:
    """The 200-product case is a stated requirement, not a stress test.

    Kept at a size that runs in seconds but still crosses both scale
    thresholds -- composite numbering above 75 rooms, a multi-sheet set above
    60 -- because those two branches have no other coverage.
    """

    @classmethod
    def _matrix(cls, path: Path, products: int) -> Path:
        steps = (
            (
                "Raw Material Receipt",
                "Goods Receipt & Verification",
                10,
                "Goods Receipt Station",
                "Unclassified / Controlled-Not-Classified (CNC)",
                "CNC - Ventilated",
            ),
            (
                "Sampling",
                "Raw Material / API Sampling",
                20,
                "Sampling Booth",
                "Grade A (local zone) with Grade B background",
                "ISO 5 (Grade A) within ISO 7 (Grade B) background",
            ),
            (
                "Filling",
                "Aseptic Liquid Filling",
                60,
                "Liquid Filling Line",
                "Grade A (local zone) with Grade B background",
                "ISO 5 (Grade A) within ISO 7 (Grade B) background",
            ),
            (
                "Capping",
                "Capping / Crimping",
                80,
                "Capping Machine",
                "Grade A (local zone) with Grade B background",
                "ISO 5 (Grade A) within ISO 7 (Grade B) background",
            ),
            (
                "Inspection/Testing",
                "Quality/Defect Inspection",
                90,
                "Inspection Machine",
                "Grade C/D (support area)",
                "ISO 8 (Grade D) support area",
            ),
            (
                "Finished Goods",
                "Controlled Storage (Post-Release)",
                120,
                "Storage Rack",
                "Unclassified / Controlled-Not-Classified (CNC)",
                "CNC - Ventilated",
            ),
        )
        rows = [
            {
                "Drug Name": f"Product {d:03d} 10 mg",
                "Ingredient": f"API-{d:03d}",
                "Manufacturing Stage": stage,
                "Manufacturing Operation": operation,
                "Process Sequence Number": str(seq),
                "Equipment Category": category,
                "Equipment Name": category,
                "Equipment Model Name": f"M{d:03d}",
                "Number of Equipment Required": "1",
                "Utility Requirements": "Electrical Power, HVAC",
                "HVAC Classification": hvac,
                "Cleanroom Grade": grade,
                "Differential Pressure Requirement": "Positive, cascading",
            }
            for d in range(products)
            for stage, operation, seq, category, grade, hvac in steps
        ]
        return write_matrix(path, rows)

    @pytest.fixture(scope="class")
    @classmethod
    def big(cls, tmp_path_factory):
        """Four hundred rooms, which needs the dedicating posture to produce.

        Under §12 alone these eighty products share every room -- which is the
        point of the policy and is pinned below -- so a facility large enough
        to exercise the placement algorithm has to come from somewhere. The
        opt-in posture is the honest source: it is also where a real four-
        hundred-room count comes from, since a facility that size is usually
        one running concurrent campaigns.
        """
        path = cls._matrix(tmp_path_factory.mktemp("scale") / "big.xlsx", 80)
        config = load_config(sharing_policy="sterile-core-dedicated")
        ctx = RunContext.build(config, tmp_path_factory.mktemp("out"))
        records = normalize(extract(path, ctx), ctx)
        started = time.monotonic()
        model = build_layout(
            build_facility(records, config, input_digest="t"), config, ctx.scale
        ).model
        return model, time.monotonic() - started

    def test_a_large_facility_places_in_bounded_time(self, big) -> None:
        """Flow routing was quadratic in the room count until the obstacle test
        got a broad phase; at four hundred rooms it dominated the whole stage."""
        model, elapsed = big
        assert len(model.rooms) > 300
        assert elapsed < 5

    def test_the_geometry_still_holds_at_scale(self, big) -> None:
        model, _ = big
        model.invariants()
        assert overlapping(model.buildings[0].placements).clean

    def test_the_default_policy_does_not_scale_rooms_with_products(self, tmp_path_factory) -> None:
        """§25b: the count entering §7a is deduplicated, not D x rooms-per-drug.

        Stated as a constant across four product counts rather than as a bound,
        because the property is exact: products of one archetype declaring the
        same operations at the same grades are the same rooms. A sixth,
        non-spec criterion made this 26 / 43 / 94 / 349 for D = 1, 2, 5, 20
        before it was taken out of the default.
        """
        config = load_config()
        counts = []
        for products in (1, 2, 5, 20):
            root = tmp_path_factory.mktemp(f"flat{products}")
            path = self._matrix(root / "m.xlsx", products)
            ctx = RunContext.build(config, root / "out")
            model = build_facility(normalize(extract(path, ctx), ctx), config, input_digest="t")
            counts.append(sum(1 for r in model.rooms if r.kind is RoomKind.MATRIX))
        assert len(set(counts)) == 1, f"room count moved with product count: {counts}"

    def test_composite_numbering_takes_over_above_the_threshold(self, big) -> None:
        """§9's 75-room threshold, which the supplied facility never reaches."""
        model, _ = big
        assert model.numbering_scheme == "composite"
        assert all("-" in r.room_id for r in model.rooms)
        # Transitions carry their own sequence in either scheme -- `T-001` is
        # not `{building}-{zone_code}-{n}` and has no zone code to check.
        codes = {
            r.room_id.split("-")[1]
            for r in model.rooms
            if not r.room_id.startswith("T-")
        }
        assert codes <= set(dict(model.zone_codes).values())

    def test_the_sheet_set_splits_above_its_own_threshold(self, big) -> None:
        """§18a's 60 rooms -- a different constant from §9's 75."""
        from pharma_layout.model.panels import PANELS  # noqa: PLC0415

        model, _ = big
        kinds = [s.kind for s in model.sheets]
        assert kinds == ["campus", "floor_plan", *["panel"] * len(PANELS), "legend_index"]

    def test_no_line_crosses_anything_at_scale(self, big) -> None:
        model, _ = big
        obstacles = RectIndex.of(
            tuple(p.rect for p in model.buildings[0].placements)
            + tuple(e.rect for e in model.site)
            + tuple(p.shutter.glyph for p in model.buildings[0].placements if p.shutter is not None)
        )
        for line in (
            *(r.polyline for r in model.routes),
            *(f.polyline for f in model.flows),
        ):
            assert not obstacles.crossed_by(line)


class TestRectIndexAgreesWithTheNaiveTest:
    def test_random_lines_and_rectangles(self) -> None:
        """The index may only ever widen the candidate set, never narrow it."""
        rng = random.Random(3)
        for _ in range(400):
            rects = tuple(
                Rect(
                    u(rng.randint(0, 400)),
                    u(rng.randint(0, 400)),
                    u(rng.randint(5, 120)),
                    u(rng.randint(5, 120)),
                )
                for _ in range(rng.randint(1, 12))
            )
            line = Polyline(
                tuple(
                    Point(u(rng.randint(0, 500)), u(rng.randint(0, 500)))
                    for _ in range(rng.randint(2, 6))
                )
            )
            assert RectIndex.of(rects).crossed_by(line) == line.enters_any(rects)

    def test_an_empty_index_is_crossed_by_nothing(self) -> None:
        line = Polyline((Point(u(0), u(0)), Point(u(100), u(100))))
        assert not RectIndex.of(()).crossed_by(line)
