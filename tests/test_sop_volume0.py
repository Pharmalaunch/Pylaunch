"""Volume 0 and the §2.5 reconciliation behind it.

The reconciliation is the part of this package with teeth: §2.5 says the SOP may
not be made effective until every BLOCKING item is closed, so a check that
passes when it should fail does not produce a wrong number -- it produces a
manual somebody signs. And a check that had nothing to test and reported PASS is
the most expensive kind of green, which is why the mass-balance check reports
that it could not run.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import docx
import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.build import build, read_drugs
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.matrix.workbook import write_matrix
from pharma_layout.sop.checks import BLOCKING, NOT_TESTABLE, PASS, WARNING, reconcile
from pharma_layout.sop.files import booklet_files, volume0_name
from pharma_layout.sop.volume0 import build_volume0, glossary_terms
from pharma_layout.tiers.model import build_tier_model
from pharma_layout.tiers.source import read_source
from pharma_layout.vendor.vendors import VendorCache, build_vendor_list, write_vendor_list


@pytest.fixture(scope="module")
def config():
    return load_config()


@pytest.fixture(scope="module")
def model(drugs_list: Path, config, tmp_path_factory: pytest.TempPathFactory):
    tmp = tmp_path_factory.mktemp("volume0")
    flat = write_matrix(build(read_drugs(drugs_list)), tmp / "em1.xlsx")
    two_tab = write_release(combine(flat), tmp / "em2.xlsx").path
    rows, _ = build_vendor_list(combine(two_tab), VendorCache(), config=load_config())
    vendor = write_vendor_list(rows, tmp / "vendors.xlsx")
    return build_tier_model(
        read_source(two_tab, vendor), config,
        working_days=300, operating_hours=16, oee=Decimal("0.80"),
    )


@pytest.fixture(scope="module")
def plan(model):
    return model.plans[0]


@pytest.fixture(scope="module")
def volume(model, plan, tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_volume0(model, plan, tmp_path_factory.mktemp("written"))


class TestTheReconciliation:
    def test_a_check_that_cannot_run_says_so_rather_than_passing(self, model, plan) -> None:
        """§2.5 anticipates the matrix having no per-ingredient mass column and
        asks for the explicit note. A check reported as passed because it had
        nothing to test is the most expensive kind of green."""
        mass = next(c for c in reconcile(model, plan).checks if "Mass balance" in c.name)
        assert mass.result == NOT_TESTABLE
        assert "no per-ingredient mass column" in mass.detail

    def test_the_missing_toxicology_blocks_release(self, model, plan) -> None:
        """No input to this pipeline states a PDE, so no shared cluster has a
        cleaning limit -- and a shared facility with no cleaning limit has no
        basis on which to release the second product onto the equipment."""
        result = reconcile(model, plan)
        assert result.blocking
        assert any("health-based exposure limit" in item.finding for item in result.blocking)
        assert not result.may_be_effective

    def test_a_capacity_shortfall_would_block_and_this_one_does_not(
        self, model, plan
    ) -> None:
        capacity = next(c for c in reconcile(model, plan).checks if "capacity" in c.name)
        assert capacity.result == PASS

    def test_unpriced_lines_warn_rather_than_block(self, model, plan) -> None:
        """The estimate is understated and the document says by which lines;
        nothing about the operation is unsafe."""
        items = reconcile(model, plan).open_items
        pricing = [i for i in items if "carry no price" in i.finding]
        assert pricing
        assert all(item.severity == WARNING for item in pricing)

    def test_every_open_item_names_an_effect_and_an_action(self, model, plan) -> None:
        """An item with no stated effect cannot be triaged and an item with no
        action cannot be closed."""
        for item in reconcile(model, plan).open_items:
            assert item.finding.strip()
            assert item.effect.strip()
            assert item.action.strip()
            assert item.severity in (BLOCKING, WARNING)

    def test_blocking_items_are_numbered_first(self, model, plan) -> None:
        items = reconcile(model, plan).open_items
        severities = [item.severity for item in items]
        assert severities == sorted(severities, key=lambda s: s != BLOCKING)
        assert [item.number for item in items] == list(range(1, len(items) + 1))

    def test_the_nine_checks_all_run(self, model, plan) -> None:
        assert len(reconcile(model, plan).checks) == 9


class TestTheGlossaryIsScanned:
    def test_only_terms_that_appear_are_printed(self, config) -> None:
        dictionary = {str(k): str(v) for k, v in config.mapping("sop.glossary").items()}
        found = glossary_terms("The MACO is set from the PDE.", dictionary)
        assert [term for term, _ in found] == ["MACO", "PDE"]

    def test_an_acronym_inside_a_word_is_not_a_match(self, config) -> None:
        """EM is a defined term and appears inside "system", "equipment" and
        "temperature". Matching it there would print a definition for a word the
        document never used as an acronym."""
        dictionary = {str(k): str(v) for k, v in config.mapping("sop.glossary").items()}
        assert glossary_terms("the system and its equipment temperature", dictionary) == ()

    def test_a_term_with_punctuation_is_matched_whole(self, config) -> None:
        dictionary = {str(k): str(v) for k, v in config.mapping("sop.glossary").items()}
        found = [term for term, _ in glossary_terms("records are ALCOA+ compliant", dictionary)]
        assert "ALCOA+" in found

    def test_the_written_glossary_is_a_subset_of_the_dictionary(
        self, config, volume: Path
    ) -> None:
        dictionary = {str(k) for k in config.mapping("sop.glossary")}
        printed = {row.cells[0].text for row in _table(volume, "Abbreviation").rows[1:]}
        assert printed <= dictionary
        assert printed, "the manual uses acronyms; none were printed"

    def test_every_printed_term_really_appears_in_the_document(self, volume: Path) -> None:
        text = _text_of(volume)
        for row in _table(volume, "Abbreviation").rows[1:]:
            term = row.cells[0].text
            assert glossary_terms(text, {term: "x"}), term

    def test_the_manual_text_widens_the_scan(self, model, plan, tmp_path: Path) -> None:
        """§2.1 covers every acronym used anywhere in the manual, and the
        per-drug Sections are separate files. The orchestrator passes their text
        in so Volume 0's glossary reaches them."""
        alone = build_volume0(model, plan, tmp_path / "alone")
        widened = build_volume0(
            model, plan, tmp_path / "widened", manual_text="PUPSIT is performed before use."
        )
        assert "PUPSIT" not in {r.cells[0].text for r in _table(alone, "Abbreviation").rows[1:]}
        assert "PUPSIT" in {r.cells[0].text for r in _table(widened, "Abbreviation").rows[1:]}


class TestTheSectionIndex:
    def test_it_names_one_file_per_drug(self, model, config, volume: Path) -> None:
        rows = _table(volume, "Drug Name").rows[1:]
        assert len(rows) == len(model.products)
        expected = {f.filename for f in booklet_files(config, dict(model.sections))}
        assert {row.cells[2].text for row in rows} == expected

    def test_the_letters_match_the_model(self, model, volume: Path) -> None:
        rows = _table(volume, "Drug Name").rows[1:]
        printed = {row.cells[0].text: row.cells[1].text for row in rows}
        assert printed == dict(model.sections)

    def test_the_filenames_come_from_the_function_that_writes_them(
        self, model, config, volume: Path
    ) -> None:
        """§2.3 -- generated programmatically, never hand-typed. One function
        names the files and builds the index, so the index cannot point at a
        filename nobody wrote."""
        assert volume.name == volume0_name(config)
        for entry in booklet_files(config, dict(model.sections)):
            assert entry.section in entry.filename
            assert entry.filename.endswith(".docx")


class TestTheDocumentShape:
    def test_the_contents_heading_is_not_duplicated(self, volume: Path) -> None:
        headings = _headings_of(volume)
        assert headings.count("3  Table of Contents") == 1
        assert "Contents" not in headings

    def test_the_numbered_sections_are_the_ones_the_script_names(self, volume: Path) -> None:
        headings = _headings_of(volume)
        for expected in (
            "2  Document Control",
            "2.1  Purpose, Scope & Definitions",
            "2.2  Approval Signatures",
            "2.3  Revision History & Document Architecture",
            "2.4  Document Governance",
            "2.5  Source Data Reconciliation & Open Items",
            "3  Table of Contents",
            "Part I — Common Introduction",
            "Part III — Changeover & Line Clearance",
            "Part IV — Regulatory Audit Focus",
        ):
            assert expected in headings, expected

    def test_part_two_is_not_in_volume_zero(self, volume: Path) -> None:
        """§0.1 -- Part II is the per-drug Sections, one file each, referenced
        rather than duplicated. A Volume 0 carrying them is the monolith the
        whole architecture exists to avoid."""
        assert not any(h.startswith("Part II ") for h in _headings_of(volume))

    def test_the_shared_equipment_table_has_one_row_per_shared_cluster(
        self, plan, volume: Path
    ) -> None:
        """§0.2 -- one row per shared signature, not one per drug pair. Forty
        drugs on a filling line is one row, not 780."""
        shared = [c for c in plan.clusters if c.is_shared]
        assert len(_table(volume, "Cluster").rows[1:]) == len(shared)

    def test_every_maco_row_shows_the_comparison_that_chose_it(
        self, plan, volume: Path
    ) -> None:
        evidence = _table(volume, "Value on the deciding criterion").rows[1:]
        expected = sum(len(result.selection.candidates) for result in plan.maco)
        assert len(evidence) == expected

    def test_two_builds_produce_identical_bytes(self, model, plan, tmp_path: Path) -> None:
        first = build_volume0(model, plan, tmp_path / "a").read_bytes()
        second = build_volume0(model, plan, tmp_path / "b").read_bytes()
        assert first == second


def _text_of(path: Path) -> str:
    document = docx.Document(str(path))
    return "\n".join(
        [p.text for p in document.paragraphs]
        + [c.text for t in document.tables for r in t.rows for c in r.cells]
    )


def _headings_of(path: Path) -> list[str]:
    return [
        p.text for p in docx.Document(str(path)).paragraphs
        if p.style.name.startswith("Heading")
    ]


def _table(path: Path, first_header: str):
    """The table whose header row contains ``first_header``."""
    for built in docx.Document(str(path)).tables:
        if built.rows and first_header in [cell.text for cell in built.rows[0].cells]:
            return built
    raise AssertionError(f"no table with a {first_header!r} column in {path.name}")
