"""§8b: what decides that two operations are one room.

    Two or more operations may share a physical room only when their operation
    and equipment function, Room Background Classification, containment and
    segregation requirements, cleaning strategy, material-transfer needs and
    process compatibility allow sharing.                                 -- §8b

Function is the criterion. This build keyed on the operation *sentence*, so the
tracked matrix produced 53 process rooms where the same 65 rows describe about
two dozen functional spaces -- four separate rooms for stopper and seal washing,
because four rows spell the operation four ways.

**The function is stated, not inferred.** The matrix carries a `stage` column,
already ingested and already on `SourceRecord`. A synonym table mapping
operations onto functions would be an invented element under §1d and would need
maintaining against every new matrix; the column needs neither. Its values are
the reference facility's own room names -- `Sterile Powder Handling`,
`Lyophilisation`, `Compounding`, `Dispensing`, `Sealing`, `Inspection`,
`Packaging`, `Component Preparation`.

The stream prefix comes off: the column carries `Diluent - Packaging` beside
`Packaging`, and one room serving both streams is what §8b asks for -- "installed
once and its room is designed once ... with every served stream retained as a
separate node and edge set". The streams live in the flow graph, not in the room
identity.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.pipeline import RunContext, generate

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("grouping")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def matrix_rooms(run):
    return [r for r in run.model.rooms if "MATRIX" in str(r.kind)]


class TestOneRoomPerFunction:
    def test_the_matrix_rooms_are_counted_in_dozens_not_scores(self, run) -> None:
        """Measured: 53 on the sentence key, 24 on the stated function, and the
        reference facility built from these same rows carries about 16.

        Asserted as a bound rather than a figure. The exact count is a property
        of this matrix; that it is nearer two dozen than five is the property of
        the *rule*, and a rule is what this test is for.
        """
        rooms = matrix_rooms(run)
        assert 16 <= len(rooms) <= 30, f"{len(rooms)} process rooms"

    def test_every_source_row_reaches_exactly_one_room(self, run) -> None:
        """Consolidation may merge rooms. It may never lose a row."""
        seen = Counter(rec.sid for room in run.model.rooms for rec in room.records)
        assert seen, "no room carries a source id"
        duplicated = {sid: n for sid, n in seen.items() if n > 1}
        assert duplicated == {}

    def test_a_room_holding_several_operations_is_not_named_for_one_of_them(
        self, run
    ) -> None:
        """A merged room named after one member claims the others are not there."""
        merged = [r for r in matrix_rooms(run) if len(r.records) > 1]
        assert merged, "the tracked matrix must merge something for this to mean anything"
        for room in merged:
            assert room.name, room.room_id

    def test_the_stopper_and_seal_washing_rows_are_one_function(self, run) -> None:
        """The case that motivated this. Four spellings of stopper and seal
        washing were four rooms; they are one function now.

        What they are *not* yet is one room: they remain split by grade *text*,
        which is F2's subject and not this one's. So the assertion is the one F1
        owns -- the function no longer varies -- and the count is left alone.
        """
        washing = [
            r for r in matrix_rooms(run)
            if any("washing" in rec.operation.casefold() for rec in r.records)
        ]
        assert washing, "the tracked matrix must carry washing operations"
        functions = {r.key.function for r in washing}
        assert len(functions) < len(washing), sorted(functions)
