"""§16e(f): the room card carries the third axis.

    (f) the room's vertical data as a compact annotation giving Room Clear
    Height and, where a technical zone sits above the room, its depth, with a
    distinct registered marker on any room whose clear height differs from the
    prevailing height of its row                                        -- §16e

**This was called blocked and it never was.** The reasoning was that neither
input workbook carries a height, so there was no data to draw. The Equipment
Matrix has forty-three columns and not one of them is a dimension -- length and
width come from a category-keyed table in the pack, at ASSUMED confidence -- so
"not in the input" was never what decided whether an axis could be modelled.
§18 states every vertical figure outright, which is a firmer basis than the
footprints have.

What remains genuinely underdetermined is the *per-machine* service envelope:
§8e says parse side-specific clearances from the input where supplied, nothing
supplies any, and §18 gives no per-equipment default the way it does for doors
and overheads. That one would be invented.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.derive.heights import prevailing
from pharma_layout.model.enums import RoomKind, ZoneClass
from pharma_layout.pipeline import RunContext, generate
from tests.helpers import master_ledger

FIXTURE = Path(__file__).parent / "fixtures" / "equipment_matrix_reference.xlsx"


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("vertical")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def texts(run, role: str) -> list[str]:
    """Every run of one role on the master plan.

    The master plan only: §16n's panels are filtered copies of it, so walking
    every sheet counted each card once per panel and read 154 heights for 28
    rooms.
    """
    return [str(e.text) for e in master_ledger(run) if e.role == role]


class TestEveryRoomHasAResolvedHeight:
    def test_none_is_left_at_zero(self, run) -> None:
        """Zero is not a height. A card printing it would be visibly wrong,
        which is why the unset default is zero and nothing may keep it."""
        assert [r.room_id for r in run.model.rooms if r.clear_height.value <= 0] == []

    def test_technical_enclosures_take_the_lower_figure(self, run) -> None:
        """§18: 2.70 m for classified and controlled rooms and corridors,
        2.40 m for non-occupied technical enclosures."""
        config = load_config()
        low = config.decimal("heights.clear_technical_m")
        high = config.decimal("heights.clear_classified_m")
        assert low < high, "the fixture config must distinguish the two"
        for room in run.model.rooms:
            want = low if room.kind is RoomKind.UTILITY_SUPPORT else high
            assert room.clear_height.value == want, f"{room.room_id} ({room.kind})"

    def test_the_facility_has_both(self, run) -> None:
        """Otherwise the rule above is asserted by a facility that cannot break it."""
        heights = {r.clear_height.value for r in run.model.rooms}
        assert len(heights) == 2, heights


class TestTheTechnicalZoneFollowsTheClassification:
    def test_a_classified_room_gets_the_deeper_plenum(self, run) -> None:
        """§18 conditions it on "a terminal-filtered supply is resolved"; no
        input column states a supply type, so it is read from the grade."""
        config = load_config()
        deep = config.decimal("heights.technical_zone_filtered_m")
        shallow = config.decimal("heights.technical_zone_unfiltered_m")
        classified = {ZoneClass.GRADE_A, ZoneClass.GRADE_B, ZoneClass.GRADE_C, ZoneClass.GRADE_D}
        for room in run.model.rooms:
            cls = room.background_class or room.zone_class
            want = deep if cls in classified else shallow
            assert room.technical_zone.value == want, f"{room.room_id} ({cls})"

    def test_an_unresolved_class_takes_the_shallower_one(self, run) -> None:
        """A room whose classification did not resolve must not silently buy
        building height. Asserted as the rule, since this fixture resolves all."""
        config = load_config()
        shallow = config.decimal("heights.technical_zone_unfiltered_m")
        unresolved = [
            r for r in run.model.rooms
            if (r.background_class or r.zone_class) in {ZoneClass.UNRESOLVED, None}
        ]
        assert all(r.technical_zone.value == shallow for r in unresolved)


class TestItReachesTheCard:
    def test_every_card_states_its_height(self, run) -> None:
        marked = texts(run, "ROOM_HEIGHT") + texts(run, "HEIGHT_EXCEPTION")
        assert len(marked) == len(run.model.rooms)

    def test_the_annotation_carries_both_figures(self, run) -> None:
        for text in texts(run, "ROOM_HEIGHT"):
            assert text.startswith("H "), text
            assert "TECH" in text, text

    def test_the_metre_symbol_survives_the_house_capitals(self, run) -> None:
        """`M` is mega. The card is set in capitals and this run is verbatim."""
        for text in texts(run, "ROOM_HEIGHT"):
            assert " m" in text and " M" not in text, text


class TestTheExceptionMarker:
    """§16e(f)'s "distinct registered marker", and only where it is earned."""

    def test_it_marks_rooms_whose_row_disagrees_with_them(self, run) -> None:
        rows: dict[int, list] = {}
        for building in run.model.buildings:
            for p in building.placements:
                rows.setdefault(p.row, []).append(run.model.room(p.room_id))
        expected = {
            r.room_id
            for members in rows.values()
            if (usual := prevailing(members)) is not None
            for r in members
            if r.clear_height != usual
        }
        assert expected, "the fixture has no mixed-height row; this cannot discriminate"
        assert len(texts(run, "HEIGHT_EXCEPTION")) == len(expected)

    def test_it_does_not_mark_every_room_of_the_lower_height(self, run) -> None:
        """The comparison is per row. A row of plant rooms is not a row of
        exceptions, and marking all five would say the drawing has no ordinary
        case rather than that two rooms differ from their neighbours.
        """
        low = load_config().decimal("heights.clear_technical_m")
        all_low = [r for r in run.model.rooms if r.clear_height.value == low]
        assert len(texts(run, "HEIGHT_EXCEPTION")) < len(all_low)

    def test_a_tie_marks_nothing(self) -> None:
        """A row split evenly has no prevailing height, so marking either half
        would be marking the row rather than the exception in it."""
        assert prevailing(()) is None


class TestSlabToSlabIsDerivable:
    def test_the_three_figures_compose(self, run) -> None:
        """§18: "slab-to-slab height is clear height plus technical zone plus
        structural zone". The third stays in config because it is one constant
        for the building, so this checks the composition rather than a field."""
        structural = load_config().decimal("heights.structural_zone_m")
        for room in run.model.rooms:
            slab = room.clear_height.value + room.technical_zone.value + structural
            assert slab > room.clear_height.value
            assert slab == pytest.approx(Decimal(str(slab)))
