"""A room is sized from the arrangement that will be drawn in it.

    compute an analytic lower bound for each axis from the packed arrangement,
    construct the candidate at that bound                                -- §8e

Rooms were sized from `dimensions.shelf_pack`, which packs footprints into a
free rectangle and chooses its own shelf width, while equipment was placed by a
pack constrained to the room's length. The two agreed on area and not on shape,
which is the failure §8e names in as many words: "A room is not permitted to
pass merely because total equipment area is less than room area."

Measured before this: five rooms overflowing on the supplied matrix and every
one of them on depth. `R-01` was sized 5.1 x 3.8 for an arrangement the placer
draws at 5.0 x 7.5.

**The fixed point is one pass, not a search.** Widening the span can only make a
shelf pack shallower -- `test_a_narrower_span_is_never_shallower` in
`test_shelf_extent.py` is that property -- so the length is settled first,
independently of depth, and the depth is then computed once at that final
length. The room is sized for the *unturned* pack, which is the orientation the
placer prefers, so the arrangement it is sized for is the arrangement it gets.

This is §8e's first step and not §8e: nothing here contracts an axis or proves
the next smaller increment fails. A room sized this way holds what it holds and
is not proven minimal, which is the safe direction -- an oversized room is a
costed inefficiency and an undersized one is a facility that cannot be built.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.derive.placement import unplaceable
from pharma_layout.derive.shelves import extent, order
from pharma_layout.pipeline import RunContext, generate

FIXTURES = (
    Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx",
    Path(__file__).parent / "fixtures" / "equipment_matrix_reference.xlsx",
)


@pytest.fixture(scope="module", params=[p.name for p in FIXTURES])
def run(request, tmp_path_factory: pytest.TempPathFactory):
    path = next(p for p in FIXTURES if p.name == request.param)
    if not path.is_file():
        pytest.skip(f"{path.name} is not tracked here")
    out = tmp_path_factory.mktemp("holds")
    return generate(path, RunContext.build(load_config(), out, option="1"))


class TestEveryRoomHoldsWhatIsDrawnInIt:
    def test_no_unit_reaches_outside_its_own_room(self, run) -> None:
        """The whole point of sizing from the packed arrangement.

        Read from `model.units`, which is where the equipment placements live;
        `model.placements()` is the *rooms* on their sheets, and asking it this
        question returned a `Placement` with no `sid` on it.
        """
        assert unplaceable(run.model.rooms, run.model.equipment, run.model.units) == ()

    def test_the_containment_gate_agrees(self, run) -> None:
        """Read from the gate as well as from the model, because the gate is
        what a reviewer sees and the two must not be able to disagree."""
        result = next(
            r for r in run.validation.results if r.gate_id == "G37_EQUIPMENT_CONTAINED"
        )
        escaped = next(e for e in result.evidence if e.metric == "escaped")
        assert escaped.observed == "0", escaped.subjects

    def test_rooms_are_not_padded_beyond_the_arrangement_they_hold(self, run) -> None:
        """A floor, not a licence.

        Measured against the packed extent *plus the stated circulation
        allowance*, and both corrections came from the test failing.

        Bare body area was the first yardstick and it is the wrong one: a
        0.7 x 0.7 m machine is half a square metre and the ratio is twenty-four
        before anything has gone wrong. A multiple of the pack was the second,
        and `R-03` failed it at 4.17x while being exactly what the formula asks
        for -- a 2.5 x 1.5 m arrangement in 15.64 m2, which is the pack plus the
        12 m2 every room carries for personnel circulation.

        So the allowances are read from the configuration they are stated in
        rather than absorbed into a magic multiple, and what is left over is
        padding. `R-05` needed the second of them: 23.94 m2 for a 2.5 x 1.5 m
        arrangement is the pack, the circulation allowance and a process buffer,
        every one of which the configuration states.
        """
        config = load_config()
        circulation = config.decimal("dimensions.personnel_circulation_buffer_m2")
        # Both allowances the formula may add, read from where they are stated.
        # The largest process buffer rather than the one that matched: the test
        # is a ceiling on unexplained growth, not a re-derivation of the sizing.
        process = max(
            Decimal(str(rule.get("value", 0)))
            for rule in config.rules("dimensions.process_buffer_by_pattern")
        )
        oversized = []
        for room in run.model.rooms:
            items = [e for e in run.model.equipment if e.room_id == room.room_id]
            if not items:
                continue
            boxes = order(
                tuple(
                    (e.dims.length.value, e.dims.width.value)
                    for e in items
                    for _ in range(max(1, e.qty))
                )
            )
            along, depth = extent(room.dims.length.value, boxes, turn_first=False)
            allowed = along * depth + circulation + process + Decimal(2)
            if along and depth and room.dims.area.value > allowed:
                oversized.append(
                    f"{room.room_id}: {room.dims.area.value} m2 room for a "
                    f"{along} x {depth} m arrangement"
                )
        assert oversized == []
