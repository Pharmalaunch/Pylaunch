"""Step 3 §7A -- the model-price ladder, and the two columns it fills.

§7A is the revision's largest single addition: a numeric INR price is now
mandatory on every emitted row, and the status beside it is a claim about which
rung of a six-rung ladder the figure came from. The tests here are about the
*ladder*, not about any one figure -- a price cell that reads 240000 is right or
wrong depending only on what supported it.
"""

from __future__ import annotations

from decimal import Decimal

from pharma_layout.vendor.evidence import (
    UNAVAILABLE,
    UNSTATED,
    confidence,
    dimension_level,
    technical_of,
)
from pharma_layout.vendor.model import COST_BASES, VendorModel
from pharma_layout.vendor.price import (
    APPROXIMATE,
    CONFIRMED,
    PROHIBITED_BASES,
    RUNGS,
    indicative_cost,
    model_price,
    price_status,
    rung_of,
)


def _model(**over: object) -> VendorModel:
    base: dict[str, object] = {
        "rank": 1,
        "model": "M-1",
        "manufacturer": "Maker",
        "cost_inr": 1_000_000,
        "market_rating": Decimal("4"),
        "capacity_display": "1000/h",
        "throughput_per_hour": Decimal("1000"),
        "throughput_unit": "units/h",
        "production_per_hour": Decimal("1000"),
        "throughput_limited": False,
    }
    return VendorModel(**{**base, **over})  # type: ignore[arg-type]


class TestTheLadderIsSectionSevenAs:
    def test_it_has_the_six_rungs_the_script_names(self) -> None:
        assert RUNGS == ("P1", "P2", "P3", "P4", "P5", "P6")

    def test_every_cost_basis_the_lookup_may_answer_reaches_a_rung(self) -> None:
        """A basis with no rung is a price whose status cannot be decided, and
        §7A gives every emitted row a status."""
        for basis in COST_BASES:
            model = _model(cost_basis=basis, cost_low_inr=None, cost_high_inr=None)
            if basis in PROHIBITED_BASES:
                assert rung_of(model) is None, basis
            else:
                assert rung_of(model) in RUNGS, basis

    def test_only_an_exact_model_source_reaches_confirmed(self) -> None:
        """§7A: "CONFIRMED is permitted only for P1/P2 exact-model pricing.
        P3-P6 ... are APPROXIMATE."""
        assert [price_status(rung) for rung in RUNGS] == [
            CONFIRMED, CONFIRMED, APPROXIMATE, APPROXIMATE, APPROXIMATE, APPROXIMATE
        ]


class TestWhatTheStatusClaims:
    def test_a_published_price_is_confirmed(self) -> None:
        model = _model(cost_basis="published list price", price_source_url="http://x/p")
        assert rung_of(model) == "P1"
        assert price_status(rung_of(model)) == CONFIRMED

    def test_a_distributor_listing_is_confirmed_at_p2(self) -> None:
        model = _model(cost_basis="distributor listing", price_source_url="http://x/p")
        assert rung_of(model) == "P2"

    def test_an_estimate_is_p6_and_never_confirmed(self) -> None:
        model = _model(cost_basis="professional estimate")
        assert rung_of(model) == "P6"
        assert price_status(rung_of(model)) == APPROXIMATE

    def test_a_comparable_is_never_claimed_as_the_same_manufacturers(self) -> None:
        """P4 is "closest same-manufacturer family/model price" and P5 is
        another manufacturer's. `cost_basis` says only "comparable model", so
        claiming P4 would assert a sameness nothing recorded -- the weaker rung
        is the one the evidence carries."""
        assert rung_of(_model(cost_basis="comparable model")) == "P5"

    def test_a_used_listing_may_not_price_a_model_at_all(self) -> None:
        """§7A: "Used, refurbished, auction, liquidation and distressed-sale
        prices are prohibited as the model-price basis"."""
        assert "used market listing" in PROHIBITED_BASES
        model = _model(cost_basis="used market listing", price_source_url="http://x/u")
        assert rung_of(model) is None
        assert model_price(model) is None


class TestTheRangeRule:
    def test_a_banded_figure_is_a_midpoint_and_so_approximate(self) -> None:
        """§7A: "Because the single displayed value is derived from a range,
        Model Price Status = APPROXIMATE." Even off a published source."""
        banded = _model(
            cost_basis="published list price",
            price_source_url="http://x/p",
            cost_low_inr=900_000,
            cost_high_inr=1_200_000,
        )
        assert rung_of(banded) == "P3"
        assert price_status(rung_of(banded)) == APPROXIMATE

    def test_an_unbanded_published_figure_stays_confirmed(self) -> None:
        assert rung_of(_model(cost_basis="published list price")) == "P1"


class TestThePriceIsPerUnitAndTheCostIsNot:
    def test_the_model_price_is_one_units_figure(self) -> None:
        """§7A: "Approx. Model price in INR is per one model/configuration unit
        and is not multiplied by Number of Equipment Required."""
        model = _model(cost_inr=2_500_000, cost_basis="professional estimate")
        assert model_price(model) == 2_500_000

    def test_an_unlabelled_figure_prices_nothing(self) -> None:
        """`unstated` is the basis a cache entry written before the field
        existed carries. Reading it as P6 would claim a "professional budgetary
        estimate based on ... comparables" on its behalf, which is the
        fabrication §1 forbids -- so it reaches no rung and states no price."""
        assert _model().cost_basis == "unstated"
        assert rung_of(_model()) is None
        assert model_price(_model()) is None

    def test_the_indicative_cost_is_the_requirement_level_amount(self) -> None:
        """§15: Indicative Equipment Cost "represents the best-supported
        requirement/configuration-level cost for the Number of Equipment
        Required", and A23 reconciles the two."""
        assert indicative_cost(2_500_000, 3) == 7_500_000

    def test_an_unresolved_quantity_leaves_the_cost_unresolved(self) -> None:
        """A23 reconciles a product. With one factor unknown there is no
        product, and a figure standing in for one would be the fabrication §1
        forbids."""
        assert indicative_cost(2_500_000, None) is None
        assert indicative_cost(None, 3) is None


class TestTheEvidenceCellCarriesThreeFacts:
    """§7A: "Evidence strength, confidence, Facility Use Status and price status
    must reflect the actual rung used"."""

    def test_it_names_the_technical_dimension_and_price_evidence(self) -> None:
        cell = confidence(
            technical="E1",
            dimensions=dimension_level("professional estimate"),
            rung="P6",
            status=APPROXIMATE,
        )
        assert cell == "Technical E1 / Dimensions E5 / Price P6 (APPROXIMATE)"

    def test_a_dimension_basis_maps_onto_section_sevens_ladder(self) -> None:
        """Three of the four values `filler.PROMPT` allows *are* §7's own
        definitions in other words, so this is a translation, not a grading."""
        assert dimension_level("manufacturer datasheet") == "E1"
        assert dimension_level("comparable model") == "E4"
        assert dimension_level("professional estimate") == "E5"
        assert dimension_level("unavailable") == UNAVAILABLE

    def test_an_unrecognised_basis_claims_no_level(self) -> None:
        assert dimension_level("a note somebody typed") == UNSTATED

    def test_the_technical_level_reads_back_out(self) -> None:
        """§16's A4, A5 and A20 each judge the technical evidence and were
        written when the cell held nothing else."""
        cell = confidence(technical="E3", dimensions="E5", rung="P5", status=APPROXIMATE)
        assert technical_of(cell) == "E3"

    def test_a_cell_that_is_not_composite_survives_the_read(self) -> None:
        assert technical_of("UNRESOLVED") == "UNRESOLVED"
