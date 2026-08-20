"""The SOP set as a whole: its build order, its gates, and the CLI that runs it.

The gates here are Step 4's prose turned into measurements, and each one guards a
property nothing else would notice the loss of. A Section index pointing at a
file nobody wrote sends a reader looking for a document that does not exist. A
glossary defining a term the manual never uses is a glossary somebody stops
consulting. A manual that says it may be made effective while a BLOCKING item is
open is a manual somebody signs.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import docx
import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.errors import EXIT_CLEAN, MatrixError
from pharma_layout.matrix.build import build, read_drugs
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.matrix.workbook import write_matrix
from pharma_layout.model.enums import GateStatus
from pharma_layout.sop.orchestrator import build_sop_package
from pharma_layout.vendor.vendors import VendorCache, build_vendor_list, write_vendor_list

_OPTION = "1 - Premium"


@pytest.fixture(scope="module")
def config():
    return load_config()


@pytest.fixture(scope="module")
def inputs(drugs_list: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    tmp = tmp_path_factory.mktemp("package")
    flat = write_matrix(build(read_drugs(drugs_list)), tmp / "em1.xlsx")
    two_tab = write_release(combine(flat), tmp / "em2.xlsx").path
    rows, _ = build_vendor_list(combine(two_tab), VendorCache(), config=load_config())
    return two_tab, write_vendor_list(rows, tmp / "vendors.xlsx")


@pytest.fixture(scope="module")
def package(inputs: tuple[Path, Path], config, tmp_path_factory: pytest.TempPathFactory):
    matrix, vendor = inputs
    return build_sop_package(
        matrix, config, tmp_path_factory.mktemp("set"),
        vendor_list=vendor, option=_OPTION,
        working_days=300, operating_hours=16, oee=Decimal("0.80"),
    )


class TestTheBuildOrder:
    def test_volume_zero_is_written_after_the_sections(self, package) -> None:
        """§2.1's glossary covers every acronym used anywhere in the manual, and
        the manual includes the Sections -- so Volume 0 cannot be written until
        their text exists. The only ordering constraint in the set, enforced by
        the call order rather than trusted."""
        text = _text_of(package.volume0)
        terms = {r.cells[0].text for r in _glossary(package.volume0).rows[1:]}
        section_only = {
            r.cells[0].text
            for path in package.sections
            for r in _glossary(path).rows[1:]
        }
        assert section_only <= terms, "a Section defines a term the master glossary missed"
        assert text

    def test_every_file_is_written_and_non_empty(self, package) -> None:
        """Volume 0 and the Sections, and nothing else. The Consolidated Options
        Report is group 2's artifact -- the SOP set produced it only because both
        read one tier model, which now lives in a package neither owns."""
        assert package.options_report is None
        assert len(package.artifacts) == len(package.sections) + 1
        for path in package.artifacts:
            assert path.is_file()
            assert path.stat().st_size > 0

    def test_the_options_report_can_still_be_asked_for_here(
        self, inputs: tuple[Path, Path], config, tmp_path: Path
    ) -> None:
        """Off by default, because the SOP set should not quietly produce
        somebody else's deliverable -- but reachable for a caller holding a tier
        model and no vendor stage to hand."""
        matrix, vendor = inputs
        package = build_sop_package(
            matrix, config, tmp_path, vendor_list=vendor, option=_OPTION,
            working_days=300, operating_hours=16, oee=Decimal("0.80"),
            with_options_report=True, gate=False,
        )
        assert package.options_report is not None
        assert package.options_report.is_file()
        assert len(package.artifacts) == len(package.sections) + 2


class TestTheOptionIsNeverGuessed:
    def test_a_stacked_matrix_with_no_option_is_refused_by_name(
        self, inputs: tuple[Path, Path], config, tmp_path: Path
    ) -> None:
        """The tier decides every machine the procedures are written for. A
        manual naming the wrong one describes equipment the plant does not have."""
        matrix, vendor = inputs
        with pytest.raises(MatrixError) as caught:
            build_sop_package(
                matrix, config, tmp_path, vendor_list=vendor, option=None,
                working_days=300, operating_hours=16, oee=Decimal("0.80"), gate=False,
            )
        assert caught.value.code == "E-MTX-032"
        assert "--option" in (caught.value.remediation or "")

    def test_an_unknown_option_lists_the_real_ones(
        self, inputs: tuple[Path, Path], config, tmp_path: Path
    ) -> None:
        matrix, vendor = inputs
        with pytest.raises(MatrixError) as caught:
            build_sop_package(
                matrix, config, tmp_path, vendor_list=vendor, option="9 - Imaginary",
                working_days=300, operating_hours=16, oee=Decimal("0.80"), gate=False,
            )
        assert caught.value.code == "E-MTX-032"
        assert _OPTION in (caught.value.remediation or "")


class TestTheGates:
    def test_every_gate_passes_on_a_real_chain(self, package) -> None:
        failed = [r.gate_id for r in package.validation.results if r.status is GateStatus.FAIL]
        assert failed == []
        assert package.passed

    def test_all_ten_gates_ran(self, package) -> None:
        assert len(package.validation.results) == 10

    def test_the_determinism_gate_actually_compared_something(self, package) -> None:
        """A gate that reported its own success without rebuilding would be the
        one thing in the package nobody was checking."""
        gate = next(r for r in package.validation.results if r.gate_id == "S10_DETERMINISM")
        assert gate.status is GateStatus.PASS
        assert gate.evidence

    def test_the_index_gate_would_catch_a_renamed_file(self, package) -> None:
        """Not a mutation test -- an assertion that the gate reads the file
        names rather than the model twice, which is what makes it a gate."""
        gate = next(r for r in package.validation.results if r.gate_id == "S02_SECTION_INDEX")
        printed = {
            row.cells[2].text for row in _index(package.volume0).rows[1:]
        }
        assert printed == {path.name for path in package.sections}
        assert gate.status is GateStatus.PASS


class TestTheManualIsHonestAboutItself:
    def test_a_blocking_item_withholds_effectiveness(self, package) -> None:
        """§2.5 -- the SOP may not be made effective until BLOCKING items are
        closed, and no input here states a PDE, so none of the shared clusters
        has a cleaning limit."""
        assert package.reconciliation.blocking
        assert not package.reconciliation.may_be_effective
        assert "may NOT be made effective" in _text_of(package.volume0)

    def test_every_open_item_reaches_the_page(self, package) -> None:
        text = _text_of(package.volume0)
        for item in package.reconciliation.open_items:
            assert item.finding in text

    def test_the_provenance_note_is_on_every_file(self, package) -> None:
        note = package.model.config.text("sop.provenance_note")
        for path in package.artifacts:
            assert note in _text_of(path), path.name


class TestTheCommandLine:
    def test_it_writes_the_set_and_reports_the_sweep(
        self, inputs: tuple[Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from pharma_layout.cli import main  # noqa: PLC0415

        matrix, vendor = inputs
        out = tmp_path / "sop"
        code = main(
            [
                "sop", str(matrix), "--out", str(out),
                "--option", _OPTION, "--vendor-list", str(vendor), "--no-gates",
            ]
        )
        assert code == EXIT_CLEAN
        # Volume 0 and one Section per product. The options report is written by
        # `run --only vendor`, and here only on request.
        assert len(sorted(out.glob("*.docx"))) == 3
        printed = capsys.readouterr()
        assert "on option" in printed.out
        assert "BLOCKING" in printed.err

    def test_the_options_report_is_available_behind_a_flag(
        self, inputs: tuple[Path, Path], tmp_path: Path
    ) -> None:
        from pharma_layout.cli import main  # noqa: PLC0415

        matrix, vendor = inputs
        out = tmp_path / "sop"
        code = main([
            "sop", str(matrix), "--out", str(out), "--option", _OPTION,
            "--vendor-list", str(vendor), "--with-options-report", "--no-gates",
        ])
        assert code == EXIT_CLEAN
        assert len(sorted(out.glob("*.docx"))) == 4

    def test_a_missing_matrix_is_refused_before_anything_is_written(
        self, tmp_path: Path
    ) -> None:
        from pharma_layout.cli import main  # noqa: PLC0415
        from pharma_layout.errors import EXIT_INGEST  # noqa: PLC0415

        out = tmp_path / "never"
        assert main(["sop", str(tmp_path / "absent.xlsx"), "--out", str(out)]) == EXIT_INGEST
        assert not out.exists()


def _text_of(path: Path) -> str:
    document = docx.Document(str(path))
    return "\n".join(
        [p.text for p in document.paragraphs]
        + [c.text for t in document.tables for r in t.rows for c in r.cells]
    )


def _table_with(path: Path, headers: list[str]):
    for built in docx.Document(str(path)).tables:
        if built.rows and [c.text for c in built.rows[0].cells] == headers:
            return built
    raise AssertionError(f"no {headers} table in {path.name}")


def _glossary(path: Path):
    return _table_with(path, ["Abbreviation", "Meaning"])


def _index(path: Path):
    return _table_with(path, ["Drug Name", "Section", "File"])
