"""§16e's annotation lane, and §16i's occlusion check reaching zero.

    Where a band at its minimum size would cover any part of a true-scale
    equipment footprint, its pictogram, its identifier or its dimension
    annotation, the band content is relocated to a leader callout in the
    annotation lane rather than the band being allowed to overlay it, and rather
    than the equipment being moved or resized.                          -- §16e

Both alternatives are closed by name, and §16a closes the third: a band "does
not reduce the drawing area available to equipment", so it cannot be handed room
the machines would otherwise have had.

**The count went 502, 482, 712, 502, 230, 158, 0.** Every step but the last was
a hypothesis about the drawing rather than a measurement of it -- bands would
help, an inset would help, the estimate was the cause. None was. What it turned
out to be was a rectangle: `CardPainter.paint` draws the spec card into
`placement.rect`, the room at true scale, and the lane was asking about
`placement.card`, the device band the row reserves for it. Two different
rectangles, one of them larger, so 158 rooms measured clear and were then drawn
over.

That is why `spec_layout` exists. One computation answers where a row lands, the
painter draws from it and the lane asks it, and the two can no longer hold
different opinions about the same card.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.model.enums import GateStatus
from pharma_layout.model.geometry import Rect
from pharma_layout.pipeline import RunContext, generate
from pharma_layout.render.canvas import LAYER
from pharma_layout.render.card import CardPainter
from pharma_layout.validate.gate import GateContext
from pharma_layout.validate.runner import run_gates

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"
GATE = "G41_PRE_RASTER_COMPLETENESS"


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("lane")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def report(model, sheets):
    ctx = RunContext.build(load_config(), Path("/nonexistent"))
    return run_gates(
        GateContext(model=model, sheets=sheets, config=ctx.config, formatter=ctx.formatter),
        severity_for=ctx.severity_for,
    )


def status(rep) -> GateStatus:
    return next(r.status for r in rep.results if r.gate_id == GATE)


def roles(run, role: str) -> list:
    return [e for s in run.sheets for e in s.ledger if e.role == role]


class TestNothingCoversAMachine:
    def test_the_gate_passes(self, run) -> None:
        assert status(report(run.model, run.sheets)) is GateStatus.PASS

    def test_and_it_had_something_to_check(self, run) -> None:
        """A drawing with no equipment would pass this vacuously."""
        assert len(roles(run, "EQUIPMENT_BODY")) > 40

    def test_measured_directly_rather_than_taken_from_the_gate(self, run) -> None:
        """The same question asked a second way, so a bug in the gate's own
        geometry cannot report success on its own behalf."""
        label = LAYER["EQUIPMENT_LABEL"]
        for sheet in run.sheets:
            bodies = [e for e in sheet.ledger if e.role.startswith("EQUIPMENT_BODY")]
            over = [e for e in sheet.ledger if e.layer > label and e.text]
            for body in bodies:
                for run_ in over:
                    a, b = body.rect, run_.rect
                    assert (
                        a.right.value <= b.x.value
                        or b.right.value <= a.x.value
                        or a.bottom.value <= b.y.value
                        or b.bottom.value <= a.y.value
                    ), f"{run_.role} {run_.text!r} covers {body.owner_id}"


class TestTheLaneCarriesWhatItTook:
    def test_a_relocated_room_appears_in_the_lane(self, run) -> None:
        assert roles(run, "CALLOUT_ID"), "no room was relocated at all"
        assert roles(run, "ANNOTATION_LANE"), "callouts exist with no lane to sit in"

    def test_each_callout_has_a_leader_back_to_its_room(self, run) -> None:
        ids = {e.owner_id for e in roles(run, "CALLOUT_ID")}
        leaders = {e.owner_id for e in roles(run, "CALLOUT_LEADER")}
        assert ids == leaders

    def test_the_content_keeps_its_own_roles(self, run) -> None:
        """§16e relocates the band, not the meaning. A callout that renamed what
        it carried would leave every gate looking for a field reporting it
        missing -- which is what the first version did, and G17, G29 and G40 all
        failed at once and were right to.
        """
        relocated = {e.owner_id for e in roles(run, "CALLOUT_ID")}
        for role in ("ROOM_DIM", "ZONE_CLASS_TEXT"):
            owners = {e.owner_id for e in roles(run, role)}
            assert relocated <= owners, role

    def test_a_relocated_card_keeps_its_boundary(self, run) -> None:
        """§16e(c)'s critical zone belongs to the room, not to its band. A
        boundary drawn in a lane would be a boundary around nothing.

        Which rooms have one is asked of `CardPainter.critical_of`, the rule the
        drawing itself uses. Re-deriving it here from the two class fields gave
        a different answer and failed on every room -- a test that invents its
        own definition of the thing it is checking is testing the definition.
        """
        expected = {
            r.room_id for r in run.model.rooms if CardPainter.critical_of(r) is not None
        }
        assert expected, "the fixture holds no local critical zone"
        drawn = {e.owner_id for e in roles(run, "CRITICAL_ZONE")}
        assert expected <= drawn


class TestItCanFail:
    def test_a_band_forced_back_over_its_equipment_fails(self, run) -> None:
        """The state the lane exists to prevent, reproduced in the ledger."""
        sheet = next(s for s in run.sheets if any(e.role == "EQUIPMENT_BODY" for e in s.ledger))
        body = next(e for e in sheet.ledger if e.role == "EQUIPMENT_BODY")
        forced = (
            *sheet.ledger,
            replace(
                next(e for e in sheet.ledger if e.role == "CARD_TEXT"),
                rect=Rect(body.rect.x, body.rect.y, body.rect.width, body.rect.height),
            ),
        )
        assert status(report(run.model, (replace(sheet, ledger=forced),))) is GateStatus.FAIL
