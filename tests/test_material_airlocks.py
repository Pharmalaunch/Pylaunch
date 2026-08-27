"""§8d-9: material does not travel through the gowning room.

    Personnel and materials do not share a transition element by default;
    material uses a separate validated material-transfer control unless the
    input explicitly establishes a compliant combined arrangement.       -- §8d

This build generated personnel change rooms and nothing else, so every material
crossing a cleanliness boundary went through a gowning room by omission -- the
combined arrangement §8d permits only where "the input explicitly establishes"
it, established by no input and stated nowhere.

It is a separate `RoomKind` rather than another change room. A material airlock
is not a change room with different text on it: it carries no gowning sequence,
no male and female compartments, and none of the personnel-transition semantics
that `RoomKind.CHANGE` already means to the contamination-control strategy, the
adjacency matrix and the room data sheets. Giving it that kind would have let it
inherit every one of them silently.

The reference facility carries one per boundary -- `T-003`, `T-010`, `T-014` --
beside each personnel change.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.model.enums import RoomKind
from pharma_layout.pipeline import RunContext, generate

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("airlocks")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def changes(run):
    return [r for r in run.model.rooms if r.kind is RoomKind.CHANGE]


def airlocks(run):
    return [r for r in run.model.rooms if r.kind is RoomKind.AIRLOCK]


class TestEveryCrossingHasAMaterialRoute:
    def test_the_fixture_crosses_a_boundary(self, run) -> None:
        """The premise, so a facility with no boundary cannot pass vacuously."""
        assert changes(run), "the fixture resolves no cleanliness boundary"

    def test_one_material_airlock_per_personnel_transition(self, run) -> None:
        assert len(airlocks(run)) == len(changes(run))

    def test_they_serve_the_same_boundaries(self, run) -> None:
        """Not merely the same count -- the same crossings. A facility with an
        airlock on one boundary and none on another is the defect."""
        assert {r.boundary for r in airlocks(run)} == {r.boundary for r in changes(run)}

    def test_an_airlock_is_not_a_change_room(self, run) -> None:
        """§8d-10's gowning sequence, male and female compartments and the
        personnel semantics that ride on `CHANGE` belong to one of these and
        not the other."""
        assert not [r for r in airlocks(run) if r.kind is RoomKind.CHANGE]
        for room in airlocks(run):
            assert "change" not in room.name.casefold(), room.name

    def test_each_names_the_boundary_it_serves(self, run) -> None:
        for room in airlocks(run):
            assert room.boundary is not None
            lower, upper = room.boundary
            assert lower.label in room.name and upper.label in room.name, room.name


class TestTheyAreFacilityRoomsNotMatrixRooms:
    def test_they_carry_no_source_record(self, run) -> None:
        """Generated at facility level, like every other transition."""
        assert all(not r.records for r in airlocks(run))

    def test_traceability_still_passes(self, run) -> None:
        """A new untraceable kind that nothing exempts would fail G11 -- which
        is what stops "untraceable and unlabelled" from passing."""
        result = next(r for r in run.validation.results if r.gate_id == "G11_TRACEABILITY")
        assert result.status.value == "PASS", result.narrative
