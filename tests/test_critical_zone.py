"""A room that contains a Grade A zone is not a Grade A room.

§8a keeps two classifications apart and §16e(c) says how to draw the
difference: the local Critical Processing Zone is "a distinct bounded overlay
carrying its own label", and "never by recolouring the whole room to the
critical grade".

We were recolouring. A room whose background is Grade B and which holds a Grade
A zone under an isolator was painted Grade A throughout, and a card painted that
way asserts four things that are not true -- that the room's envelope, its
corridor compatibility, its pressure relationships and its entry controls are
all Grade A. They are Grade B.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.pipeline import RunContext, generate

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"


@pytest.fixture(scope="module")
def drawn(tmp_path_factory: pytest.TempPathFactory):
    """A facility that actually holds local critical zones.

    The three-row matrix and the drugs workbook have none, so a test written
    against either would pass on a renderer that drew nothing at all.
    """
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("critical")
    config = load_config(set_overrides=['project.client="T"'])
    return generate(FIXTURE, RunContext.build(config, out, option="1"))


def same(a: object, b: object) -> bool:
    """Compare content, not casing.

    The canvas applies a capitals treatment on the way out, which is a
    presentation choice; asserting against it would make these tests fail the
    day somebody changes the house style rather than the day the classification
    goes wrong.
    """
    return str(a).casefold() == str(b).casefold()


def entries(result, role: str):
    return [e for s in result.sheets for e in s.ledger if e.role == role]


def with_a_local_zone(model):
    return {
        r.room_id
        for r in model.rooms
        if r.background_class is not None and r.background_class != r.zone_class
    }


class TestTheFixtureIsWorthTestingAgainst:
    def test_it_holds_rooms_whose_local_zone_differs(self, drawn) -> None:
        assert with_a_local_zone(drawn.model)


class TestTheCardStatesTheBackground:
    def test_the_zone_class_text_is_the_background_not_the_critical_grade(
        self, drawn
    ) -> None:
        rooms = {r.room_id: r for r in drawn.model.rooms}
        for entry in entries(drawn, "ZONE_CLASS_TEXT"):
            room = rooms[entry.owner_id]
            expected = (
                room.background_class if room.background_class is not None else room.zone_class
            )
            assert same(entry.text, expected.label), room.room_id

    def test_a_room_with_a_local_grade_a_zone_is_not_lettered_grade_a(
        self, drawn
    ) -> None:
        rooms = {r.room_id: r for r in drawn.model.rooms}
        for room_id in with_a_local_zone(drawn.model):
            texts = [
                e.text for e in entries(drawn, "ZONE_CLASS_TEXT") if e.owner_id == room_id
            ]
            assert texts
            assert all(same(t, rooms[room_id].background_class.label) for t in texts)


class TestTheZoneIsBoundedAndLabelled:
    def test_one_overlay_per_room_that_holds_one(self, drawn) -> None:
        assert {e.owner_id for e in entries(drawn, "CRITICAL_ZONE")} == with_a_local_zone(
            drawn.model
        )

    def test_each_carries_its_own_label(self, drawn) -> None:
        assert {e.owner_id for e in entries(drawn, "CRITICAL_ZONE_LABEL")} == with_a_local_zone(
            drawn.model
        )

    def test_the_label_names_the_critical_grade(self, drawn) -> None:
        rooms = {r.room_id: r for r in drawn.model.rooms}
        for entry in entries(drawn, "CRITICAL_ZONE_LABEL"):
            assert same(entry.text, f"LOCAL {rooms[entry.owner_id].zone_class.label}")

    def test_a_room_without_one_gets_no_overlay(self, drawn) -> None:
        """The overlay must mean something, so it may not appear everywhere."""
        holders = with_a_local_zone(drawn.model)
        assert len(holders) < len(drawn.model.rooms)
        for entry in entries(drawn, "CRITICAL_ZONE"):
            assert entry.owner_id in holders

    def test_the_overlay_is_bounded_rather_than_filled(self, drawn) -> None:
        """A fill would say "this room"; an outline says "a zone inside it"."""
        for entry in entries(drawn, "CRITICAL_ZONE"):
            assert entry.fill in (None, "none")
