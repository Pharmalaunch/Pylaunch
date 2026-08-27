"""§8d-12: an egress chain a reader can tell from the ingress one.

    For every suite whose Room Background Classification is one of the two most
    stringent grade levels, generate a separate egress transition chain in
    addition to the ingress chain, with its own two-sided adjacency, its own
    doors and its own pressure relationships, arranged so the egress chain
    cannot serve as an uncontrolled entry route.                        -- §8d

`change_rooms.boundary_key = "directed"` makes the two chains, and made them
indistinguishable: both took `change_rooms.name_template`, so a facility drew
`Change Room (Grade C to Grade A)` twice with nothing on either saying which was
the way in. The entry and exit templates existed and were reachable only through
`split_on_containment`, which is a different question about a different kind of
boundary.

An arrangement "cannot serve as an uncontrolled entry route" is a property a
reviewer checks on the drawing. A drawing that will not say which chain is which
cannot be checked at all -- and two rooms of one name is the shape of defect
this repository keeps finding: not a wrong drawing, a plausible one.

The reference facility states it outright: `T-001 Personnel Change C to B
(Ingress)` beside `T-002 Personnel De-gowning ... EGRESS`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.pipeline import RunContext, generate

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"


@pytest.fixture(scope="module")
def directed(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    config = load_config(set_overrides=['change_rooms={"boundary_key":"directed"}'])
    out = tmp_path_factory.mktemp("directed")
    return generate(FIXTURE, RunContext.build(config, out, option="1"))


def transitions(run):
    return [r for r in run.model.rooms if "CHANGE" in str(r.kind)]


class TestADirectedPairIsTwoDistinguishableChains:
    def test_the_fixture_makes_both_chains(self, directed) -> None:
        """The premise. Without two chains there is nothing to tell apart."""
        pairs = [r.boundary for r in transitions(directed)]
        assert len(pairs) > len(set(pairs)), "no boundary produced a directed pair"

    def test_no_two_transitions_share_a_name(self, directed) -> None:
        names = [r.name for r in transitions(directed)]
        assert len(names) == len(set(names)), sorted(names)

    def test_each_chain_says_which_way_it_runs(self, directed) -> None:
        """Not merely distinct -- legible. A reviewer reads the card, and the
        card has to name the direction rather than a disambiguating suffix."""
        for room in transitions(directed):
            assert any(
                word in room.name.casefold() for word in ("entry", "exit")
            ), room.name


class TestTheUndirectedDefaultIsUnchanged:
    def test_one_transition_per_boundary_and_it_keeps_its_name(
        self, tmp_path: Path
    ) -> None:
        """The directed fix must not rename the posture nobody switched."""
        if not FIXTURE.is_file():
            pytest.skip(f"{FIXTURE.name} is not tracked here")
        run = generate(FIXTURE, RunContext.build(load_config(), tmp_path, option="1"))
        rooms = transitions(run)
        assert rooms, "the fixture crosses a cleanliness boundary"
        assert all(r.name.startswith("Change Room (") for r in rooms), [
            r.name for r in rooms
        ]
        assert len({r.boundary for r in rooms}) == len(rooms)
