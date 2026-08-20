"""Part II -- the per-drug Section files (Step 4 §0.1, §0.4, §0.8).

§0.4 is an instruction about code rather than about prose: one template, applied
to every (drug, step) row, never re-authored per drug. The failures that follow
from breaking it are all silent -- a block printed on equipment it does not
apply to, a citation block repeated identically on every step until it stops
being read, a file that quietly needs another file to make sense. None of them
raises.
"""

from __future__ import annotations

import ast
from decimal import Decimal
from pathlib import Path

import docx
import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.build import build, read_drugs
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.matrix.workbook import write_matrix
from pharma_layout.sop.booklet import (
    build_booklet,
    build_booklets,
    citations_for,
    is_pupsit_step,
)
from pharma_layout.sop.files import booklet_name
from pharma_layout.tiers.model import build_tier_model
from pharma_layout.tiers.source import read_source
from pharma_layout.vendor.vendors import VendorCache, build_vendor_list, write_vendor_list

_BLOCKS = (
    "Purpose",
    "Scope",
    "Schematic",
    "Responsibilities",
    "Materials & Equipment",
    "Critical Process Parameters",
    "Procedure",
    "Cleaning & Sanitization",
    "Data Integrity",
    "References",
)


@pytest.fixture(scope="module")
def config():
    return load_config()


@pytest.fixture(scope="module")
def model(drugs_list: Path, config, tmp_path_factory: pytest.TempPathFactory):
    tmp = tmp_path_factory.mktemp("booklet")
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
def written(model, plan, tmp_path_factory: pytest.TempPathFactory):
    return build_booklets(model, plan, tmp_path_factory.mktemp("sections"))


class TestOneTemplateForEveryStep:
    def test_no_drug_name_is_written_into_the_module(self, model) -> None:
        """§0.4 -- authored once, run 2,000 times. A product named in the
        template is a template that stops working on the next matrix."""
        source = Path("src/pharma_layout/sop/booklet.py").read_text(encoding="utf-8")
        for product in model.products:
            for word in product.name.split()[:1]:
                assert word.casefold() not in source.casefold(), word

    def test_the_module_writes_one_step_function(self) -> None:
        """Not two, and not one per stage: §0.4 asks for a single parameterised
        template and the count is the cheapest way to keep it that way."""
        tree = ast.parse(Path("src/pharma_layout/sop/booklet.py").read_text(encoding="utf-8"))
        writers = [
            node.name
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "_step"
        ]
        assert writers == ["_step"]

    def test_every_step_gets_every_block(self, model, plan, written) -> None:
        for (path, _), product in zip(written, model.products, strict=True):
            steps = [r for r in plan.rows if r.drug == product.name]
            headings = _headings_of(path)
            for block in _BLOCKS:
                assert headings.count(block) == len(steps), f"{block} in {product.section}"

    def test_one_numbered_step_per_matrix_row(self, model, plan, written) -> None:
        for (path, _), product in zip(written, model.products, strict=True):
            steps = [r for r in plan.rows if r.drug == product.name]
            numbered = [
                h for h in _headings_of(path) if h.startswith(f"{product.section}.")
            ]
            assert len(numbered) == len(steps)


class TestPupsitAppliesWhereItApplies:
    def test_a_sterilising_filter_carries_the_block(self, model, plan) -> None:
        for product in model.products:
            steps = [r for r in plan.rows if r.drug == product.name]
            sterilising = [
                s for s in steps if "sterilizing filtration" in s.operation.casefold()
            ]
            for step in sterilising:
                assert is_pupsit_step(step, steps), step.operation

    def test_a_bioburden_prefilter_does_not(self, plan) -> None:
        """The discriminating case, and it is on this matrix: a
        bioburden-reduction prefilter sits two steps upstream of the sterilising
        filter. Printing PUPSIT on it would tell an operator to integrity-test a
        filter that is not protecting sterility."""
        prefilters = [s for s in plan.rows if "prefiltration" in s.operation.casefold()]
        assert prefilters, "the fixture must hold a prefiltration step somewhere"
        for step in prefilters:
            siblings = [r for r in plan.rows if r.drug == step.drug]
            assert not is_pupsit_step(step, siblings), step.operation

    def test_equipment_with_no_filter_never_carries_it(self, model, plan) -> None:
        for product in model.products:
            steps = [r for r in plan.rows if r.drug == product.name]
            for step in steps:
                subject = f"{step.operation} {step.equipment_category}".casefold()
                if "filt" not in subject:
                    assert not is_pupsit_step(step, steps), step.operation

    def test_the_block_appears_exactly_where_the_rule_says(
        self, model, plan, written
    ) -> None:
        for (path, _), product in zip(written, model.products, strict=True):
            steps = [r for r in plan.rows if r.drug == product.name]
            expected = sum(1 for s in steps if is_pupsit_step(s, steps))
            assert _headings_of(path).count("PUPSIT") == expected


class TestCitationsComeFromTheRulesTable:
    def test_a_step_gets_the_anchors_its_stage_selects(self, model, plan) -> None:
        rules = model.config.seq("sop.regulatory_rules")
        distinct = {citations_for(step, rules) for step in plan.rows}
        assert len(distinct) > 1, "one citation set for every step is the repeated block §0.4 bans"

    def test_every_step_gets_at_least_one_citation(self, model, plan) -> None:
        """The last rule carries no keywords and is the fallback, so a step that
        matches nothing still cites something."""
        rules = model.config.seq("sop.regulatory_rules")
        for step in plan.rows:
            assert citations_for(step, rules)

    def test_an_aseptic_step_cites_annex_one(self, model, plan) -> None:
        rules = model.config.seq("sop.regulatory_rules")
        aseptic = [s for s in plan.rows if "aseptic" in s.operation.casefold()]
        assert aseptic
        for step in aseptic:
            assert any("Annex 1" in citation for citation in citations_for(step, rules))


class TestEachFileStandsAlone:
    def test_it_carries_this_products_own_figures(self, model, written) -> None:
        """§0.8 -- a reader must never need the source workbook, and never
        another Section either."""
        for (path, _), product in zip(written, model.products, strict=True):
            text = _text_of(path)
            for value in (product.annual, product.daily, product.batch_size):
                if value is not None:
                    assert str(value.quantize(Decimal("0.01"))) in text

    def test_it_carries_its_own_glossary(self, config, written) -> None:
        dictionary = {str(k) for k in config.mapping("sop.glossary")}
        for path, _ in written:
            printed = {r.cells[0].text for r in _table(path, "Abbreviation").rows[1:]}
            assert printed
            assert printed <= dictionary

    def test_it_carries_its_own_step_index_not_a_block_index(self, model, plan, written) -> None:
        """§0.5 -- a Section carries a step-level index. Listing every Purpose
        and Scope beneath each step turned a 23-step index into 257 entries."""
        for (path, _), product in zip(written, model.products, strict=True):
            steps = [r for r in plan.rows if r.drug == product.name]
            entries = _table(path, "Section").rows[1:]
            assert len(entries) < len(steps) * 3
            assert len(entries) >= len(steps)

    def test_it_names_the_shared_equipment_it_uses(self, model, plan, written) -> None:
        for (path, _), product in zip(written, model.products, strict=True):
            mine = [r for r in plan.maco if product.name in r.cluster.drugs]
            text = _text_of(path)
            for result in mine:
                assert result.cluster.cluster_id in text

    def test_it_cites_volume_zero_rather_than_repeating_it(self, written) -> None:
        """§0.1 -- cross-reference by Part, never duplicate. A Section carrying
        Part I is the monolith the architecture exists to avoid."""
        for path, _ in written:
            text = _text_of(path)
            assert "Master Manual (Volume 0)" in text
            assert "Part I — Common Introduction" not in _headings_of(path)


class TestTheWrittenFiles:
    def test_one_file_per_product_named_by_section(self, model, config, written) -> None:
        assert len(written) == len(model.products)
        for (path, _), product in zip(written, model.products, strict=True):
            assert path.name == booklet_name(config, product.section, product.name)

    def test_two_builds_produce_identical_bytes(self, model, plan, tmp_path: Path) -> None:
        product = model.products[0]
        first, _ = build_booklet(model, plan, product, tmp_path / "a")
        second, _ = build_booklet(model, plan, product, tmp_path / "b")
        assert first.read_bytes() == second.read_bytes()

    def test_the_returned_text_is_what_the_file_says(self, written) -> None:
        """Volume 0's glossary is scanned from this text, so a text that did not
        match the file would give the master manual a glossary for a document
        nobody has."""
        for path, text in written:
            assert "Source Data Basis" in text
            assert len(text) > len(_text_of(path)) // 2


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
    for built in docx.Document(str(path)).tables:
        if built.rows and first_header in [cell.text for cell in built.rows[0].cells]:
            return built
    raise AssertionError(f"no table with a {first_header!r} column in {path.name}")
