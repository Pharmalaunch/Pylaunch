"""The legend stays inside its own frame, and something checks that it does.

Three tables on this sheet set type into a fixed box. The card's containment
has been gated since M0 and the schedule's since the product names overran it.
The legend's was not gated at all, and it had the same defect: labels were
drawn as one unwrapped run at one row per entry, so a description longer than
its column ran out through the right-hand rule -- three hundred and sixty units
past the box on every tracked fixture -- and the rows a wrapped label would
have needed were taken by the next section's heading.

Both halves are fixed here: the label wraps to what its column leaves after the
sample, and a section costs the rows its lines take rather than one per entry.
The gate is what keeps them fixed.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.model.geometry import Rect
from pharma_layout.model.units import Units
from pharma_layout.pipeline import RunContext, generate
from pharma_layout.validate.gate import GateContext, GateStatus
from pharma_layout.validate.runner import run_gates

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"

GATE = "G34_LEGEND_CONTAINMENT"


def u(value: int) -> Units:
    return Units(Decimal(value))


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("legend")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def report(model, sheets):
    ctx = RunContext.build(load_config(), Path("/nonexistent"))
    return run_gates(
        GateContext(model=model, sheets=sheets, config=ctx.config, formatter=ctx.formatter),
        severity_for=ctx.severity_for,
    )


def status(rep, gate_id: str = GATE) -> GateStatus:
    return next(r.status for r in rep.results if r.gate_id == gate_id)


def legend_sheet(run):
    """The sheet carrying the legend box, whichever of the set that is."""
    for sheet in run.sheets:
        if any(e.role == "LEGEND_BOX" for e in sheet.ledger):
            return sheet
    raise AssertionError("no sheet draws a legend box")


class TestTheLegendAsDrawn:
    def test_it_passes(self, run) -> None:
        assert status(report(run.model, run.sheets)) is GateStatus.PASS

    def test_and_not_vacuously(self, run) -> None:
        """A legend with no type in it would pass this gate trivially."""
        runs = [e for e in legend_sheet(run).ledger if e.role == "LEGEND_LABEL"]
        assert len(runs) > 20

    def test_at_least_one_label_actually_wrapped(self, run) -> None:
        """Otherwise the wrapping is untested and the pass proves only brevity.

        Two labels on the tracked fixtures are longer than the column they land
        in -- the double-leaf note, which is built from config, and the
        delivery mark's description. If neither wraps, either the limit is
        wrong or the labels were quietly shortened instead of being fixed.
        """
        labels = [e for e in legend_sheet(run).ledger if e.role == "LEGEND_LABEL"]
        # A wrapped label puts a second run at the same left edge, one row down,
        # so more runs than distinct left edges means at least one continued.
        edges = {e.rect.x.value for e in labels}
        assert len(labels) > len(edges), "no column holds a continuation line"
        rows = {(e.rect.x.value, e.rect.y.value) for e in labels}
        assert len(rows) == len(labels), "two runs share a row and a column"


class TestTheGateCanFail:
    """A gate that cannot fail is decoration, and this one guards a real defect."""

    def test_it_catches_a_label_run_out_through_the_side(self, run) -> None:
        """The defect as it shipped: the label wider than the box it sits in."""
        sheet = legend_sheet(run)
        spilled = tuple(
            replace(e, rect=Rect(e.rect.x, e.rect.y, e.rect.width + u(400), e.rect.height))
            if e.role == "LEGEND_LABEL"
            else e
            for e in sheet.ledger
        )
        rep = report(run.model, (replace(sheet, ledger=spilled),))
        assert status(rep) is GateStatus.FAIL

    def test_it_catches_a_section_drawn_over_the_one_above(self, run) -> None:
        """The other half: rows reserved per entry rather than per line.

        Reproduced by dropping every label onto one row, which is what a
        section whose reserve was one row short does to the rows below it.
        """
        sheet = legend_sheet(run)
        labels = [e for e in sheet.ledger if e.role == "LEGEND_LABEL"]
        assert labels
        y = labels[0].rect.y
        stacked = tuple(
            replace(e, rect=Rect(e.rect.x, y, e.rect.width, e.rect.height))
            if e.role == "LEGEND_LABEL"
            else e
            for e in sheet.ledger
        )
        rep = report(run.model, (replace(sheet, ledger=stacked),))
        assert status(rep) is GateStatus.FAIL

    def test_it_catches_a_run_below_the_foot(self, run) -> None:
        """The box computes its own depth; a wrong reserve pushes type out of it."""
        sheet = legend_sheet(run)
        sunk = tuple(
            replace(e, rect=Rect(e.rect.x, e.rect.y + u(4000), e.rect.width, e.rect.height))
            if e.role == "LEGEND_NOTE"
            else e
            for e in sheet.ledger
        )
        rep = report(run.model, (replace(sheet, ledger=sunk),))
        assert status(rep) is GateStatus.FAIL
