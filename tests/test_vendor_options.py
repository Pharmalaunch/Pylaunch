"""The Consolidated Equipment Options Report (Step 4's Task).

A customer-facing document that compares three tiers, so the ways it can be
quietly wrong are the ways a comparison can be: a column in the wrong order, a
cost in the wrong section, a drug list that grows until the table stops being
readable, a figure the reader would have to open another file to check. §0.8 and
§0.10 are both about exactly that, and neither raises when it is broken.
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
from pharma_layout.tiers.model import build_tier_model
from pharma_layout.tiers.source import read_source
from pharma_layout.vendor.layout import layout_svg, zones_of
from pharma_layout.vendor.options_report import TITLE, build_options_report, comparison_rows
from pharma_layout.vendor.vendors import VendorCache, build_vendor_list, write_vendor_list


@pytest.fixture(scope="module")
def config():
    return load_config()


@pytest.fixture(scope="module")
def model(drugs_list: Path, config, tmp_path_factory: pytest.TempPathFactory):
    tmp = tmp_path_factory.mktemp("options")
    flat = write_matrix(build(read_drugs(drugs_list)), tmp / "em1.xlsx")
    two_tab = write_release(combine(flat), tmp / "em2.xlsx").path
    rows, _ = build_vendor_list(combine(two_tab), VendorCache(), config=load_config())
    vendor = write_vendor_list(rows, tmp / "vendors.xlsx")
    return build_tier_model(
        read_source(two_tab, vendor),
        config,
        working_days=300,
        operating_hours=16,
        oee=Decimal("0.80"),
    )


@pytest.fixture(scope="module")
def report(model, tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_options_report(model, tmp_path_factory.mktemp("report"))


class TestTheComparisonTable:
    def test_it_carries_every_criterion_the_pack_declares(self, model) -> None:
        declared = [str(c["label"]) for c in model.config.seq("sop.comparison_criteria")]
        assert [values[0] for values in comparison_rows(model)] == declared

    def test_one_column_per_option_and_no_cell_left_empty(self, model) -> None:
        """An empty cell in a comparison a customer is deciding from reads as
        "no difference" when it means "nobody computed it"."""
        for values in comparison_rows(model):
            assert len(values) == 1 + len(model.plans)
            assert all(cell.strip() for cell in values)

    def test_a_criterion_with_no_renderer_is_refused_by_name(self, model) -> None:
        """A declared criterion with nothing behind it would print a blank
        column rather than failing, which is the whole reason for the table."""
        from pharma_layout.errors import ReportError  # noqa: PLC0415
        from pharma_layout.vendor import options_report as options  # noqa: PLC0415

        with pytest.raises(ReportError) as caught:
            options._criterion(model, model.plans[0], "a_criterion_nobody_wrote")
        assert caught.value.code == "E-RPT-031"

    def test_the_automation_row_distinguishes_options_that_share_a_tier_set(
        self, model
    ) -> None:
        """Options are labelled by cost, not by automation, so two of them can
        hold the same tiers and differ entirely in how much of each. A bare set
        said "Manual; Semi-Automated" for both and distinguished nothing."""
        rendered = {plan.option: "; ".join(plan.automation_levels) for plan in model.plans}
        assert len(set(rendered.values())) == len(rendered)


class TestTheEquipmentSelectionTable:
    def test_the_columns_are_the_eight_the_section_names_in_its_order(
        self, report: Path
    ) -> None:
        """§2 fixes the left-to-right order. A reordered table is still readable
        and still wrong, which is why the order is asserted and not eyeballed."""
        from pharma_layout.vendor.options_report import _SELECTION_COLUMNS  # noqa: PLC0415

        headers = _headers_of(report)
        assert list(_SELECTION_COLUMNS) in headers
        assert _SELECTION_COLUMNS[0] == "Process / Operation"
        assert _SELECTION_COLUMNS[3] == "Qty"

    def test_it_carries_no_cost_column(self) -> None:
        """§2: "The Equipment Selection table must not contain any equipment
        cost columns; all cost figures appear only in the Cost Estimate
        section." """
        from pharma_layout.vendor.options_report import _SELECTION_COLUMNS  # noqa: PLC0415

        joined = " ".join(_SELECTION_COLUMNS).casefold()
        assert "cost" not in joined
        assert "inr" not in joined

    def test_a_shared_line_appears_once_naming_every_product(self, model) -> None:
        plan = model.plans[0]
        limit = model.config.integer("sop.inline_drug_list_limit")
        shared = [line for line in plan.lines if len(line.drugs) > 1]
        assert shared, "the fixture must hold at least one shared line"
        for line in shared:
            served = line.products_served(limit)
            assert all(drug in served for drug in line.drugs)

    def test_a_long_product_list_becomes_a_count_and_a_pointer(self, model) -> None:
        """§0.10 -- beyond the threshold, a table row states the count and
        references the Drug Utilization Index. Enumerating forty names inline
        is how a table stops being one."""
        line = model.plans[0].lines[0]
        assert "Drug Utilization Index" in line.products_served(0)
        assert str(len(line.drugs)) in line.products_served(0)


class TestTheCostSection:
    def test_the_columns_are_the_six_the_section_names(self, report: Path) -> None:
        headers = _headers_of(report)
        for choice in ("1", "2"):
            expected = [
                "Major Equipment Item",
                f"Model (Choice {choice})",
                "Qty",
                "Market Rating",
                "Unit Cost (INR)",
                "Line Total (INR)",
            ]
            assert expected in headers, choice

    def test_the_lines_sum_to_the_stated_total(self, model) -> None:
        for plan in model.plans:
            for choice in model.source.choices() or ("1",):
                lines = sum(
                    (cost for line in plan.lines if (cost := line.cost(choice)) is not None),
                    Decimal(0),
                )
                assert lines == plan.capex(choice)

    def test_an_unpriced_line_is_named_rather_than_estimated(self, model) -> None:
        """The total is understated by whatever they cost, and the document has
        to say so -- a total that silently omits machines is worse than none."""
        plan = model.plans[0]
        unpriced = plan.unpriced("1")
        assert len(unpriced) == len(plan.lines), "the empty-cache fixture prices nothing"
        assert plan.capex("1") == 0


class TestSelfContainment:
    def test_the_source_data_basis_reproduces_every_production_figure(
        self, model, report: Path
    ) -> None:
        """§0.8 -- a reader must never need the source workbook. Citing a
        filename does not satisfy it; the figure has to be on the page."""
        text = _text_of(report)
        for product in model.products:
            assert product.name in text
            for value in (product.annual, product.batch_size):
                if value is not None:
                    assert str(value.quantize(Decimal("0.01"))) in text

    def test_the_operating_basis_is_stated_not_referenced(
        self, model, report: Path
    ) -> None:
        text = _text_of(report)
        assert str(model.working_days) in text
        assert str(model.operating_hours) in text
        assert str(model.oee) in text

    def test_the_provenance_note_is_on_the_first_page(self, model, report: Path) -> None:
        """Before the numbers, not after them: a reader meets the caveat while
        deciding whether to trust the figures, not once they already have."""
        paragraphs = [p.text for p in docx.Document(str(report)).paragraphs]
        note = model.config.text("sop.provenance_note")
        assert note in paragraphs
        assert paragraphs.index(note) < paragraphs.index("1  Executive Overview")

    def test_no_effective_date_is_generated_from_the_clock(self, report: Path) -> None:
        """A generated date changes the bytes every run and makes two identical
        packages look like two revisions of one."""
        assert "On approval by the signatories" in _text_of(report)


class TestTheDocumentShape:
    def test_it_opens_with_the_title_and_the_contents(self, report: Path) -> None:
        headings = _headings_of(report)
        assert headings[0] == TITLE
        assert headings[1] == "Table of Contents"

    def test_one_numbered_section_per_option_starting_at_two(
        self, model, report: Path
    ) -> None:
        headings = _headings_of(report)
        for index, plan in enumerate(model.plans, start=2):
            assert f"{index}  Option {plan.option}" in headings

    def test_it_ends_with_the_last_options_assumptions(self, model, report: Path) -> None:
        """The Output Requirements: "The report concludes with the final
        option's section ... it carries no separate closing, document-notes, or
        endmatter section." """
        last = len(model.plans) + 1
        assert _headings_of(report)[-1] == f"{last}.5  Assumptions and Notes"

    def test_two_builds_produce_identical_bytes(self, model, tmp_path: Path) -> None:
        first = build_options_report(model, tmp_path / "a").read_bytes()
        second = build_options_report(model, tmp_path / "b").read_bytes()
        assert first == second


class TestTheLayoutSchematic:
    def test_zones_are_the_matrix_stages_in_process_order(self, model) -> None:
        zones = zones_of(model.plans[0])
        assert zones
        assert [z.sequence for z in zones] == sorted(z.sequence for z in zones)

    def test_every_unit_of_the_option_lands_in_exactly_one_zone(self, model) -> None:
        plan = model.plans[0]
        assert sum(zone.units for zone in zones_of(plan)) == plan.units

    def test_the_drawing_names_no_drug(self, model) -> None:
        """§0.10 -- diagrams summarise by zone and category with unit counts,
        never by enumerating the products. At 200 drugs the alternative is a
        drawing nobody can read."""
        svg = layout_svg(model.plans[0]).decode("utf-8")
        for product in model.products:
            assert product.name not in svg

    def test_the_drawing_is_a_pure_function_of_the_option(self, model) -> None:
        assert layout_svg(model.plans[0]) == layout_svg(model.plans[0])


def _text_of(path: Path) -> str:
    document = docx.Document(str(path))
    parts = [p.text for p in document.paragraphs]
    parts.extend(
        cell.text for table in document.tables for row in table.rows for cell in row.cells
    )
    return "\n".join(parts)


def _headings_of(path: Path) -> list[str]:
    return [
        p.text
        for p in docx.Document(str(path)).paragraphs
        if p.style.name.startswith("Heading")
    ]


def _headers_of(path: Path) -> list[list[str]]:
    return [
        [cell.text for cell in table.rows[0].cells]
        for table in docx.Document(str(path)).tables
        if table.rows
    ]
