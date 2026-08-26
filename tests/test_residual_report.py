"""§16l, measured where it can be and gated where it cannot.

    Any visually substantial blank area bounded by room, corridor, building or
    block lines must map to exactly one approved physical record or to the union
    of smaller approved records.                                        -- §16l

**Reported, not gated, and the distinction is the point.** A gate has to be able
to tell a facility that satisfies it from one that does not. This build has no
vocabulary in which any facility could satisfy §16l: there is no wall record, no
residual-area record, and no §8e-2 residual space audit, so every void is
unmapped by construction. A blocking gate that can only ever return one answer
is a constant wearing a check's clothes.

That is the same reasoning that left §16a's nested-containment invariant
unwritten while no sub-assembly exists, and it is the mirror of the rule this
project already keeps: a suite where nothing has ever failed is indistinguishable
from one that cannot fail, and so is a check that has never passed.

Measured: 35.6% of the supplied facility's envelope and 31.2% of the equipment
one. That is the space between cards in a row, the slack a row leaves at its
end, and the depth a shallow room leaves under the deepest reserve in its row.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.pipeline import RunContext, generate

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("residual")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def note(run):
    found = [n for n in run.model.open_items if "maps to no record in the model" in n.text]
    assert found, "the residual figure is not reported at all"
    return found[0]


class TestTheFigureIsReported:
    def test_a_reviewer_is_told(self, run) -> None:
        assert note(run).subjects == ("B1",)

    def test_it_names_the_clause_and_the_engine_that_would_close_it(self, run) -> None:
        """An open item that does not say what would resolve it is a complaint."""
        assert "16l" in note(run).spec_ref
        assert "8e-2" in note(run).spec_ref

    def test_the_figure_is_the_one_the_geometry_gives(self, run) -> None:
        """Recomputed here from the placements rather than read back, so the
        note and the drawing cannot drift into disagreeing."""
        building = run.model.buildings[0]
        envelope = building.envelope.width.value * building.envelope.height.value
        mapped = (
            sum(p.rect.width.value * p.rect.height.value for p in building.placements)
            + sum(c.band.width.value * c.band.height.value for c in building.corridors)
            + sum(z.band.width.value * z.band.height.value for z in building.zone_runs)
        )
        share = ((envelope - mapped) * Decimal(100) / envelope).quantize(Decimal("0.1"))
        assert f"{share}%" in note(run).text

    def test_it_is_substantial_enough_to_be_worth_saying(self, run) -> None:
        """A note about 0.2% would be noise. This is a third of the building,
        and if it ever falls below a few per cent the note should go rather
        than shrink into something a reviewer learns to skip.
        """
        building = run.model.buildings[0]
        envelope = building.envelope.width.value * building.envelope.height.value
        mapped = (
            sum(p.rect.width.value * p.rect.height.value for p in building.placements)
            + sum(c.band.width.value * c.band.height.value for c in building.corridors)
            + sum(z.band.width.value * z.band.height.value for z in building.zone_runs)
        )
        assert (envelope - mapped) * Decimal(100) / envelope > Decimal(5)


class TestItDoesNotBlock:
    def test_the_run_still_releases(self, run) -> None:
        """§16l's blocking form waits for records that would give it a subject."""
        assert [r.gate_id for r in run.validation.blocking] == []
