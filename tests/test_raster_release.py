"""§16k: rasterisation succeeding is not the same as the drawing surviving it.

    After rasterisation, confirm that the raster exists, is non-empty, includes
    the complete composition bounds ... Compare a deterministic element-count
    manifest derived from the vector composition with the approved publication
    package and with the rasterized content bounds; rasterisation success alone
    is not a release criterion.                                         -- §16k

The clause could not be implemented before this, for a structural reason rather
than a hard one: rasterisation happened inside ``report()``, which runs *after*
the gates, so there was no moment at which a post-raster check could execute.
§16h already said what shape the fix takes -- the raster "is written once,
closed, reopened and verified" -- so the write moved ahead of validation and
became a step with a record, and the gates were handed it.

**What the gate reads, and from where.** The raster side comes from the record,
which is what the writer saw when it reopened the file it had just written. The
composition side is read from the emitted SVG rather than from the ledger,
because §16k asks for a manifest "derived from the vector composition" and the
ledger is what the renderer *says* it drew. Those were two documents until
`80efd3f`; nothing but reading the file could have told anyone.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.model.enums import GateStatus
from pharma_layout.pipeline import RunContext, generate
from pharma_layout.validate.gate import GateContext
from pharma_layout.validate.runner import run_gates

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"
GATE = "G42_RASTER_RELEASE"


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    if not FIXTURE.is_file():
        pytest.skip(f"{FIXTURE.name} is not tracked here")
    out = tmp_path_factory.mktemp("release")
    return generate(FIXTURE, RunContext.build(load_config(), out, option="1"))


def report(model, sheets, rasters):
    ctx = RunContext.build(load_config(), Path("/nonexistent"))
    return run_gates(
        GateContext(
            model=model,
            sheets=sheets,
            config=ctx.config,
            formatter=ctx.formatter,
            rasters=rasters,
        ),
        severity_for=ctx.severity_for,
    )


def status(rep) -> GateStatus:
    return next(r.status for r in rep.results if r.gate_id == GATE)


def evidence(rep, metric):
    result = next(r for r in rep.results if r.gate_id == GATE)
    return next(e for e in result.evidence if e.metric == metric)


class TestTheRasterIsWrittenBeforeTheGatesRun:
    def test_the_run_carries_what_it_rasterised(self, run) -> None:
        assert run.rasters, "the default `output.emit` asks for a raster"

    def test_the_record_is_what_the_writer_read_back(self, run) -> None:
        """§16h: "written once, closed, reopened and verified". A record filled
        in from what was about to be written proves nothing about the file."""
        for raster in run.rasters:
            assert Path(raster.path).stat().st_size == raster.byte_count

    def test_it_sits_beside_its_own_vector(self, run) -> None:
        for raster in run.rasters:
            assert Path(raster.vector).with_suffix(".png") == Path(raster.path)

    def test_one_raster_per_drawing_not_one_per_sheet(self, run) -> None:
        """Eight pages of a split File 2 are one artifact, and rasterising it
        eight times would write the same bytes eight times."""
        assert len(run.rasters) == len({s.path for s in run.sheets})


class TestTheReleaseGatePasses:
    def test_on_the_tracked_facility(self, run) -> None:
        assert status(report(run.model, run.sheets, run.rasters)) is GateStatus.PASS

    def test_the_composition_is_fully_accounted_for(self, run) -> None:
        """One element is unclaimed by construction -- the canvas ground, which
        is the whole sheet in the paper colour beneath every layer."""
        rep = report(run.model, run.sheets, run.rasters)
        assert evidence(rep, "unclaimed").observed == "0"

    def test_it_is_not_applicable_when_no_raster_was_asked_for(self, run) -> None:
        """`output.emit` without `raster` is a legitimate run, not a failure."""
        rep = report(run.model, run.sheets, ())
        assert status(rep) is GateStatus.NOT_APPLICABLE


class TestTheReleaseGateCanFail:
    def test_a_raster_missing_the_foot_of_the_sheet_is_reported(self, run) -> None:
        """The characteristic rasteriser defect: it succeeds, and returns a
        picture of the top of the drawing."""
        cropped = replace(run.rasters[0], height_px=run.rasters[0].height_px // 2)
        assert status(report(run.model, run.sheets, (cropped,))) is GateStatus.FAIL

    def test_an_empty_raster_is_reported(self, run) -> None:
        assert status(report(run.model, run.sheets, (replace(run.rasters[0], byte_count=0),)))\
            is GateStatus.FAIL

    def test_an_element_no_ledger_entry_claims_is_reported(self, run) -> None:
        """§16k's own sentence: the count comes from the composition, so an
        object the renderer drew by another path is what it catches."""
        sheet = next(s for s in run.sheets if any(e.role == "CARD_FILL" for e in s.ledger))
        thinned = tuple(e for e in sheet.ledger if e.role != "CARD_FILL")
        sheets = tuple(replace(s, ledger=thinned) if s is sheet else s for s in run.sheets)
        rep = report(run.model, sheets, run.rasters)
        assert status(rep) is GateStatus.FAIL
        assert int(evidence(rep, "unclaimed").observed) > 0

    def test_a_mandatory_lane_outside_the_canvas_is_reported(self, run) -> None:
        """§16: neither row "may be reduced, clipped or dropped because of
        canvas pressure; the canvas grows instead"."""
        narrow = replace(run.rasters[0], width_px=run.rasters[0].width_px // 4)
        assert status(report(run.model, run.sheets, (narrow,))) is GateStatus.FAIL


class TestTheRasterMatchesTheCompositionItCameFrom:
    def test_the_pixel_height_follows_the_viewbox(self, run) -> None:
        """Measured on both tracked fixtures: exact, not merely close. The gate
        allows one pixel because that is the rounding of one integer, and
        anything larger is a raster that is not the whole drawing."""
        raster = run.rasters[0]
        head = Path(raster.vector).read_bytes()[:400].decode("utf-8")
        box = re.search(r'viewBox="([^"]+)"', head)
        assert box is not None
        view_w, view_h = (float(v) for v in box.group(1).split()[2:4])
        expected = round(view_h * raster.width_px / view_w)
        assert abs(expected - raster.height_px) <= 1
