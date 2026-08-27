"""§16a's equipment invariants, and proof that each of them can fail.

A gate suite where nothing has ever failed is indistinguishable from one that
cannot fail, which is the state this project exists to escape. Three of these
four pass on every tracked fixture, so each gets a ledger deliberately broken in
the exact way the invariant was written against.

The fourth needs no help. `G37_EQUIPMENT_CONTAINED` fails on the tracked
equipment matrix as shipped, because two of its rooms genuinely cannot hold
their own machines -- and §16a assigns that failure to room sizing rather than
to the drawing, so the drawing states it instead of hiding it. Its positive case
is the supplied matrix, where every body fits.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.model.enums import GateStatus
from pharma_layout.model.geometry import Rect
from pharma_layout.model.units import Units
from pharma_layout.pipeline import RunContext, generate
from pharma_layout.validate.gate import GateContext
from pharma_layout.validate.runner import run_gates

MATRIX = Path(__file__).parent / "fixtures" / "equipment_matrix_reference.xlsx"
SUPPLIED = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"

SCALE = "G35_EQUIPMENT_TRUE_SCALE"
POSITION = "G36_EQUIPMENT_POSITION"
CONTAINED = "G37_EQUIPMENT_CONTAINED"
DEGENERATE = "G38_EQUIPMENT_NOT_DEGENERATE"


def u(value: str) -> Units:
    return Units(Decimal(value))


@pytest.fixture(scope="module")
def ctx() -> RunContext:
    return RunContext.build(load_config(), Path("/nonexistent"))


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory):
    if not MATRIX.is_file():
        pytest.skip(f"{MATRIX.name} is not tracked here")
    out = tmp_path_factory.mktemp("eqgates")
    return generate(MATRIX, RunContext.build(load_config(), out, option="1"))


@pytest.fixture(scope="module")
def supplied(tmp_path_factory: pytest.TempPathFactory):
    if not SUPPLIED.is_file():
        pytest.skip(f"{SUPPLIED.name} is not tracked here")
    out = tmp_path_factory.mktemp("eqgates-supplied")
    return generate(SUPPLIED, RunContext.build(load_config(), out, option="1"))


def report(model, sheets, ctx: RunContext):
    return run_gates(
        GateContext(model=model, sheets=sheets, config=ctx.config, formatter=ctx.formatter),
        severity_for=ctx.severity_for,
    )


def status(rep, gate_id: str) -> GateStatus:
    return next(r.status for r in rep.results if r.gate_id == gate_id)


def mangle(run, ctx: RunContext, change):
    """Re-run the gates over one sheet whose equipment bodies were altered."""
    sheet = next(s for s in run.sheets if any(e.role == "EQUIPMENT_BODY" for e in s.ledger))
    broken = tuple(change(e) if e.role == "EQUIPMENT_BODY" else e for e in sheet.ledger)
    return report(run.model, (replace(sheet, ledger=broken),), ctx)


class TestTheyPassOnTheDrawingAsBuilt:
    def test_bodies_are_true_to_scale(self, run, ctx: RunContext) -> None:
        assert status(report(run.model, run.sheets, ctx), SCALE) is GateStatus.PASS

    def test_bodies_stand_where_the_model_puts_them(self, run, ctx: RunContext) -> None:
        assert status(report(run.model, run.sheets, ctx), POSITION) is GateStatus.PASS

    def test_no_two_machines_share_a_drawn_size(self, run, ctx: RunContext) -> None:
        assert status(report(run.model, run.sheets, ctx), DEGENERATE) is GateStatus.PASS

    def test_and_none_of_that_is_vacuous(self, run) -> None:
        bodies = [e for s in run.sheets for e in s.ledger if e.role == "EQUIPMENT_BODY"]
        assert len(bodies) > 40
        assert len({(e.rect.width.value, e.rect.height.value) for e in bodies}) > 10


class TestContainmentCanStillFail:
    """The gate no longer fails on anything this pipeline produces, and that
    needed a deliberate answer rather than a deleted assertion.

    It used to fail on `R-31` and `R-34` -- two palletizers in 5.7 x 4.2 m, two
    cold rooms in 9.6 x 7.1 m -- rooms an area formula gave enough total area
    and the wrong shape. §8e's first step sizes a room from the packed
    arrangement that will be drawn in it, so the sizer and the placer share one
    rule and agree by construction.

    **A gate that cannot fail is a constant wearing a check's clothes**, which
    this repository says in as many words, so the question is whether anything
    can still fail it. Something can: a model whose geometry did not come from
    the sizer. Shrinking an approved room is exactly the input §16a describes --
    "a drawn equipment body does not fit inside its drawn room" -- and the gate
    still catches it. What has gone is the *facility* failing it, which is the
    outcome the sizing work was for.
    """

    def test_it_passes_on_a_facility_this_pipeline_sized(
        self, run, ctx: RunContext
    ) -> None:
        assert status(report(run.model, run.sheets, ctx), CONTAINED) is GateStatus.PASS

    def test_it_fails_on_a_room_shrunk_below_what_it_holds(
        self, run, ctx: RunContext
    ) -> None:
        """The failing case, constructed rather than found: no input to this
        pipeline produces one any more.

        Broken in the *ledger*, not the model. The gate compares a drawn
        `EQUIPMENT_BODY` against the drawn `CARD_FILL` of its room, so shrinking
        an approved room changes nothing it reads -- which is the gate being
        right about its own subject: it checks the drawing, not the intent.
        """
        from dataclasses import replace  # noqa: PLC0415

        from pharma_layout.model.geometry import Rect  # noqa: PLC0415
        from pharma_layout.model.units import Units  # noqa: PLC0415

        sheet = next(
            s for s in run.sheets if any(e.role == "EQUIPMENT_BODY" for e in s.ledger)
        )
        victim = next(e for e in sheet.ledger if e.role == "EQUIPMENT_BODY")
        shoved = replace(
            victim,
            rect=Rect(
                victim.rect.x + Units(Decimal(2000)),
                victim.rect.y,
                victim.rect.width,
                victim.rect.height,
            ),
        )
        ledger = tuple(shoved if e is victim else e for e in sheet.ledger)
        sheets = tuple(
            replace(s, ledger=ledger) if s is sheet else s for s in run.sheets
        )
        assert status(report(run.model, sheets, ctx), CONTAINED) is GateStatus.FAIL

    def test_it_passes_where_every_body_fits(self, supplied, ctx: RunContext) -> None:
        """Otherwise it would be a gate that reports failure unconditionally."""
        assert status(report(supplied.model, supplied.sheets, ctx), CONTAINED) is GateStatus.PASS

    def test_the_artifacts_are_written_anyway(self, run) -> None:
        """A reviewer needs the drawing that shows the problem, not an error.

        `errors.py` states the rule: a failed gate is reported, not raised, and
        the artifacts are still written so a reviewer can see *why*. A run that
        refused to draw an under-sized room would be hiding the one thing the
        reader needs to see.
        """
        assert any(path.suffix == ".svg" and path.is_file() for path in run.artifacts)


class TestEachCanFail:
    def test_a_shrunken_body_fails_the_size_identity(self, run, ctx: RunContext) -> None:
        """The defect the watermark was: a body drawn at a size of its own."""
        rep = mangle(
            run,
            ctx,
            lambda e: replace(
                e, rect=Rect(e.rect.x, e.rect.y, e.rect.width * Decimal("0.5"), e.rect.height)
            ),
        )
        assert status(rep, SCALE) is GateStatus.FAIL

    def test_a_moved_body_fails_the_position_identity(self, run, ctx: RunContext) -> None:
        """Correct in size, wrong in place -- §16a's "cannot be drawn in the wrong
        place" is written for the body that looks right."""
        rep = mangle(
            run,
            ctx,
            lambda e: replace(
                e, rect=Rect(e.rect.x + u("31"), e.rect.y, e.rect.width, e.rect.height)
            ),
        )
        assert status(rep, POSITION) is GateStatus.FAIL

    def test_one_convenient_shape_fails_the_uniformity_disproof(
        self, run, ctx: RunContext
    ) -> None:
        """The failure §16a describes in as many words: "not a visibly wrong
        drawing but a plausible one in which every body has silently become the
        same convenient shape". Every body the same size is that, completed."""
        rep = mangle(
            run,
            ctx,
            lambda e: replace(e, rect=Rect(e.rect.x, e.rect.y, u("88"), u("66"))),
        )
        assert status(rep, DEGENERATE) is GateStatus.FAIL

    def test_a_body_pushed_out_of_its_room_fails_containment(
        self, supplied, ctx: RunContext
    ) -> None:
        """Shown against the fixture where containment otherwise holds, so the
        failure is the mangling and not the facility."""
        sheet = next(
            s for s in supplied.sheets if any(e.role == "EQUIPMENT_BODY" for e in s.ledger)
        )
        broken = tuple(
            replace(e, rect=Rect(e.rect.x, e.rect.y + u("400"), e.rect.width, e.rect.height))
            if e.role == "EQUIPMENT_BODY"
            else e
            for e in sheet.ledger
        )
        rep = report(supplied.model, (replace(sheet, ledger=broken),), ctx)
        assert status(rep, CONTAINED) is GateStatus.FAIL
