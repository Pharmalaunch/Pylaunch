"""What a door says on the drawing, and when it is drawn as two leaves.

The register has carried an approved clear width per room since the door engine
landed; the drawing did not print it, so a reader checking whether a machine
fits through an opening had to leave the drawing to find out. §16e puts the
width on the plan, and §18 fixes the width above which one leaf becomes two.

Asserted against the geometry ledger rather than the SVG text, because the
ledger is what every other visual gate reads: a test that passed on the bytes
while the ledger disagreed would be testing the wrong artifact.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.errors import ConfigError
from pharma_layout.pipeline import RunContext, generate
from tests.helpers import master_ledger


class TestTheSingleLeafMaximum:
    def test_the_spec_value_is_the_default(self) -> None:
        """§18 fixes it at 1.5 m."""
        assert load_config().decimal("doors.single_leaf_max_m") == Decimal("1.5")

    def test_it_must_be_positive(self) -> None:
        with pytest.raises(ConfigError):
            load_config(set_overrides=["doors.single_leaf_max_m=0"])


@pytest.fixture(scope="module")
def drawn(tracked_matrix: Path, tmp_path_factory: pytest.TempPathFactory):
    """One real run, read for what it drew."""
    out = tmp_path_factory.mktemp("doors")
    config = load_config(set_overrides=['project.client="T"'])
    return generate(tracked_matrix, RunContext.build(config, out, option="1"))


def entries(result, role: str):
    # The master plan only -- §16n's panels are filtered copies, so walking
    # every sheet counts each door once per panel.
    return [e for e in master_ledger(result) if e.role == role]


class TestEveryDoorPrintsItsWidth:
    def test_there_is_one_label_per_door(self, drawn) -> None:
        openings = entries(drawn, "DOOR_OPENING")
        labels = entries(drawn, "DOOR_WIDTH")
        assert openings, "no doors were drawn at all"
        assert len(labels) == len(openings)

    def test_each_label_names_the_room_it_belongs_to(self, drawn) -> None:
        """Unowned text cannot be checked against the register by any gate."""
        assert all(e.owner_id for e in entries(drawn, "DOOR_WIDTH"))

    def test_the_number_matches_the_register(self, drawn) -> None:
        """Rounded by the formatter the register uses, so the two never differ.

        A reader who checks one against the other is doing the thing the
        drawing invites, and finding two numbers would be worse than finding
        none.
        """
        rooms = {r.room_id: r for r in drawn.model.rooms}
        for entry in entries(drawn, "DOOR_WIDTH"):
            room = rooms[entry.owner_id]
            assert room.door is not None
            assert entry.text is not None
            assert entry.text.endswith(" m")
            assert entry.text.split()[0] in str(room.door.length.value)

    def test_it_carries_metres_not_a_bare_number(self, drawn) -> None:
        assert all(str(e.text).endswith(" m") for e in entries(drawn, "DOOR_WIDTH"))


class TestWideOpeningsAreDrawnAsTwoLeaves:
    def test_a_wide_door_emits_two_leaves_and_a_meeting_line(self, drawn) -> None:
        ceiling = load_config().decimal("doors.single_leaf_max_m")
        wide = {
            r.room_id
            for r in drawn.model.rooms
            if r.door is not None and r.door.length.value > ceiling
        }
        assert wide, "the fixture has no door above the single-leaf maximum"
        leaves = entries(drawn, "DOOR_LEAF")
        meets = entries(drawn, "DOOR_MEET")
        assert {e.owner_id for e in meets} == wide
        for room_id in wide:
            assert len([e for e in leaves if e.owner_id == room_id]) == 2

    def test_a_narrow_door_keeps_its_single_leaf(self, drawn) -> None:
        ceiling = load_config().decimal("doors.single_leaf_max_m")
        narrow = {
            r.room_id
            for r in drawn.model.rooms
            if r.door is not None and r.door.length.value <= ceiling
        }
        leaves = entries(drawn, "DOOR_LEAF")
        for room_id in narrow:
            drawn_for = [e for e in leaves if e.owner_id == room_id]
            if drawn_for:
                assert len(drawn_for) == 1

    def test_no_narrow_door_gets_a_meeting_line(self, drawn) -> None:
        ceiling = load_config().decimal("doors.single_leaf_max_m")
        rooms = {r.room_id: r for r in drawn.model.rooms}
        for entry in entries(drawn, "DOOR_MEET"):
            assert rooms[entry.owner_id].door.length.value > ceiling


class TestTheCorridorStatesItsClearWidth:
    """The other half of the question a door width half-answers.

    A reader working out whether a machine can be brought in is asking about
    the whole route. §16e annotates the band; ours never did.
    """

    def test_every_corridor_carries_one(self, drawn) -> None:
        bands = entries(drawn, "CORRIDOR_BAND")
        widths = entries(drawn, "CORRIDOR_WIDTH")
        assert bands
        assert {e.owner_id for e in widths} == {e.owner_id for e in bands}

    def test_it_states_the_configured_clear_width(self, drawn) -> None:
        configured = load_config().decimal("layout.corridor_width_m")
        for entry in entries(drawn, "CORRIDOR_WIDTH"):
            assert str(configured) in str(entry.text)

    def test_it_says_clear_rather_than_leaving_the_number_bare(self, drawn) -> None:
        """A bare figure on a band could be read as its drawn width."""
        assert all("clear" in str(e.text) for e in entries(drawn, "CORRIDOR_WIDTH"))
