"""A room whose equipment cannot reach it, marked beside its door.

Sizing a door correctly does not put the machine in the room -- it still has to
travel there, and a machine whose narrowest face is wider than the corridor
serving it cannot reach its own door however wide the door is. The run has
computed that since the door engine landed and reported it as an open item:
nine rooms on the tracked reference matrix, including a 4.0 m unit in a 2.4 m
corridor.

It was never on the drawing. §16e puts the corridor's transport constraint on
the sheet -- there as a marker where the corridor was *widened* to admit an
envelope, here as a marker where it was not and cannot be. Same fact, opposite
sign: this build resolves one corridor width and never widens it, so what the
drawing owes a reader is which rooms that leaves unreachable.

It is drawn beside the door's clear width, not on the card. §16 restricts the
card to four fields, and this qualifies none of them -- the room's dimensions
and its Zone Class are right either way. What it qualifies is the width: an
opening annotated "1.8 m" and nothing else says the machine can be brought in.

An open item in a document is a decision somebody has to go and read. A mark on
the drawing is a decision they meet while tracing the route.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.derive.doors import governing_side
from pharma_layout.pipeline import RunContext, generate
from pharma_layout.render.canvas import LAYER

#: The tracked matrix that exercises this. ``supplied_matrix_reference`` has
#: none -- every unit on it fits the corridor -- so a test pointed at it would
#: pass with the feature deleted.
FIXTURE = Path(__file__).parent / "fixtures" / "equipment_matrix_reference.xlsx"


@pytest.fixture(scope="module")
def drawn(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("delivery")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def blocked_rooms(result) -> set[str]:
    """Recomputed here from the same rule, not read back from the model."""
    width = load_config().decimal("layout.corridor_width_m")
    by_room: dict[str, list] = {}
    for item in result.model.equipment:
        by_room.setdefault(item.room_id, []).append(item)
    return {
        room_id
        for room_id, items in by_room.items()
        if max(governing_side(i.dims).value for i in items) > width
    }


class TestTheModelKnows:
    def test_the_flag_matches_the_rule(self, drawn) -> None:
        flagged = {r.room_id for r in drawn.model.rooms if r.delivery_blocked}
        assert flagged == blocked_rooms(drawn)

    def test_the_tracked_facility_has_some(self, drawn) -> None:
        """A flag that was never true would be untested decoration."""
        assert blocked_rooms(drawn)

    def test_and_not_all_of_them(self, drawn) -> None:
        """A flag that was always true would say nothing either."""
        assert len(blocked_rooms(drawn)) < len(drawn.model.rooms)


class TestItIsOnTheDrawing:
    def test_every_blocked_room_carries_the_mark(self, drawn) -> None:
        marked = {
            e.owner_id
            for s in drawn.sheets
            for e in s.ledger
            if e.role == "DELIVERY_BLOCKED"
        }
        assert marked == blocked_rooms(drawn)

    def test_the_mark_states_the_measurement_not_a_remedy(self, drawn) -> None:
        """What the run knows is that the unit is wider than the corridor.

        It does not know whether the answer is an exterior opening, a knock-out
        panel or delivery in parts -- §10 models one of those three and the
        drawing has no basis to choose between them. Naming a remedy would be an
        invented element under §1d, which is blocking; naming the measurement is
        the finding the run actually made.
        """
        texts = {
            str(e.text).upper()
            for s in drawn.sheets
            for e in s.ledger
            if e.role == "DELIVERY_BLOCKED"
        }
        assert texts == {"UNIT EXCEEDS CORRIDOR"}

    def test_it_sits_beside_the_width_it_qualifies(self, drawn) -> None:
        """On the door's own layer and owner, so §16's card rule is untouched."""
        marks = [
            e for s in drawn.sheets for e in s.ledger if e.role == "DELIVERY_BLOCKED"
        ]
        assert marks
        assert {e.layer for e in marks} == {LAYER["DOOR"]}

    def test_it_clears_the_width_it_sits_under(self, drawn) -> None:
        """Both labels stack the same way out of the wall, so they can collide.

        A door in a bottom wall draws both upward, and the first offset chosen
        cleared the width label by a tenth of a unit on five of the nine.
        """
        for sheet in drawn.sheets:
            widths = {
                e.owner_id: e.rect for e in sheet.ledger if e.role == "DOOR_WIDTH"
            }
            for mark in (e for e in sheet.ledger if e.role == "DELIVERY_BLOCKED"):
                box = widths[mark.owner_id]
                assert mark.rect.bottom <= box.y or box.bottom <= mark.rect.y, (
                    f"{mark.owner_id}: the mark overlaps its own clear width"
                )

    def test_it_is_keyed_in_the_legend(self, drawn) -> None:
        """Joined by owner: the row is long enough that it wraps to two lines."""
        rows: dict[str, list[str]] = {}
        for sheet in drawn.sheets:
            for entry in sheet.ledger:
                if entry.role == "LEGEND_LABEL" and entry.text:
                    rows.setdefault(f"{sheet.sheet_id}{entry.owner_id}", []).append(
                        str(entry.text)
                    )
        joined = [" ".join(lines).casefold() for lines in rows.values()]
        assert any("corridor serving it" in text for text in joined)


class TestItAgreesWithTheOpenItem:
    """Two statements of one fact must not be able to disagree.

    The appendix note and the drawing are written by different modules from the
    same rule, which is exactly the arrangement that drifts silently.
    """

    def note(self, drawn):
        notes = [
            n
            for n in drawn.model.open_items
            if "corridor" in n.text.casefold() and "wider" in n.text.casefold()
        ]
        assert notes, "the corridor delivery open item is missing"
        return notes[0]

    def test_the_note_counts_what_the_drawing_marks(self, drawn) -> None:
        assert f"{len(blocked_rooms(drawn))} room(s)" in self.note(drawn).text

    def test_the_note_names_rooms_the_drawing_marks(self, drawn) -> None:
        """``subjects`` is truncated, so a subset is the honest assertion."""
        marked = {
            e.owner_id
            for s in drawn.sheets
            for e in s.ledger
            if e.role == "DELIVERY_BLOCKED"
        }
        subjects = set(self.note(drawn).subjects)
        assert subjects
        assert subjects <= marked
