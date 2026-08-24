"""Step 3 §13 -- weighted ranking, and the score §9 withholds.

§13 gives the weighting outright and then constrains when it may be applied at
all: "Rank only after hard gates." §9 says the same from the other side -- a row
carrying an unresolved mandatory condition "must not receive an ordinary
compliant Technical Fit Score or be ranked as a released Choice".

The failures this guards:

* **A score on an ungated row.** A number in column 36 reads as a compliance
  judgement; putting one on a candidate whose sterilisation nobody established
  is the exact claim §9 forbids.
* **A tuned weight.** §13 names the six percentages, so they are a
  transcription. A configurable weight is a way to tune a run into compliance.
* **An unstable order.** Two candidates scoring alike must order the same way
  on every run, or the cache stops being the reproducibility guarantee.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.gates import gate_report
from pharma_layout.vendor.model import Sizing, VendorModel
from pharma_layout.vendor.ranking import OPTION3_WEIGHTS, WEIGHTS, Candidate, fit_score, tie_break

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}

_SUPPORT_FIELDS = (
    "supports_moc",
    "supports_cleaning",
    "supports_sterilisation",
    "supports_barrier",
    "supports_containment",
    "supports_automation",
    "supports_utilities",
    "supports_environment",
    "supports_qualification",
)


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


@pytest.fixture
def sterile(source):
    from dataclasses import replace  # noqa: PLC0415

    return replace(
        source.requirements[0],
        contact_product="Yes",
        cip="Yes",
        sip="Yes",
        grade="Grade A (local zone) with Grade B background",
    )


def _model(**overrides: object) -> VendorModel:
    return VendorModel.from_json(
        {
            "rank": 1,
            "equipment_model_name": "M-1",
            "manufacturer": "Maker",
            "approx_cost_inr": 1_000_000,
            "market_rating": 4.0,
            "rated_capacity_display": "500 vials/hour",
            "throughput_limited": False,
            "evidence_level": "E2",
            **{**dict.fromkeys(_SUPPORT_FIELDS, "supported"), **overrides},
        }
    )


def _sizing(**overrides: object) -> Sizing:
    fields: dict[str, object] = {
        "demand_per_day": Decimal(1000),
        "effective_capacity": Decimal(1200),
        "units": 1,
        "rate_limited": True,
    }
    fields.update(overrides)
    return Sizing(**fields)  # type: ignore[arg-type]


def _report(requirement, model, sizing=None, structure="SINGLE"):
    return gate_report(requirement, model, structure=structure, sizing=sizing)


def _candidate(choice: int, total: int, **overrides: object) -> Candidate:
    fields: dict[str, object] = {
        "choice": choice,
        "total": total,
        "evidence": "E1",
        "margin": Decimal("0.2"),
        "readiness": Decimal(1),
        "envelope": Decimal(10),
        "cost": 1_000_000,
    }
    fields.update(overrides)
    return Candidate(**fields)  # type: ignore[arg-type]


class TestTheWeights:
    def test_they_are_section_thirteens_six(self) -> None:
        """§13: "GMP/process fit 35%; capacity fit 20%; evidence/facility-
        readiness confidence 20%; maintainability/service/qualification support
        10%; utility/environment fit 10%; commercial fit to Option 5%"."""
        assert WEIGHTS == {
            "gmp": 35,
            "capacity": 20,
            "evidence": 20,
            "service": 10,
            "utility": 10,
            "commercial": 5,
        }

    def test_they_sum_to_one_hundred(self) -> None:
        assert sum(WEIGHTS.values()) == 100


class TestSectionNineWithholdsTheScore:
    def test_an_unresolved_row_scores_none(self, sterile) -> None:
        model = _model(supports_sterilisation="unknown")
        report = _report(sterile, model, _sizing())
        assert report.status == "HARD_GATE_UNRESOLVED"
        assert fit_score(model, report=report, sizing=_sizing()) is None

    def test_a_rejected_row_scores_none(self, sterile) -> None:
        model = _model(supports_barrier="not_supported")
        report = _report(sterile, model, _sizing())
        assert fit_score(model, report=report, sizing=_sizing()) is None

    def test_a_released_row_scores(self, sterile) -> None:
        model = _model()
        score = fit_score(model, report=_report(sterile, model, _sizing()), sizing=_sizing())
        assert score is not None
        assert 0 <= score.total <= 100

    def test_the_legacy_cache_scores_nothing(self, sterile) -> None:
        """Measured: no tracked entry answers a gate, so no row is ranked."""
        bare = VendorModel.from_json(
            {
                "rank": 1,
                "equipment_model_name": "M-1",
                "manufacturer": "Maker",
                "approx_cost_inr": 1,
                "market_rating": 4.0,
                "rated_capacity_display": "x",
                "throughput_limited": False,
            }
        )
        assert fit_score(bare, report=_report(sterile, bare, _sizing()), sizing=_sizing()) is None


class TestTheSubScores:
    def test_every_axis_either_table_weighs_is_scored(self, sterile) -> None:
        """One set of parts serves both of §13's weightings. A part is a
        measurement of the candidate and does not become untrue because this
        tier does not weigh it, so the score carries all seven and the table
        decides which count -- which is what lets a reader compare an Option 1
        and an Option 3 row on the same axis."""
        model = _model()
        score = fit_score(model, report=_report(sterile, model, _sizing()), sizing=_sizing())
        assert score is not None
        assert set(score.parts) == set(WEIGHTS) | set(OPTION3_WEIGHTS)

    def test_option_three_is_scored_on_its_own_six(self, sterile) -> None:
        """§13 gained a second table on 24 Aug. An Option 3 row weighs
        established OEM capability at 15% and does not weigh utilities at all,
        so the same candidate scores differently under each."""
        model = _model()
        report, sizing = _report(sterile, model, _sizing()), _sizing()
        ordinary = fit_score(model, report=report, sizing=sizing, option="1 - Premium")
        third = fit_score(model, report=report, sizing=sizing, option="3 - Lowest-cost")
        assert ordinary is not None and third is not None
        assert ordinary.total != third.total

    def test_e1_evidence_outscores_e5(self, sterile) -> None:
        strong, weak = _model(evidence_level="E1"), _model(evidence_level="E5")
        got = [
            fit_score(m, report=_report(sterile, m, _sizing()), sizing=_sizing())
            for m in (strong, weak)
        ]
        assert got[0] is not None and got[1] is not None
        assert got[0].parts["evidence"] > got[1].parts["evidence"]

    def test_an_unstated_level_scores_zero_not_a_middling_default(self, sterile) -> None:
        """"Nobody asked" is not partial confidence."""
        model = _model(evidence_level="UNSTATED")
        score = fit_score(model, report=_report(sterile, model, _sizing()), sizing=_sizing())
        assert score is not None
        assert score.parts["evidence"] == 0

    def test_a_unit_mismatch_costs_capacity(self, sterile) -> None:
        model = _model()
        clean = fit_score(model, report=_report(sterile, model, _sizing()), sizing=_sizing())
        muddled = fit_score(
            model,
            report=_report(sterile, model, _sizing()),
            sizing=_sizing(unit_mismatch="kg/h against vials/day"),
        )
        assert clean is not None and muddled is not None
        assert clean.parts["capacity"] > muddled.parts["capacity"]

    def test_capacity_below_demand_scores_zero(self, sterile) -> None:
        model = _model()
        score = fit_score(
            model,
            report=_report(sterile, model, _sizing()),
            sizing=_sizing(effective_capacity=Decimal(100), units=1),
        )
        assert score is not None
        assert score.parts["capacity"] == 0

    def test_practical_headroom_beats_gross_oversizing(self, sterile) -> None:
        """§9 asks for "practical headroom", not maximum: a plant sized at
        three times demand is over-bought, not better."""
        model = _model()
        tight = fit_score(
            model, report=_report(sterile, model, _sizing()), sizing=_sizing()
        )
        gross = fit_score(
            model,
            report=_report(sterile, model, _sizing()),
            sizing=_sizing(effective_capacity=Decimal(4000)),
        )
        assert tight is not None and gross is not None
        assert tight.parts["capacity"] > gross.parts["capacity"]


class TestTheTieBreak:
    """§13: stronger evidence -> larger margin -> readiness -> smaller envelope
    -> lower cost."""

    def test_the_higher_score_wins_outright(self) -> None:
        low, high = _candidate(1, 70), _candidate(2, 90)
        assert tie_break([low, high])[0] is high

    def test_stronger_evidence_wins_an_equal_score(self) -> None:
        weaker = _candidate(1, 80, evidence="E3", cost=1_000_000)
        stronger = _candidate(2, 80, evidence="E1", cost=9_000_000)
        assert tie_break([weaker, stronger])[0] is stronger

    def test_a_larger_margin_wins_when_evidence_ties(self) -> None:
        thin = _candidate(1, 80, margin=Decimal("0.05"))
        roomy = _candidate(2, 80, margin=Decimal("0.30"))
        assert tie_break([thin, roomy])[0] is roomy

    def test_a_smaller_envelope_wins_when_readiness_ties(self) -> None:
        big = _candidate(1, 80, envelope=Decimal(30))
        small = _candidate(2, 80, envelope=Decimal(10))
        assert tie_break([big, small])[0] is small

    def test_lower_cost_wins_when_all_else_ties(self) -> None:
        dear = _candidate(1, 80, cost=9_000_000)
        cheap = _candidate(2, 80, cost=1_000_000)
        assert tie_break([dear, cheap])[0] is cheap

    def test_the_order_does_not_depend_on_the_input_order(self) -> None:
        """The determinism guarantee `test_static_guards` protects: the same
        pool must order the same way however it arrived."""
        pool = [_candidate(n, 80, cost=cost) for n, cost in enumerate((3, 1, 2), start=1)]
        assert [c.cost for c in tie_break(pool)] == [
            c.cost for c in tie_break(list(reversed(pool)))
        ]

    def test_two_identical_candidates_order_by_choice(self) -> None:
        """Every earlier key ties, so the last one has to be total -- otherwise
        the order is whatever sort stability happens to give."""
        first, second = _candidate(1, 80), _candidate(2, 80)
        assert [c.choice for c in tie_break([second, first])] == [1, 2]
