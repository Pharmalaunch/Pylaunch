"""§16b: what the drawing owed, fixed before any of it was drawn.

    Before any drawing object is created, Module 2E constructs the Drawing
    Element Manifest from the approved package ... so that every required count
    was fixed before any drawing object existed and no count can be derived from
    what happened to be drawn.                                          -- §16b

The required set is built from the approved model, which is not the drawing, so
the property the clause protects holds. It is not the whole of §16b -- that also
requires the renderer to *iterate* the manifest and forbids any drawing object
created by another path, which is an inversion of the renderer rather than an
addition to it.

**The structural records are what counting alone cannot do.** §16b: "A
count-based gate alone cannot protect a lane whose content set is empty, because
a required count of zero is trivially satisfied by rendering nothing." Neither
mandatory lane had a drawn object of its own before this: both existed only as
their children, so a facility resolving no utility elements would have drawn no
Bottom Utility Row and twenty-nine gates would have called it perfect -- while
§16 holds that neither row "may be reduced, clipped or dropped".
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.model.enums import GateStatus
from pharma_layout.pipeline import RunContext, generate
from pharma_layout.render.manifest import STRUCTURAL, manifest_for
from pharma_layout.validate.gate import GateContext
from pharma_layout.validate.runner import run_gates

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"
GATE = "G40_DRAWING_MANIFEST"


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("manifest")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def report(model, sheets):
    ctx = RunContext.build(load_config(), Path("/nonexistent"))
    return run_gates(
        GateContext(model=model, sheets=sheets, config=ctx.config, formatter=ctx.formatter),
        severity_for=ctx.severity_for,
    )


def status(rep) -> GateStatus:
    return next(r.status for r in rep.results if r.gate_id == GATE)


class TestTheManifestIsBuiltFromTheModel:
    def test_it_names_every_room(self, run) -> None:
        records = {r.category: r for r in manifest_for(run.model).records}
        assert records["room_card"].required == len(run.model.rooms)

    def test_it_names_every_physical_unit_not_every_register_row(self, run) -> None:
        records = {r.category: r for r in manifest_for(run.model).records}
        expected = sum(max(1, e.qty) for e in run.model.equipment)
        assert records["equipment_footprint"].required == expected
        assert expected > len(run.model.equipment), "the fixture must install a multiple"

    def test_the_three_structural_records_are_unconditional(self, run) -> None:
        """§16b writes them "on every run irrespective of how many children they
        resolve"."""
        records = {r.category: r for r in manifest_for(run.model).records}
        for name in STRUCTURAL:
            assert records[name].required == 1, name


class TestTheDrawingSatisfiesIt:
    def test_it_passes(self, run) -> None:
        assert status(report(run.model, run.sheets)) is GateStatus.PASS

    def test_both_mandatory_lanes_are_drawn_objects(self, run) -> None:
        """Not merely their contents. This is the defect §16b describes."""
        lanes = {
            str(e.owner_id)
            for s in run.sheets
            for e in s.ledger
            if e.role == "SITE_LANE"
        }
        assert lanes == {"CONTEXT_STRIP", "UTILITY_ROW"}


class TestItCanFail:
    def test_a_missing_card_is_reported(self, run) -> None:
        sheet = next(s for s in run.sheets if any(e.role == "CARD_FILL" for e in s.ledger))
        dropped = tuple(e for e in sheet.ledger if e.role != "CARD_FILL")
        assert status(report(run.model, (replace(sheet, ledger=dropped),))) is GateStatus.FAIL

    def test_a_mandatory_lane_that_was_never_drawn_is_reported(self, run) -> None:
        """The case a count of zero satisfies and a structural record does not."""
        sheet = next(s for s in run.sheets if any(e.role == "SITE_LANE" for e in s.ledger))
        dropped = tuple(e for e in sheet.ledger if e.role != "SITE_LANE")
        rep = report(run.model, (replace(sheet, ledger=dropped),))
        result = next(r for r in rep.results if r.gate_id == GATE)
        assert result.status is GateStatus.FAIL
        missing = next(e for e in result.evidence if e.metric == "structural_missing")
        assert missing.observed == "2"


class TestTheFileAndTheLedgerAgreeOnEveryElement:
    """§16k asks for "a deterministic element-count manifest derived from the
    vector composition". Every gate here reads the ledger -- what the renderer
    says it drew -- and those turned out to be two documents.

    Measured when this was written: 10,092 drawable elements in the emitted
    floor plan against 10,063 ledger primitives. The twenty-eight were route
    casings, strokes in the page-ground colour at layers 70, 72 and 80, painted
    over equipment bodies at layer 50. The twenty-ninth is the canvas ground,
    which is beneath everything and can occlude nothing.
    """

    TAGS = ("rect", "path", "text", "circle", "ellipse")

    def test_nothing_is_drawn_that_no_ledger_entry_claims(self, run) -> None:
        svg = Path(run.sheets[0].path).read_text(encoding="utf-8")
        drawn = sum(svg.count(f"<{tag}") for tag in self.TAGS)
        claimed = sum(e.primitive_count for s in run.sheets for e in s.ledger)
        assert drawn - 1 == claimed, "one canvas ground, and every other element claimed"

    def test_the_casings_are_among_what_the_ledger_claims(self, run) -> None:
        """Named rather than counted: a count that happened to balance without
        them would satisfy the identity above and prove nothing about them."""
        casings = [
            e for s in run.sheets for e in s.ledger if e.role.endswith("_CASING")
        ]
        assert casings, "the tracked facility draws routes, and every route is cased"
        assert {e.role for e in casings} <= {"FLOW_LEG_CASING", "TRUCK_ROUTE_CASING"}
