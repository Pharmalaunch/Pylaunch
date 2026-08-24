"""Step 3 §16's A22-A25 -- the four assertions the 24 Aug revision added.

Every one is checked twice: once over a workbook that should satisfy it, and
once over a row deliberately broken in the single way the assertion exists to
catch. The second half is the point. Stage C4's review found two assertions
asserting a substring of an unconditional literal -- they could not fail, and a
Critical defect shipped green behind them.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.model import VendorCache, VendorModel
from pharma_layout.vendor.option3 import FAMILY_SUFFIX, REPUTABLE_OEM_TIER, is_option3
from pharma_layout.vendor.options import OPTION_COLUMNS, cluster_for, option_rows
from pharma_layout.vendor.pricechecks import a22, a23, a24, a25

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}

_SUPPORTS = (
    "supports_moc",
    "supports_cleaning",
    "supports_sterilisation",
    "supports_barrier",
    "supports_containment",
    "supports_utilities",
    "supports_environment",
    "supports_qualification",
    "supports_data_integrity",
    "supports_automation",
    "supports_function",
)

_RAW: dict[str, object] = {
    "rank": 1,
    "equipment_model_name": "M-1",
    "manufacturer": "Maker",
    "approx_cost_inr": 1_000_000,
    "cost_basis": "professional estimate",
    "market_rating": 4.0,
    "rated_capacity_display": "500 vials/hour",
    "throughput_limited": False,
    "evidence_level": "E1",
    "source_url": "https://maker.test/m",
    **dict.fromkeys(_SUPPORTS, "supported"),
}


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


def _rows(source, **overrides: object):
    raw: dict[str, object] = {**_RAW, **overrides}
    first = VendorModel.from_json(raw)
    second = VendorModel.from_json({**raw, "rank": 2})
    keys = {cluster_for(source, r) for r in source.requirements}
    cache = VendorCache(entries={k: [first, second] for k in keys})
    return option_rows(source, cache, config=load_config())


def _always(_row) -> bool:
    return True


def _edited(rows, column: str, value: object, *, when=_always):
    """The same rows with one column overwritten -- a workbook a defect wrote.

    The assertions judge the written sheet, so this is how a failure is
    provoked: not by breaking the builder, which would break every check at
    once, but by handing one assertion the row it exists to refuse.
    """
    at = OPTION_COLUMNS.index(column)
    out = []
    for row in rows:
        if when(row):
            cells = list(row)
            cells[at] = value
            out.append(tuple(cells))
        else:
            out.append(row)
    return tuple(out)


class TestA22ModelPrice:
    def test_it_passes_when_every_emitted_row_is_priced(self, source) -> None:
        passed, detail = a22(source, _rows(source))
        assert passed, detail

    def test_it_refuses_an_emitted_row_with_no_number(self, source) -> None:
        """§15: "must be a native numeric INR value for every emitted row"."""
        rows = _edited(_rows(source), "Approx. Model price in INR", "UNRESOLVED")
        passed, detail = a22(source, rows)
        assert not passed
        assert "no numeric INR model price" in detail

    def test_it_refuses_a_zero_price(self, source) -> None:
        rows = _edited(_rows(source), "Approx. Model price in INR", 0)
        assert not a22(source, rows)[0]

    def test_it_refuses_a_status_outside_the_two(self, source) -> None:
        """§15 fixes them: "must be either CONFIRMED or APPROXIMATE"."""
        rows = _edited(_rows(source), "Model Price Status", "PROBABLY")
        passed, detail = a22(source, rows)
        assert not passed
        assert "outside §15's two" in detail

    def test_it_refuses_confirmed_without_an_exact_model_rung(self, source) -> None:
        """§7A: "CONFIRMED is permitted only for P1/P2 exact-model pricing."
        The estimate behind these rows is P6, so relabelling the status alone is
        exactly the overclaim A22 is for."""
        rows = _edited(_rows(source), "Model Price Status", "CONFIRMED")
        passed, detail = a22(source, rows)
        assert not passed
        assert "CONFIRMED without a P1/P2 rung" in detail

    def test_a_row_that_names_no_model_needs_no_price(self, source) -> None:
        """§16's A1 calls such a row "explicitly unresolved". Requiring a price
        of it would require a price for a machine nobody found."""
        passed, detail = a22(source, option_rows(source, VendorCache(), config=None))
        assert passed, detail


class TestA23CostReconciliation:
    def test_it_passes_on_price_times_quantity(self, source) -> None:
        passed, detail = a23(source, _rows(source))
        assert passed, detail

    def test_it_refuses_a_cost_that_is_not_the_product(self, source) -> None:
        rows = _rows(source)
        broken = _edited(rows, "Indicative Equipment Cost INR / Range", 777)
        passed, detail = a23(source, broken)
        assert not passed
        assert "!= 777" in detail

    def test_it_catches_the_defect_the_split_was_made_to_remove(self, source) -> None:
        """Before the revision one column held the per-unit figure and was read
        as the requirement total, so a plant needing three of a machine was
        costed for one. A23 is what makes that arithmetic visible."""
        # A machine slow enough that the plant needs several, which is the
        # case the two columns differ in at all.
        rows = _rows(
            source,
            rated_throughput_per_hour=1,
            production_units_per_hour=1,
            throughput_limited=True,
            throughput_unit="vials",
            rated_capacity_display="1 vial/hour",
        )
        price_at = OPTION_COLUMNS.index("Approx. Model price in INR")
        units_at = OPTION_COLUMNS.index("Number of Equipment Required")
        multiple = [r for r in rows if isinstance(r[units_at], int) and int(r[units_at]) > 1]
        assert multiple, "the fixture must need more than one of something"
        regressed = _edited(
            rows,
            "Indicative Equipment Cost INR / Range",
            multiple[0][price_at],
            when=lambda row: isinstance(row[units_at], int) and int(row[units_at]) > 1,
        )
        assert not a23(source, regressed)[0]


class TestA24ContinuousNoSiteExecution:
    def test_it_passes_when_no_row_claims_a_published_price(self, source) -> None:
        passed, detail = a24(source, _rows(source))
        assert passed, detail

    def test_it_refuses_a_published_claim_with_no_document(self, source) -> None:
        """§7A's P1/P2 rungs need content that was actually retrieved. A claim
        with no source is a site visit asserted rather than made."""
        passed, detail = a24(source, _rows(source, cost_basis="published list price"))
        assert not passed
        assert "no document behind it" in detail

    def test_a_blocked_source_is_not_a_finding(self, source) -> None:
        """§16: "A blocked/inaccessible vendor site cannot cause FAIL by
        itself." A18 is what checks it was named."""
        passed, detail = a24(source, _rows(source, source_status="SOURCE_BLOCKED"))
        assert passed, detail


class TestA25OptionThreeInclusionIntegrity:
    def test_it_passes_on_a_properly_flagged_tier(self, source) -> None:
        passed, detail = a25(source, _rows(source))
        assert passed, detail

    def test_it_refuses_an_option_three_row_that_hides_its_tier(self, source) -> None:
        option_at = OPTION_COLUMNS.index("Option")
        rows = _edited(
            _rows(source),
            "Status / Flags",
            "UNRESOLVED",
            when=lambda row: is_option3(str(row[option_at])),
        )
        passed, detail = a25(source, rows)
        assert not passed
        assert "do not declare §2A's tier" in detail

    def test_it_refuses_a_family_identity_with_no_family_flag(self, source) -> None:
        """§2A's family-level exception "never implies an exact manufacturer
        specification", so a row using it and not saying so is the one
        misrepresentation §2A names."""
        option_at = OPTION_COLUMNS.index("Option")
        rows = _edited(
            _rows(source, equipment_model_name=f"ASDT series{FAMILY_SUFFIX}"),
            "Status / Flags",
            REPUTABLE_OEM_TIER,
            when=lambda row: is_option3(str(row[option_at])),
        )
        passed, detail = a25(source, rows)
        assert not passed
        assert "OPTION3_FAMILY_LEVEL" in detail

    def test_it_refuses_a_conditional_candidate_missing_its_flags(self, source) -> None:
        option_at = OPTION_COLUMNS.index("Option")
        rows = _edited(
            _rows(source, supports_qualification="unknown"),
            "Status / Flags",
            f"{REPUTABLE_OEM_TIER}; CONDITIONAL_CANDIDATE",
            when=lambda row: is_option3(str(row[option_at])),
        )
        passed, detail = a25(source, rows)
        assert not passed
        assert "OPTION3_LIMITED_PUBLIC_DATA" in detail

    def test_options_one_and_two_are_not_judged_by_it(self, source) -> None:
        """§2A's contract is about Option 3. An Option 1 row carrying none of
        its flags is correct, not a finding."""
        option_at = OPTION_COLUMNS.index("Option")
        rows = _edited(
            _rows(source),
            "Status / Flags",
            "UNRESOLVED",
            when=lambda row: not is_option3(str(row[option_at])),
        )
        passed, detail = a25(source, rows)
        assert passed, detail
