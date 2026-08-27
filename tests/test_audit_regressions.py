"""The audit's findings, each held closed by the test that reproduced it.

These began as `tests/audit/test_findings.py` -- a directory excluded from the
default run, where every test failed on purpose and the failure *was* the
finding. All five are fixed, so they belong in the suite proper, restated as
behaviour rather than as a scan of the source: a reproduction that greps for
the word `truncate` passes the moment someone writes it in a comment.

Each class names its finding and what was actually wrong. `docs/audit-findings.md`
carries the full entry.
"""

from __future__ import annotations

import re
import threading
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import ConfigError, IngestError
from pharma_layout.ingest.workbook import read_matrix
from pharma_layout.layout import cells, refine
from pharma_layout.layout.cells import CellSizer
from pharma_layout.layout.plan import item_dimensions
from pharma_layout.layout.refine import (
    Refiner,
    _fragmentation,
    _swapped,
    material_sequence,
)
from pharma_layout.layout.rows import RowPlanner
from pharma_layout.metrics import metrics_for
from pharma_layout.model.geometry import Rect, u
from pharma_layout.model.units import Units
from pharma_layout.pipeline import RunContext, derive, extract, generate, normalize
from pharma_layout.render.canvas import Canvas
from pharma_layout.render.schedule import Row, SchedulePainter, ScheduleStyle
from tests.conftest import DEFAULT_ROWS, write_matrix
from tests.test_app import server as server  # noqa: PLC0414 - re-exported fixture
from tests.test_app import upload

STYLE = ScheduleStyle(
    ink="#111",
    ink_soft="#555",
    ink_muted="#777",
    paper="#fff",
    card_paper="#fdfdfd",
    band="#eee",
    sans="Helvetica",
    serif="Helvetica",
)

ROWS = tuple(
    Row(
        sid=f"EM-{i:04d}",
        room_id=f"R-{i:03d}",
        item="Aseptic Filling Line",
        dims="8.0 x 6.0 m",
        drug="Artesunate Powder for Injection 110 mg/vial",
    )
    for i in range(1, 6)
)


class TestA1ScheduleHeadings:
    """A-1 -- the Equipment Schedule drew its column headings unmeasured.

    Every cell was wrapped to its column; the headings were not, and `width`
    only advanced the pen. A narrow building put `L X W` through `PRODUCT`.
    """

    def _headings(self, box_width: int) -> tuple[list, Rect]:
        config = load_config()
        painter = SchedulePainter.from_config(config, metrics_for(config))
        canvas = Canvas(sheet_id="S01", width=u(4000), height=u(3000), max_bytes=10**8)
        box = Rect(u(0), u(0), Units(Decimal(box_width)), u(800))
        painter.paint(canvas, box, ROWS, style=STYLE)
        entries = [e for e in canvas.ledger if e.role == "SCHEDULE_HEADING"]
        assert entries, "the schedule drew no headings at all"
        return entries, box

    @pytest.mark.parametrize("box_width", [2400, 1200, 700, 420])
    def test_no_heading_leaves_the_schedule_box(self, box_width: int) -> None:
        entries, box = self._headings(box_width)
        for e in entries:
            assert e.rect.x >= box.x, f"{e.text!r} starts left of the box"
            over = e.rect.right - box.right
            assert e.rect.right <= box.right, f"{e.text!r} overruns the box by {over}"

    @pytest.mark.parametrize("box_width", [2400, 1200, 700, 420])
    def test_no_two_headings_overlap(self, box_width: int) -> None:
        entries, _ = self._headings(box_width)
        ordered = sorted(entries, key=lambda e: e.rect.x.value)
        for left, right in pairwise(ordered):
            assert left.rect.right <= right.rect.x, (
                f"{left.text!r} runs into {right.text!r} at width {left.rect.right.value}"
            )

    def test_a_narrow_but_valid_configuration_still_passes_every_gate(
        self, tmp_path: Path, matrix: Path
    ) -> None:
        """The route the finding was discovered through, kept as a regression."""
        config = load_config(set_overrides=["layout.max_rooms_per_row=2"])
        result = generate(matrix, RunContext.build(config, tmp_path / "narrow"))
        blocking = [r.gate_id for r in result.validation.blocking]
        assert blocking == [], f"a schema-valid config produced a broken sheet: {blocking}"


class TestA3UnhonouredSettings:
    """A-3 -- settings the pack declared and no code read.

    `tests/test_config_coverage.py` now holds the general guard. These are the
    three that were on live paths, each asserted by its effect.
    """

    def test_the_configured_ellipsis_reaches_the_output(self) -> None:
        config = load_config(set_overrides=['format.ellipsis="<<"'])
        metrics = metrics_for(config)
        out = metrics.truncate("a very long run of text indeed", Decimal(10), Decimal(20))
        assert out.endswith("<<"), f"configured ellipsis ignored; got {out!r}"

    def test_a_sheet_below_the_quorum_is_not_accepted_as_a_matrix(self, tmp_path: Path) -> None:
        """`ingest.sheet_pick.min_required_hits` was declared as 8 and never compared to.

        A sheet matching one required field was accepted, and the run failed
        later with "sheet X is missing 10 required fields" -- pointing at a
        sheet that was never a matrix -- instead of "no worksheet resembles one".
        """
        rows = [{"Drug Name": "Alpha", "Notes": "not a matrix", "Owner": "QA"}]
        path = write_matrix(tmp_path / "thin.xlsx", rows)
        with pytest.raises(IngestError) as exc:
            read_matrix(path, load_config())
        assert exc.value.code == "E-ING-002", f"got {exc.value.code}: {exc.value}"

    def test_an_unknown_sheet_pick_strategy_is_refused_by_the_schema(self) -> None:
        """Its sibling `sharing.grouping` raises for the same mistake.

        The enum in the schema is the outer guard, so a user setting it never
        reaches the reader.
        """
        with pytest.raises(ConfigError) as exc:
            load_config(set_overrides=['ingest.sheet_pick.strategy="vibes"'])
        assert exc.value.code == "E-CFG-020"
        assert "header_quorum" in str(exc.value)

    def test_and_by_the_reader_when_the_schema_is_bypassed(self, tmp_path: Path) -> None:
        """The inner guard, for a strategy added to the enum and never written.

        Widening the enum without implementing the strategy is the failure that
        would otherwise fall through to the default and silently pick a
        different worksheet, so the reader checks it too.
        """
        valid = load_config()
        data = dict(valid.data)
        ingest = dict(data["ingest"])
        ingest["sheet_pick"] = {**ingest["sheet_pick"], "strategy": "nearest_neighbour"}
        data["ingest"] = ingest
        bypassed = ResolvedConfig(data=data, provenance=valid.provenance, layers=valid.layers)

        with pytest.raises(IngestError) as exc:
            read_matrix(write_matrix(tmp_path / "m.xlsx"), bypassed)
        assert exc.value.code == "E-ING-007"
        assert exc.value.remediation


class TestA4CalibrationIsReproducible:
    """A-4 -- twenty numeric claims cited a workbook the repository did not hold."""

    def test_a_calibration_workbook_is_tracked(self) -> None:
        books = sorted(Path(__file__).parents[1].glob("tests/**/*.xlsx"))
        assert books, "no workbook is tracked; every measured claim is unfalsifiable"

    def test_it_is_the_one_the_fixtures_use(self, real: Path) -> None:
        assert real.is_file() and real.stat().st_size > 0


class TestA5SessionStateRaces:
    """A-5 -- the local app mutated shared session state outside its lock.

    `ThreadingHTTPServer` serves concurrently. `_run` took the lock; `_prepare`
    and `_choose` did not, and both read-modify-write the same dicts. Two tabs,
    or one double-click, reach it.

    Driven through real sockets against a real server, because the defect was
    in the handler. A race is not deterministically reproducible, so this does
    not claim to fail on the old code every time -- it asserts the property
    that matters under concurrent load: every upload is answered, and no two
    callers are handed the same token.
    """

    def test_eight_concurrent_uploads_all_survive(self, server: int, tmp_path: Path) -> None:
        body = write_matrix(tmp_path / "m.xlsx", list(DEFAULT_ROWS)).read_bytes()
        started = threading.Barrier(8)
        results: list[tuple[int, dict]] = []
        errors: list[BaseException] = []

        def prepare(i: int) -> None:
            try:
                started.wait(timeout=10)
                results.append(upload(server, body, f"matrix-{i}.xlsx"))
            except BaseException as exc:  # noqa: BLE001 - collected and re-reported
                errors.append(exc)

        threads = [threading.Thread(target=prepare, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        assert not errors, errors
        assert len(results) == 8
        assert all(status == 200 for status, _ in results), [s for s, _ in results]
        tokens = {payload["token"] for _, payload in results}
        assert len(tokens) == 8, f"tokens collided under concurrency: {tokens}"


class TestA4CalibrationNumbersAreStillTrue:
    """A-4, the other half: the numbers quoted in docstrings, pinned.

    Tracking a workbook only helps if the claims measured against it are
    re-derived when they drift. These are the two live ones -- the rest of the
    calibration prose is history, and now says so.
    """

    def _rows(self, **kwargs: object):
        config = load_config(**kwargs)
        ctx = RunContext.build(config, Path("/dev/null").parent / "unused")
        book = Path(__file__).parents[1] / "tests" / "fixtures" / "calibration.xlsx"
        model = derive(normalize(extract(book, ctx), ctx), ctx, input_digest="pinned")
        sizer = CellSizer.from_config(config, ctx.scale)
        cells = tuple(sizer.size(r, item_dimensions(model, config)) for r in model.rooms)
        return config, model, RowPlanner.from_config(config).plan(cells, model.roles)

    def test_scaled_reserve_leaves_a_fifth_of_the_row_bands_empty(self) -> None:
        """`layout/cells.py` justifies `uniform` with this figure.

        It was a seventh at 85.6% and is closer to a quarter at 75.8%, because
        §8b's grouping left sixteen rooms of varied depth where twenty-five of
        similar depth packed a band more evenly. What it measures is unchanged:
        the reserve against the row band, which is what the figure always meant
        even when the card and the reserve were one number.
        """
        _, _, rows = self._rows(set_overrides=['card.height_mode="scaled"'])
        used = sum(c.reserve_height.value for r in rows for c in r.cells)
        band = sum(max(c.reserve_height.value for c in r.cells) * len(r.cells) for r in rows)
        fill = (used / band).quantize(Decimal("0.001"))
        assert fill == Decimal("0.758"), f"cells.py says 75.8%; measured {fill * 100}%"

    def test_no_legal_swap_changes_the_fragmentation_term(self) -> None:
        """`layout/refine.py` says 17 offered, 0 changing.

        The second half is a theorem and is what this test is really for: a
        legal swap is between two cards of the same zone, so the zone sequence
        along the row is identical before and after it, and fragmentation
        counts exactly that sequence. The population moved 29 -> 22 -> 17 as
        §8b's grouping reduced the room set and §8d's material airlocks added
        transitions to it; the invariant did not move, and could not.
        """
        config, _, rows = self._rows()
        refiner = Refiner.from_config(config)
        offered = changed = 0
        for row in rows:
            for i in range(len(row.cells)):
                for j in range(i + 1, len(row.cells)):
                    if not refiner._eligible(row, i, j):
                        continue
                    offered += 1
                    if _fragmentation(_swapped(row, i, j).cells) != _fragmentation(row.cells):
                        changed += 1
        assert changed == 0, f"{changed} swaps moved a term the module calls invariant"
        assert offered == 17, f"refine.py says 17 legal swaps; measured {offered}"


class TestTheProseMatchesTheMeasurement:
    """The numbers quoted in module docstrings, read back and checked.

    Pinning a number in a test and *repeating* it in prose is two copies of one
    fact, and the prose copy has no way to fail. It duly drifted: a footprint
    added to the lookup table moved Phase 2's travel figures, the swap-count
    assertion above was the only pinned number in that module, and
    ``refine.py`` went on claiming 9,662 -> 9,440 for two commits.

    These tests read the docstring itself, so the sentence is the assertion. A
    reader who trusts the prose is trusting something CI checks.
    """

    @staticmethod
    def _numbers(text: str, pattern: str) -> tuple[Decimal, ...]:
        match = re.search(pattern, text)
        assert match is not None, f"prose no longer matches {pattern!r}; update the guard"
        return tuple(Decimal(g.replace(",", "")) for g in match.groups())

    def test_refine_quotes_the_swap_counts_it_measures(self) -> None:
        config, _, rows = TestA4CalibrationNumbersAreStillTrue()._rows()
        refiner = Refiner.from_config(config)
        offered = changed = 0
        for row in rows:
            for i in range(len(row.cells)):
                for j in range(i + 1, len(row.cells)):
                    if not refiner._eligible(row, i, j):
                        continue
                    offered += 1
                    if _fragmentation(_swapped(row, i, j).cells) != _fragmentation(row.cells):
                        changed += 1
        quoted = self._numbers(
            refine.__doc__ or "", r"\*\*(\d+) legal swaps offered, (\d+) of them change"
        )
        assert quoted == (Decimal(offered), Decimal(changed))

    def test_refine_quotes_the_travel_it_measures(self) -> None:
        # The refiner is off by default under SPEC-v2, so the passes are turned
        # up to measure the swap the docstring describes.
        config, model, rows = TestA4CalibrationNumbersAreStillTrue()._rows(
            set_overrides=["layout.phase2_passes=3"]
        )
        _, report = Refiner.from_config(config).refine(rows, material_sequence(model.rooms))
        quoted = self._numbers(
            refine.__doc__ or "", r"travel from ([\d,]+) units to ([\d,]+)\."
        )
        measured = (
            report.initial_cost.quantize(Decimal(1)),
            report.final_cost.quantize(Decimal(1)),
        )
        assert quoted == measured
        assert len(report.swaps_applied) == 0, "the prose says no swap"

    def test_cells_quotes_the_fills_it_measures(self) -> None:
        """Three figures now, and the docstring states all three."""
        for mode, pattern in (
            ("scaled", r"under ``scaled`` fill ([\d.]+)% of the row"),
            ("uniform", r"against ``uniform``\'s\s+([\d.]+)%"),
        ):
            _, _, rows = TestA4CalibrationNumbersAreStillTrue()._rows(
                set_overrides=[f'card.height_mode="{mode}"']
            )
            used = sum(c.reserve_height.value for r in rows for c in r.cells)
            band = sum(max(c.reserve_height.value for c in r.cells) * len(r.cells) for r in rows)
            (quoted,) = self._numbers(cells.__doc__ or "", pattern)
            assert quoted == (used / band * 100).quantize(Decimal("0.1")), mode

        _, _, rows = TestA4CalibrationNumbersAreStillTrue()._rows()
        drawn = sum(c.height.value for r in rows for c in r.cells)
        band = sum(max(c.reserve_height.value for c in r.cells) * len(r.cells) for r in rows)
        (quoted,) = self._numbers(cells.__doc__ or "", r"drawn cards fill ([\d.]+)%")
        assert quoted == (drawn / band * 100).quantize(Decimal("0.1"))
