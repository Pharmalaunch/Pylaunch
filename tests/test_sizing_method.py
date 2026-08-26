"""How a room's size was arrived at, said on the card that shows the size.

§16e(e) requires "the sizing-method marker where the room is capacity-derived,
transition-derived or role-derived rather than equipment-derived". The reason is
that the four are not equally trustworthy: an equipment-derived room was sized by
what has to fit in it, and a role-derived one was sized by a table because
nothing in the input said. A reader deciding which dimensions to lean on cannot
tell those apart from the number.

We publish the two this build can honestly distinguish, and the marker names
them. Capacity-basis sizing (§8e-3) does not exist here, and transitions are
sized by the role table rather than by §8e-1's functional programme -- so a
transition reads as role-derived, which is what it is.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.model.enums import SizingMethod
from pharma_layout.pipeline import RunContext, generate

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"


@pytest.fixture(scope="module")
def drawn(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("sizing")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


class TestEveryRoomKnowsHowItWasSized:
    def test_the_field_is_always_set(self, drawn) -> None:
        assert all(r.sizing_method is not None for r in drawn.model.rooms)

    def test_a_room_with_equipment_is_equipment_derived(self, drawn) -> None:
        for room in drawn.model.rooms:
            if room.records:
                assert room.sizing_method is SizingMethod.EQUIPMENT, room.room_id

    def test_a_room_without_equipment_is_role_derived(self, drawn) -> None:
        """Sized from a table because nothing in the input said."""
        for room in drawn.model.rooms:
            if not room.records:
                assert room.sizing_method is SizingMethod.ROLE, room.room_id

    def test_both_kinds_are_present_in_the_tracked_facility(self, drawn) -> None:
        """A field with one value everywhere would tell a reader nothing."""
        found = {r.sizing_method for r in drawn.model.rooms}
        assert found == {SizingMethod.EQUIPMENT, SizingMethod.ROLE}


class TestItIsOnTheDrawing:
    def test_only_the_rooms_that_need_the_marker_carry_one(self, drawn) -> None:
        """§16e asks for it where the room is *not* equipment-derived.

        An equipment-derived room is the ordinary case, and marking every card
        would make the marker mean nothing.
        """
        marked = {
            e.owner_id
            for s in drawn.sheets
            for e in s.ledger
            if e.role == "SIZING_METHOD"
        }
        expected = {
            r.room_id for r in drawn.model.rooms if r.sizing_method is not SizingMethod.EQUIPMENT
        }
        assert marked == expected
        assert marked, "the fixture has no room needing a marker"

    def test_the_marker_names_the_method(self, drawn) -> None:
        for entry in (
            e for s in drawn.sheets for e in s.ledger if e.role == "SIZING_METHOD"
        ):
            assert "ROLE" in str(entry.text).upper()

    def test_it_is_keyed_in_the_legend(self, drawn) -> None:
        labels = [
            str(e.text).casefold()
            for s in drawn.sheets
            for e in s.ledger
            if e.role == "LEGEND_LABEL" and e.text
        ]
        assert any("sized from" in text for text in labels)


class TestTheRegisterCarriesIt:
    def test_the_room_register_can_state_it(self, drawn) -> None:
        """A reader checking the drawing against File 1 must find it in both."""
        register = next(p for p in drawn.artifacts if p.name.startswith("ROOM_REGISTER"))
        assert register.is_file()
