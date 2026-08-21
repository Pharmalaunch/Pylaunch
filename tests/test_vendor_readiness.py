"""Step 3 §12 -- row-level Facility Use Status, and §14's release gate.

§12 asks one question of every row: may the facility stage size a room from
this. The failure it guards is the optimistic status -- a row marked
VERIFIED_FOR_LAYOUT on an estimated dimension tells the facility stage a room
size is settled when it rests on a professional estimate, and telling those two
apart is §12's whole purpose. The ladder errs downward by design: PROVISIONAL's
bound "must not understate likely space", and NOT_READY "must not silently drive
final room dimensions".

§14's gate is the second half, and it forbids the obvious implementation by
name: it "must not be replaced by a simple average of row statuses", and its
EFFICIENCY RULE says the gate is "based on equipment that may actually be
selected". A rejected Choice 2 is not a finding about the plant.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.capacity import capacity_report
from pharma_layout.vendor.envelope import envelope_of
from pharma_layout.vendor.gates import gate_report
from pharma_layout.vendor.model import Sizing, VendorModel
from pharma_layout.vendor.readiness import STATUSES, status_of

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}

_SUPPORT_FIELDS = (
    "supports_moc",
    "supports_cleaning",
    "supports_sterilisation",
    "supports_barrier",
    "supports_containment",
    "supports_automation",
    "supports_utilities",
    "supports_qualification",
    "supports_environment",
)


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


@pytest.fixture
def sterile(source):
    """A requirement that binds every §9 product gate."""
    return replace(
        source.requirements[0],
        contact_product="Yes",
        cip="Yes",
        sip="Yes",
        grade="Grade A (local zone) with Grade B background",
    )


def _model(**overrides: object) -> VendorModel:
    """A candidate that passes every gate and states a body and clearances."""
    return VendorModel.from_json(
        {
            "rank": 1,
            "equipment_model_name": "M-1",
            "manufacturer": "Maker",
            "approx_cost_inr": 1_000_000,
            "market_rating": 4.0,
            "rated_capacity_display": "500 vials/hour",
            "throughput_limited": False,
            "evidence_level": "E5",
            "dimension_source": "professional estimate",
            "service_clearance": "front 1.5 m, sides 1.0 m, rear 0.5 m",
            "length_m": 3.0,
            "width_m": 2.0,
            "height_m": 2.0,
            **{**dict.fromkeys(_SUPPORT_FIELDS, "supported"), **overrides},
        }
    )


def _sizing(**overrides: object) -> Sizing:
    fields: dict[str, object] = {
        "demand_per_day": Decimal(1000),
        "effective_capacity": Decimal(1500),
        "units": 1,
        "rate_limited": True,
    }
    fields.update(overrides)
    return Sizing(**fields)  # type: ignore[arg-type]


def _status(
    requirement,
    model: VendorModel | None,
    *,
    sizing: Sizing | None = None,
    envelope_model: VendorModel | None = None,
    structure: str = "SINGLE",
) -> tuple[str, str]:
    """`status_of` with the four findings §12 weighs, built from real helpers."""
    sizing = _sizing() if sizing is None else sizing
    report = gate_report(requirement, model, structure=structure, sizing=sizing)
    capacity = capacity_report(requirement, model, sizing)
    source_model = model if envelope_model is None else envelope_model
    envelope = None if source_model is None else envelope_of(source_model)
    return status_of(
        requirement,
        model,
        report=report,
        capacity=capacity,
        envelope=envelope,
        structure=structure,
    )


class TestTheLadder:
    def test_it_is_section_twelves_three_best_first(self) -> None:
        assert STATUSES == (
            "VERIFIED_FOR_LAYOUT",
            "PROVISIONAL_FOR_LAYOUT",
            "NOT_READY_FOR_LAYOUT",
        )


class TestWhatVerifiedRequires:
    def test_a_datasheet_dimension_at_e1_verifies(self, sterile) -> None:
        found, _ = _status(
            sterile, _model(dimension_source="manufacturer datasheet", evidence_level="E1")
        )
        assert found == "VERIFIED_FOR_LAYOUT"

    def test_an_estimated_dimension_does_not(self, sterile) -> None:
        """Every model in the tracked cache is here: measured, `dimension_source`
        is a professional estimate on 50 of 56 and a comparable model on 6."""
        found, reason = _status(
            sterile, _model(dimension_source="professional estimate", evidence_level="E5")
        )
        assert found == "PROVISIONAL_FOR_LAYOUT"
        assert "estimate" in reason.casefold()

    def test_a_datasheet_without_e1_evidence_does_not(self, sterile) -> None:
        """§12 asks for identity *and* dimensions verified. The two fields answer
        different halves and one alone is not both."""
        found, _ = _status(
            sterile, _model(dimension_source="manufacturer datasheet", evidence_level="E4")
        )
        assert found == "PROVISIONAL_FOR_LAYOUT"

    def test_e1_evidence_without_a_datasheet_does_not(self, sterile) -> None:
        """The other half of the same rule."""
        found, _ = _status(
            sterile, _model(dimension_source="comparable model", evidence_level="E1")
        )
        assert found == "PROVISIONAL_FOR_LAYOUT"


class TestTheThreeVetoes:
    """§12: "No row can be VERIFIED_FOR_LAYOUT while unresolved quantity,
    missing mandatory composite component, or unbounded installation/service
    requirement could enlarge the room"."""

    def _verified_model(self, **overrides: object) -> VendorModel:
        return _model(
            dimension_source="manufacturer datasheet", evidence_level="E1", **overrides
        )

    def test_an_unresolved_quantity_caps_the_row(self, sterile) -> None:
        """The reachable path: §9's capacity gate passes (a sizing exists and
        its units reconcile) but no quantity follows, because the model is
        rate-limited with no effective capacity. An unreconciled *unit basis*
        does not reach here -- §9 refuses to release that row first."""
        found, reason = _status(
            sterile,
            self._verified_model(),
            sizing=_sizing(effective_capacity=None, rate_limited=True),
        )
        assert found == "PROVISIONAL_FOR_LAYOUT"
        assert "quantity" in reason.casefold()

    def test_an_unreconciled_unit_basis_is_stopped_by_section_nine_first(
        self, sterile
    ) -> None:
        """Not a §12 veto at all: §9's capacity gate returns UNRESOLVED, so the
        candidate is never released and the row is NOT_READY. Pinned because
        §12's text lists it and a reader may expect it here."""
        found, reason = _status(
            sterile,
            self._verified_model(),
            sizing=_sizing(unit_mismatch="kg/h against vials/day"),
        )
        assert found == "NOT_READY_FOR_LAYOUT"
        assert "gate" in reason.casefold()

    def test_an_unbounded_envelope_caps_the_row(self, sterile) -> None:
        found, reason = _status(
            sterile,
            self._verified_model(),
            envelope_model=self._verified_model(service_clearance=""),
        )
        assert found != "VERIFIED_FOR_LAYOUT"
        assert "envelope" in reason.casefold()

    def test_a_composite_is_stopped_by_section_nine_first(self, sterile) -> None:
        """§12 lists "missing mandatory composite component" among its vetoes,
        but §9's complete function gate returns UNRESOLVED for every
        COMPOSITE_MANDATORY structure -- so the row is NOT_READY before §12
        weighs anything. `readiness` deliberately carries no composite branch;
        this test is what pins the behaviour wherever it comes from."""
        found, reason = _status(
            sterile, self._verified_model(), structure="COMPOSITE_MANDATORY"
        )
        assert found == "NOT_READY_FOR_LAYOUT"
        assert "gate" in reason.casefold()

    def test_one_veto_alone_still_leaves_a_usable_bound(self, sterile) -> None:
        """§12's PROVISIONAL is for exactly this: one unresolved fact, bounded."""
        found, _ = _status(
            sterile,
            self._verified_model(),
            envelope_model=self._verified_model(service_clearance=""),
        )
        assert found == "PROVISIONAL_FOR_LAYOUT"


class TestWhatIsNotReady:
    def test_no_candidate_is_not_ready(self, sterile) -> None:
        assert _status(sterile, None)[0] == "NOT_READY_FOR_LAYOUT"

    def test_an_ungated_candidate_is_not_ready(self, sterile) -> None:
        """§9 did not release it, so it is not a layout input at all."""
        found, reason = _status(sterile, _model(supports_utilities="unknown"))
        assert found == "NOT_READY_FOR_LAYOUT"
        assert "gate" in reason.casefold()

    def test_two_unresolved_facts_are_a_gap_not_a_bound(self, sterile) -> None:
        """§12: PROVISIONAL is "permitted only when a conservative, transparent,
        technically defensible bound makes conceptual facility planning safe"."""
        found, _ = _status(
            sterile,
            _model(),
            sizing=_sizing(unit_mismatch="kg"),
            envelope_model=_model(service_clearance=""),
        )
        assert found == "NOT_READY_FOR_LAYOUT"


class TestTheReasonIsAlwaysStated:
    @pytest.mark.parametrize(
        "model_kind", ["none", "plain", "verified", "ungated"]
    )
    def test_every_status_carries_why(self, sterile, model_kind: str) -> None:
        """A status without a reason is a verdict a reader cannot act on, and
        §12's whole ladder is about what a reader may rely on."""
        built = {
            "none": None,
            "plain": _model(),
            "verified": _model(dimension_source="manufacturer datasheet", evidence_level="E1"),
            "ungated": _model(supports_moc="unknown"),
        }[model_kind]
        _, reason = _status(sterile, built)
        assert reason.strip()
        assert len(reason) > 20, reason


# --------------------------------------------------------------- §14's gate

from pharma_layout.vendor.options import OPTION_COLUMNS  # noqa: E402
from pharma_layout.vendor.readiness import RELEASES, release_of  # noqa: E402


def _sheet_row(**cells: object) -> tuple[object, ...]:
    """One Vendor Options row, in §15's column order."""
    values: dict[str, object] = dict.fromkeys(OPTION_COLUMNS, "")
    values.update(
        {
            "Equipment Requirement ID": "ER-0001",
            "Option": "1 - Premium",
            "Configuration Variant": "MAIN",
            "Choice": 1,
            "Technical Fit Score": "80",
            "Facility Use Status": "PROVISIONAL_FOR_LAYOUT",
        }
    )
    values.update(cells)
    return tuple(values[column] for column in OPTION_COLUMNS)


def _only(found: dict) -> tuple[str, str]:
    assert len(found) == 1, found
    return next(iter(found.values()))


class TestSectionFourteenIsNotATally:
    """§14: the gate "must not be replaced by a simple average of row statuses"."""

    def test_a_not_ready_alternate_does_not_block_the_configuration(self) -> None:
        """§14's EFFICIENCY RULE: the gate is "based on equipment that may
        actually be selected". Choice 2 is a rejected alternate, not the plant."""
        found = release_of(
            [
                _sheet_row(choice=1, **{"Facility Use Status": "PROVISIONAL_FOR_LAYOUT"}),
                _sheet_row(
                    **{"Choice": 2, "Facility Use Status": "NOT_READY_FOR_LAYOUT"}
                ),
            ]
        )
        assert _only(found)[0] == "CONCEPTUAL_ONLY"

    def test_a_not_ready_leading_row_blocks(self) -> None:
        found = release_of(
            [
                _sheet_row(**{"Facility Use Status": "NOT_READY_FOR_LAYOUT"}),
                _sheet_row(
                    **{"Choice": 2, "Facility Use Status": "VERIFIED_FOR_LAYOUT"}
                ),
            ]
        )
        assert _only(found)[0] == "BLOCKED"


class TestTheThreeReleases:
    def test_they_are_section_fourteens_three_best_first(self) -> None:
        assert RELEASES == ("FACILITY_INPUT_READY", "CONCEPTUAL_ONLY", "BLOCKED")

    def test_a_verified_leading_row_is_ready(self) -> None:
        found = release_of([_sheet_row(**{"Facility Use Status": "VERIFIED_FOR_LAYOUT"})])
        assert _only(found)[0] == "FACILITY_INPUT_READY"

    def test_a_bounded_provisional_leading_row_is_conceptual_only(self) -> None:
        """Where the tracked cache lands: §14's CONCEPTUAL_ONLY covers "one or
        more selected rows remain PROVISIONAL_FOR_LAYOUT... requiring vendor
        confirmation before final room freeze"."""
        found = release_of([_sheet_row()])
        assert _only(found)[0] == "CONCEPTUAL_ONLY"

    def test_an_unresolved_hard_gate_blocks_even_when_provisional(self) -> None:
        """§14: CONCEPTUAL_ONLY requires "No selected row may have an unresolved
        hard GMP gate"."""
        found = release_of([_sheet_row(**{"Technical Fit Score": "HARD_GATE_UNRESOLVED"})])
        assert _only(found)[0] == "BLOCKED"

    def test_a_rejected_leading_row_blocks(self) -> None:
        found = release_of([_sheet_row(**{"Technical Fit Score": "REJECTED"})])
        assert _only(found)[0] == "BLOCKED"

    def test_no_rows_yield_no_configurations(self) -> None:
        assert release_of([]) == {}

    def test_a_configuration_with_only_an_alternate_yields_nothing(self) -> None:
        """No leading row means no selected equipment; A12 is what reports the
        absence, and inventing a status here would hide it."""
        assert release_of([_sheet_row(**{"Choice": 2})]) == {}


class TestTheReasonNamesTheBlocker:
    def test_it_says_which_condition_fired(self) -> None:
        found = release_of([_sheet_row(**{"Facility Use Status": "NOT_READY_FOR_LAYOUT"})])
        assert "NOT_READY" in _only(found)[1]

    def test_a_gate_block_names_the_gate_status(self) -> None:
        found = release_of([_sheet_row(**{"Technical Fit Score": "HARD_GATE_UNRESOLVED"})])
        assert "HARD_GATE_UNRESOLVED" in _only(found)[1]

    def test_it_is_keyed_by_section_eighteens_configuration(self) -> None:
        found = release_of([_sheet_row()])
        assert next(iter(found)) == ("ER-0001", "1 - Premium", "MAIN")
