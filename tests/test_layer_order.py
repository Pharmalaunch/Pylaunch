"""§16d: the order mandatory information is drawn in, and a check that it held.

    Render in this deterministic order so that mandatory information cannot be
    obscured                                                            -- §16d

The `LAYER` table always encoded that order and nothing ever asserted it still
did. When this gate was first run it found **five inversions at once**: the
critical-zone overlay above the doors, the doors above the equipment, the room
annotation bands below the doors, the vehicle routes below both flows, and the
equipment identifiers sharing their bodies' rank instead of following them.

Every one of those ranks had been chosen sensibly and locally, by somebody
reasoning about what ought to sit above what -- including the `EQUIPMENT` rank,
which this author picked two commits earlier without reading the clause that
already said. That is the failure mode: not a wrong decision, but a decision
taken where a decision was not needed.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.model.enums import GateStatus
from pharma_layout.pipeline import RunContext, generate
from pharma_layout.render.canvas import LAYER
from pharma_layout.validate.gate import GateContext
from pharma_layout.validate.runner import run_gates

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"
GATE = "G39_LAYER_ORDER"


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("layers")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def report(model, sheets):
    ctx = RunContext.build(load_config(), Path("/nonexistent"))
    return run_gates(
        GateContext(model=model, sheets=sheets, config=ctx.config, formatter=ctx.formatter),
        severity_for=ctx.severity_for,
    )


def status(rep) -> GateStatus:
    return next(r.status for r in rep.results if r.gate_id == GATE)


class TestTheDrawingFollowsTheClause:
    def test_it_passes(self, run) -> None:
        assert status(report(run.model, run.sheets)) is GateStatus.PASS

    def test_and_it_checked_a_useful_number_of_pairs(self, run) -> None:
        """A gate that found two comparable roles would pass on anything."""
        result = next(r for r in report(run.model, run.sheets).results if r.gate_id == GATE)
        pairs = next(e for e in result.evidence if e.metric == "pairs")
        assert int(pairs.observed) >= 8

    def test_the_five_orderings_it_was_written_for(self) -> None:
        """Named individually, because a table of ranks reads as arbitrary and
        each of these is a sentence in §16d."""
        assert LAYER["CRITICAL"] < LAYER["DOOR"], "critical-zone overlays before doors"
        assert LAYER["DOOR"] < LAYER["EQUIPMENT"], "doors before equipment bodies"
        assert LAYER["EQUIPMENT"] < LAYER["EQUIPMENT_LABEL"], "bodies before identifiers"
        assert LAYER["EQUIPMENT_LABEL"] < LAYER["CARD_TEXT"], "identifiers before annotation"
        assert LAYER["FLOW_PERSONNEL"] < LAYER["ROUTE"], "personnel flow before vehicle routes"


class TestItCanFail:
    def test_equipment_lifted_over_the_annotation_bands_fails(self, run) -> None:
        """§16d read backwards: "later layers may not erase or cover mandatory
        earlier engineering content", and a body over a room's own identity is
        exactly that."""
        sheet = next(s for s in run.sheets if any(e.role == "EQUIPMENT_BODY" for e in s.ledger))
        lifted = tuple(
            replace(e, layer=LAYER["TITLE"]) if e.role == "EQUIPMENT_BODY" else e
            for e in sheet.ledger
        )
        assert status(report(run.model, (replace(sheet, ledger=lifted),))) is GateStatus.FAIL

    def test_a_door_drawn_over_its_own_equipment_fails(self, run) -> None:
        sheet = next(s for s in run.sheets if any(e.role == "EQUIPMENT_BODY" for e in s.ledger))
        sunk = tuple(
            replace(e, layer=LAYER["SHEET"]) if e.role == "EQUIPMENT_BODY" else e
            for e in sheet.ledger
        )
        assert status(report(run.model, (replace(sheet, ledger=sunk),))) is GateStatus.FAIL
