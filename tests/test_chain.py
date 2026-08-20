"""The whole chain as one call, and the properties that make it worth having.

Two things are being defended here. The first is that :func:`run_chain` and the
six commands are the same run -- if they were not, the front end that calls the
chain would be shipping a different facility from the one the command line was
verified on. The second is that the network stays exactly where it was: a chain
handed no transport reaches for nothing, however many stages it runs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pharma_layout.chain import Entry, Stage, entry_of, run_chain
from pharma_layout.config.loader import load_config
from pharma_layout.errors import MatrixError
from pharma_layout.matrix.build import build, read_drugs
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.matrix.workbook import write_matrix
from pharma_layout.vendor.clusters import clusters_in

_OPTION = "1 - Premium"


@pytest.fixture(scope="module")
def config():
    return load_config()


@pytest.fixture(scope="module")
def workbooks(drugs_list: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """One of each starting point, so the entry detection has all three."""
    tmp = tmp_path_factory.mktemp("entries")
    flat = write_matrix(build(read_drugs(drugs_list)), tmp / "em1.xlsx")
    return {
        "drugs": drugs_list,
        "matrix": flat,
        "combined": write_release(combine(flat), tmp / "em2.xlsx").path,
    }


@pytest.fixture(scope="module")
def filled_cache(workbooks: dict[str, Path], tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A cache answering every context, written the way the filler writes one.

    Synthetic rather than the tracked one: these tests are about the chain's
    plumbing, and a fixture that needed a real lookup would be a test suite that
    needed a network. The shape is the filler's own, so what the chain reads
    here is what it reads in earnest.
    """
    path = tmp_path_factory.mktemp("cache") / "vendor_cache.json"
    source = read_plant(workbooks["combined"])
    entries = {
        key: {
            "source": "test-fixture",
            "fetched": "2026-01-01",
            "asked": {},
            "models": [
                {
                    "rank": rank,
                    "equipment_model_name": f"Model {rank}",
                    "manufacturer": "Fixture Instruments",
                    "approx_cost_inr": 2_500_000 * rank,
                    "market_rating": 4.5,
                    "rated_capacity_display": "2,500 vials/hr",
                    "rated_throughput_per_hour": 2500,
                    "throughput_unit": "vials",
                    "throughput_limited": True,
                }
                for rank in (1, 2)
            ],
        }
        for key in clusters_in(source)
    }
    path.write_text(json.dumps(entries, indent=2, sort_keys=True), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def run(
    workbooks: dict[str, Path], config, filled_cache: Path,
    tmp_path_factory: pytest.TempPathFactory,
):
    """One offline chain from the combined workbook, reused by several tests."""
    return run_chain(
        workbooks["combined"],
        config,
        tmp_path_factory.mktemp("chain"),
        option=_OPTION,
        cache=filled_cache,
    )


class TestWhereTheRunEnters:
    def test_each_of_the_three_shapes_is_recognised(self, workbooks) -> None:
        """Read from the sheet names, never from the file name -- a matrix
        somebody saved as `drugs.xlsx` is still a matrix."""
        assert entry_of(workbooks["drugs"]) is Entry.DRUGS
        assert entry_of(workbooks["matrix"]) is Entry.MATRIX
        assert entry_of(workbooks["combined"]) is Entry.COMBINED

    def test_a_missing_file_is_refused_by_name(self, tmp_path: Path) -> None:
        with pytest.raises(MatrixError) as caught:
            entry_of(tmp_path / "absent.xlsx")
        assert caught.value.code == "E-MTX-005"

    def test_something_that_is_not_a_workbook_is_refused(self, tmp_path: Path) -> None:
        """A .xlsx that is not one reaches openpyxl as a zip error. Naming it
        beats letting a stack trace out of a stage that has not started."""
        impostor = tmp_path / "notes.xlsx"
        impostor.write_text("this is not a workbook", encoding="utf-8")
        with pytest.raises(MatrixError) as caught:
            entry_of(impostor)
        assert caught.value.code == "E-MTX-006"


class TestTheChainRunsWhatIsNeeded:
    def test_a_combined_workbook_skips_the_matrix_stage(self, run) -> None:
        """Step 1 expands a drugs list. Handed a workbook that stands past it,
        the stage is reported skipped rather than silently absent -- a caller
        drawing six boxes should be told why one of them stayed grey."""
        matrix = next(r for r in run.reports if r.stage is Stage.MATRIX)
        assert matrix.skipped
        assert matrix.artifacts == ()
        assert run.matrix is None

    def test_a_drugs_list_runs_every_stage(
        self, workbooks, config, tmp_path: Path
    ) -> None:
        result = run_chain(workbooks["drugs"], config, tmp_path, option=_OPTION)
        assert result.entry is Entry.DRUGS
        assert [r.stage for r in result.reports] == list(Stage)
        assert not any(r.skipped for r in result.reports)
        assert result.matrix is not None and result.matrix.is_file()

    def test_every_stage_reports_in_order(self, run) -> None:
        assert [r.stage for r in run.reports] == list(Stage)

    def test_every_artifact_was_written(self, run) -> None:
        assert len(run.artifacts) > 1
        for path in run.artifacts:
            assert path.is_file(), path
            assert path.stat().st_size > 0


class TestTheNetworkStaysWhereItWas:
    def test_no_transport_means_nothing_is_asked(self, run) -> None:
        """The whole of the online surface is the transport argument. A chain
        given none runs offline however many stages it runs, which is what lets
        a site with no outbound access use the same code path."""
        assert run.fill is None

    def test_an_absent_cache_flags_rather_than_reaching(
        self, workbooks, config, tmp_path: Path
    ) -> None:
        """Every context unanswered, every row marked, no exception. A run that
        refused here would push somebody towards filling by hand; a run that
        quietly fetched would break the determinism contract."""
        result = run_chain(
            workbooks["combined"],
            config,
            tmp_path,
            option=_OPTION,
            cache=tmp_path / "never-written.json",
            gate=False,
        )
        assert result.unanswered
        assert result.vendor_list.is_file()

    def test_the_progress_callbacks_observe_without_steering(
        self, workbooks, config, tmp_path: Path
    ) -> None:
        seen: list[Stage] = []
        result = run_chain(
            workbooks["combined"],
            config,
            tmp_path,
            option=_OPTION,
            gate=False,
            on_stage=seen.append,
        )
        assert seen == [r.stage for r in result.reports if not r.skipped]


class TestTheChainAndTheCommandsAreTheSameRun:
    def test_the_vendor_list_reaches_the_facility(self, run) -> None:
        """The property the app was missing: the facility stage built without the Vendor
        List produces an Equipment Register with no model on any row. The chain
        cannot make that mistake, because it owns both ends."""
        from openpyxl import load_workbook  # noqa: PLC0415

        register = next(
            p for p in run.artifacts if p.name.startswith("EQUIPMENT_REGISTER")
        )
        sheet = load_workbook(register, read_only=True).active
        header = [cell.value for cell in next(sheet.iter_rows(min_row=1, max_row=1))]
        column = header.index("Equipment Model Name")
        models = [row[column] for row in sheet.iter_rows(min_row=2, values_only=True)]
        assert models and all(model not in ("", None) for model in models)

    def test_the_option_reaches_every_stage(self, run) -> None:
        assert run.option == _OPTION


class TestSectionTensGateActuallyRuns:
    """§10 implements thirteen mandatory assertions. Until now nothing called
    them.

    `check_all` had a full test suite and no caller anywhere in `src/`, so the
    chain printed "every gate passed" having never asked §10 anything. A gate
    that is only ever exercised by its own tests protects nothing -- and A13,
    whose entire job is to stop a release over a blocking failure, could not
    stop one it was never asked about.
    """

    def test_a_blocking_failure_halts_the_run(
        self, drugs_list: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """§10's halt rule, on the path a run takes. The assertions are forced
        to fail rather than a failing workbook constructed, because this
        generator cannot produce one -- which is the point of the gate: it is
        there for the input that eventually can."""
        from pharma_layout.matrix import release as release_module  # noqa: PLC0415
        from pharma_layout.matrix.assertions import Assertion  # noqa: PLC0415

        monkeypatch.setattr(
            release_module,
            "check_all",
            lambda _sheets: (Assertion("A3", "PLANT VIEW", False, "a drug column"),),
        )
        with pytest.raises(MatrixError) as caught:
            run_chain(drugs_list, load_config(), tmp_path, option=_OPTION)
        assert caught.value.code == "E-MTX-026"
        assert "A3" in caught.value.message

    def test_the_workbook_is_not_written_when_the_gate_refuses(
        self, drugs_list: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """§10 step 1 runs the assertions *before* writing. A workbook on disk
        that failed a blocking assertion is the release the halt rule forbids,
        and it is the file a later stage would happily read."""
        from pharma_layout.matrix import release as release_module  # noqa: PLC0415
        from pharma_layout.matrix.assertions import Assertion  # noqa: PLC0415

        monkeypatch.setattr(
            release_module,
            "check_all",
            lambda _sheets: (Assertion("A1", "SOURCE COVERAGE", False, "a record lost"),),
        )
        with pytest.raises(MatrixError):
            run_chain(drugs_list, load_config(), tmp_path, option=_OPTION)
        assert not list(tmp_path.glob("Equipment_Matrix_2.xlsx"))

    def test_a13_alone_does_not_halt(
        self, drugs_list: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """§10 makes A1-A12 blocking and A13 not. A13 reports on the release
        rather than on the data, and halting on it would refuse a workbook
        whose every data assertion passed."""
        from pharma_layout.matrix import release as release_module  # noqa: PLC0415
        from pharma_layout.matrix.assertions import Assertion  # noqa: PLC0415

        monkeypatch.setattr(
            release_module,
            "check_all",
            lambda _sheets: (Assertion("A13", "SUMMARY/RELEASE", False, "a count missing"),),
        )
        run_chain(drugs_list, load_config(), tmp_path, option=_OPTION)
        assert (tmp_path / "Equipment_Matrix_2.xlsx").exists()

    def test_the_real_run_passes_the_gate(
        self, drugs_list: Path, tmp_path: Path, config
    ) -> None:
        """Unforced. The gate has to be one a conformant run gets through, or
        it would have been switched off the first time it fired."""
        run_chain(drugs_list, config, tmp_path, option=_OPTION)
        assert (tmp_path / "Equipment_Matrix_2.xlsx").exists()
