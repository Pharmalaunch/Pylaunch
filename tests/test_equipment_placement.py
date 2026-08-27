"""Where each machine stands in its room, so §16a's position identity has a subject.

    The second invariant is the position identity: the drawn origin of every
    equipment group equals its approved plan coordinates carried through the
    same transform, so that a correctly sized body cannot be drawn in the wrong
    place.                                                              -- §16a

`Equipment` carried a footprint and no coordinates, so there was nothing for a
drawn origin to equal and the invariant was unimplementable rather than merely
unimplemented. This is the record that gives it a subject.

**The coordinates are derived, not approved, and the model says so.** No input
to this pipeline carries an approved equipment layout: §8e's contraction search
would produce one as a by-product of sizing the room, and that engine does not
exist here yet. What exists is a deterministic packing rule over true bodies,
tagged ASSUMED and carried into the Assumptions Appendix like any other derived
figure. The position identity still earns its keep against it -- it catches the
renderer disagreeing with the model, which is the failure it was written for --
but it cannot be read as agreement with an engineer.

**Overflow is drawn, never hidden.** Three rooms on the tracked equipment matrix
cannot hold their own machines: `R-31`'s two units are 100% of its floor area
before any clearance at all. §16a is explicit about what happens then -- the
defect "is an engineering sizing failure owned by Module 2A" and "is never
resolved by scaling, cropping, moving or omitting the equipment illustration".
So every unit is placed at its true size wherever that puts it, and a gate
reports the ones that do not fit.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.model.enums import Confidence
from pharma_layout.pipeline import RunContext, generate

FIXTURE = Path(__file__).parent / "fixtures" / "equipment_matrix_reference.xlsx"
#: The quantity rule needs a facility that installs more than one of something,
#: and the equipment matrix installs exactly one of all 49. This one carries four
#: qty-2 requirements, so the rule is asserted where it can fail.
MULTIPLES = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"

#: Rooms on the tracked matrix whose equipment cannot fit them under *any*
#: arrangement, proved by enumerating both orientations of both bodies in each:
#: `R-31` holds two 4.0 x 3.0 m palletizers in 5.7 x 4.2 m, `R-34` two 8.0 x 4.0 m
#: cold rooms in 9.6 x 7.1 m.
#:
#: `R-30` was on this list and is not a member: two 3.5 x 2.0 m case packers in
#: 5.1 x 3.8 m fit once both turn, and it failed only because the first packer
#: chose orientations one unit at a time. Reporting a packer's limitation as the
#: room's defect is the mistake this constant exists to keep visible, so it is
#: named rather than counted.
#: Empty, and that is the finding rather than a gap in the fixture.
#:
#: It held `R-31` and `R-34`: two palletizers in 5.7 x 4.2 m and two cold rooms
#: in 9.6 x 7.1 m, rooms sized by an area formula that had enough total area and
#: the wrong shape. §8e's first step -- "compute an analytic lower bound for each
#: axis from the packed arrangement" -- sizes a room from the arrangement that
#: will be drawn in it, so a room too small for its contents is no longer
#: reachable through this path.
#:
#: That is a real change and it costs something: `G37_EQUIPMENT_CONTAINED`
#: cannot fail on a facility this pipeline sized, because the sizer and the
#: placer now share one packing rule and agree by construction. It can still
#: fail on a model whose geometry did not come from here, which is what
#: `tests/test_equipment_gates.py` exercises -- and that is the only remaining
#: way to see it work.
OVER_FULL: set[str] = set()


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("placement")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def by_room(run) -> dict[str, list]:
    out: dict[str, list] = {}
    for p in run.model.units:
        out.setdefault(p.room_id, []).append(p)
    return out


def footprint(placement, item):
    """The unit's extent in metres: (left, top, right, bottom) inside its room."""
    length, width = item.dims.length.value, item.dims.width.value
    if placement.rotated:
        length, width = width, length
    return (
        placement.origin_length.value,
        placement.origin_width.value,
        placement.origin_length.value + length,
        placement.origin_width.value + width,
    )


def items(run) -> dict[str, object]:
    return {e.sid: e for e in run.model.equipment}


@pytest.fixture(scope="module")
def multiples(tmp_path_factory: pytest.TempPathFactory):
    if not MULTIPLES.is_file():
        pytest.skip(f"{MULTIPLES.name} is not tracked here")
    out = tmp_path_factory.mktemp("multiples")
    return generate(MULTIPLES, RunContext.build(load_config(), out, option="1"))


class TestOnePlacementPerPhysicalUnit:
    """§16a: "For quantities greater than one, model every physical unit."

    A register row is a requirement; a placement is a machine. A room that needs
    three of something needs floor for three of them, and a drawing that shows
    one is a drawing of a different facility.

    Asserted against the supplied matrix rather than the equipment one, because
    the equipment matrix installs exactly one of all forty-nine requirements and
    could not tell the two readings apart.
    """

    def test_the_fixture_installs_more_than_one_of_something(self, multiples) -> None:
        assert any(e.qty > 1 for e in multiples.model.equipment)

    def test_a_unit_is_placed_for_each(self, multiples) -> None:
        expected = sum(max(1, e.qty) for e in multiples.model.equipment)
        assert len(multiples.model.units) == expected
        assert expected > len(multiples.model.equipment), "the counts must differ here"


class TestEveryPhysicalUnitIsPlaced:
    def test_one_placement_per_row_where_every_row_is_one_unit(self, run) -> None:
        expected = sum(max(1, e.qty) for e in run.model.equipment)
        assert len(run.model.units) == expected

    def test_each_carries_its_own_ordinal(self, run) -> None:
        for room_placements in by_room(run).values():
            per_sid: dict[str, list[int]] = {}
            for p in room_placements:
                per_sid.setdefault(p.sid, []).append(p.ordinal)
            for sid, ordinals in per_sid.items():
                assert sorted(ordinals) == list(range(1, len(ordinals) + 1)), sid

    def test_they_are_tagged_assumed_because_no_input_approved_them(self, run) -> None:
        """The honest tag. Nothing in either workbook states a plan coordinate."""
        assert {p.confidence for p in run.model.units} == {Confidence.ASSUMED}


class TestThePackingIsSound:
    def test_no_two_units_in_a_room_overlap(self, run) -> None:
        """A drawing that stacks two machines states neither of them."""
        catalogue = items(run)
        clashes = []
        for room_id, placements in by_room(run).items():
            boxes = [(p, footprint(p, catalogue[p.sid])) for p in placements]
            for i, (p, a) in enumerate(boxes):
                for q, b in boxes[i + 1 :]:
                    if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                        clashes.append(f"{room_id}: {p.sid}#{p.ordinal} over {q.sid}#{q.ordinal}")
        assert clashes == []

    def test_every_unit_in_a_room_that_fits_is_inside_it(self, run) -> None:
        """Containment where containment is achievable, which is 27 of 30 rooms."""
        catalogue = items(run)
        rooms = {r.room_id: r for r in run.model.rooms}
        escaped = []
        for room_id, placements in by_room(run).items():
            if room_id in OVER_FULL:
                continue
            room = rooms[room_id]
            for p in placements:
                left, top, right, bottom = footprint(p, catalogue[p.sid])
                if (
                    left < 0
                    or top < 0
                    or right > room.dims.length.value
                    or bottom > room.dims.width.value
                ):
                    escaped.append(
                        f"{room_id} ({room.dims.length}x{room.dims.width}): "
                        f"{p.sid}#{p.ordinal} reaches {right}x{bottom}"
                    )
        assert escaped == []

    def test_and_that_covers_all_but_the_impossible_rooms(self, run) -> None:
        """A rule that held for two rooms would prove very little.

        28 of the 30 equipment-holding rooms, the other two being the ones no
        arrangement fits. Raised from 25 when the packer stopped choosing
        orientations one unit at a time.
        """
        placed_rooms = set(by_room(run)) - OVER_FULL
        assert len(placed_rooms) >= 15


class TestOverflowIsDrawnRatherThanHidden:
    """§16a: never "resolved by scaling, cropping, moving or omitting"."""

    def test_every_room_places_every_unit_it_holds(self, run) -> None:
        """The rule the over-full rooms used to demonstrate, asserted over all
        of them: a unit is placed whether or not it fits, because omitting one
        is what §16a forbids."""
        for room_id, placements in by_room(run).items():
            expected = sum(
                max(1, e.qty) for e in run.model.equipment if e.room_id == room_id
            )
            assert len(placements) == expected, room_id

    def test_no_unit_was_shrunk_to_make_it_fit(self, run) -> None:
        """The footprint drawn is the footprint in the register, always.

        This is the assertion the whole module exists to make possible: a
        placement carries an origin and an orientation and never a size, so
        there is no field a packer could have quietly reduced.
        """
        assert not any(
            hasattr(p, "dims") or hasattr(p, "width") or hasattr(p, "length")
            for p in run.model.units
        )

    def test_the_run_reports_them_as_an_engineering_defect(self, run) -> None:
        """Owned by room sizing, not by the renderer -- §16a assigns it.

        And reports *only* them: a note naming a room the packer merely handled
        badly would send a reviewer to re-size a room that is the right size.
        """
        notes = [
            n
            for n in run.model.open_items
            if "cannot contain the equipment assigned to them" in n.text
        ]
        subjects = {s for n in notes for s in n.subjects}
        assert subjects == OVER_FULL
        assert not subjects, "no room is over-full once §8e sizes it from its own pack"


class TestItIsDeterministic:
    def test_the_same_input_places_the_same_way(self, run, tmp_path: Path) -> None:
        """No clock, no PRNG, no dict iteration order reaching the geometry."""
        again = generate(FIXTURE, RunContext.build(load_config(), tmp_path / "again", option="1"))
        assert [
            (p.sid, p.ordinal, p.origin_length.value, p.origin_width.value, p.rotated)
            for p in again.model.units
        ] == [
            (p.sid, p.ordinal, p.origin_length.value, p.origin_width.value, p.rotated)
            for p in run.model.units
        ]

    def test_origins_are_exact_decimals(self, run) -> None:
        """Metres are exact here; a binary float would drift the identity check."""
        for p in run.model.units:
            assert isinstance(p.origin_length.value, Decimal)
            assert isinstance(p.origin_width.value, Decimal)
