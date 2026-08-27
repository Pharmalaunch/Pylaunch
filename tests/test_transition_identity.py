"""A transition is numbered as a transition, and says how it is controlled.

    Its two doors are distinct, deterministically offset so no straight-through
    path exists, and interlocked or alarmed according to the grade level they
    serve under §1a.                                                     -- §8d-8

    ... persist ... both door locations, door non-alignment and interlock or
    alarm status ... before assigning room identifiers.                 -- §8d-13

Two things this build did not do. Transitions took the ordinary room sequence,
so a change room was `R-04` -- indistinguishable in a register from a filling
room -- and nothing anywhere recorded whether its doors interlock or merely
alarm, which §8d requires *before* identifiers are assigned.

**The interlock rule is read off the boundary, not configured.** §8d-8 defers to
§1a, which states no numeric mapping; what it and §8d-12 both name is "the two
most stringent grade levels". `ZoneClass` already orders them, so a transition
whose clean side is Grade A or Grade B interlocks and every other alarms. The
reference facility resolves the same way -- `C to B` INTERLOCKED against `D to
C` ALARMED -- which is corroboration rather than the source.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.model.enums import RoomKind, ZoneClass
from pharma_layout.pipeline import RunContext, generate

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"
TRANSITIONS = (RoomKind.CHANGE, RoomKind.AIRLOCK)


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("identity")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def transitions(run):
    return [r for r in run.model.rooms if r.kind in TRANSITIONS]


class TestTheyAreNumberedAsTransitions:
    def test_the_fixture_has_some(self, run) -> None:
        assert transitions(run), "the fixture resolves no cleanliness boundary"

    def test_every_transition_takes_a_t_number(self, run) -> None:
        for room in transitions(run):
            assert re.fullmatch(r"T-\d+", room.room_id), room.room_id

    def test_no_ordinary_room_takes_one(self, run) -> None:
        """The point of a separate sequence is that the id says what it is."""
        for room in run.model.rooms:
            if room.kind in TRANSITIONS:
                continue
            assert not room.room_id.startswith("T-"), f"{room.room_id} {room.name}"

    def test_the_numbers_are_unique_and_contiguous(self, run) -> None:
        numbers = sorted(int(r.room_id.split("-")[1]) for r in transitions(run))
        assert numbers == list(range(1, len(numbers) + 1)), numbers


class TestEachSaysHowItIsControlled:
    def test_every_transition_resolves_a_control(self, run) -> None:
        from pharma_layout.derive.transitions import control_of  # noqa: PLC0415

        for room in transitions(run):
            assert control_of(room) in ("INTERLOCKED", "ALARMED"), room.room_id

    def test_the_two_most_stringent_grades_interlock(self, run) -> None:
        from pharma_layout.derive.transitions import control_of  # noqa: PLC0415

        stringent = {ZoneClass.GRADE_A, ZoneClass.GRADE_B}
        for room in transitions(run):
            assert room.boundary is not None
            expected = "INTERLOCKED" if room.boundary[1] in stringent else "ALARMED"
            assert control_of(room) == expected, f"{room.room_id} {room.name}"

    def test_the_fixture_exercises_both_answers(self, run) -> None:
        """A rule with one outcome on every input is a constant."""
        from pharma_layout.derive.transitions import control_of  # noqa: PLC0415

        assert {control_of(r) for r in transitions(run)} == {"INTERLOCKED", "ALARMED"}

    def test_it_is_not_on_the_room_card(self, run) -> None:
        """§8d-13 says *persist*, and this test first read it as *draw*.

        §16e lists what a room card renders, and interlock status is not among
        them; `G27_CARD_CONTENT_RESTRICTION`'s own admission test is that a mark
        must qualify a field already on the card -- change how a reader reads a
        number that is there. A control fact qualifies nothing, and putting it
        on the card failed G27 on forty cards.

        The supplied reference prints it on its transitions, which is evidence
        about that drawing and not authority over §16e. Widening a blocking gate
        to suit a test written an hour earlier is the wrong way round, so the
        card stays as §16e describes it and the status belongs in the register.
        """
        drawn = {
            str(e.role)
            for sheet in run.sheets
            for e in sheet.ledger
            if e.role == "DOOR_CONTROL"
        }
        assert drawn == set()
