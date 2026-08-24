"""Step 3 §2A, §7B and §9's visibility exception -- Option 3 as a tier.

The 24 Aug revision redefines what Option 3 *means* for vendor selection.
Tab 1 labels it "3 - Lowest-cost"; §2A says it "is not a cheapest-equipment
tier and must not be populated merely by the lowest visible price", and gives it
a job instead: keep strong, established manufacturers visible to the customer
when their exact model data are not publicly retrievable.

The tests here are about the boundary that makes that safe. §2A permits a
reputable OEM to be *shown* on incomplete evidence and forbids the same
evidence being read as a GMP pass, and those two rules pull in opposite
directions -- so most of what follows checks that the second one wins.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.model import VendorCache, VendorModel
from pharma_layout.vendor.option3 import (
    CONDITIONAL_CANDIDATE,
    DEPTH,
    FAMILY_LEVEL,
    FAMILY_SUFFIX,
    LIMITED_PUBLIC_DATA,
    REPUTABLE_OEM_TIER,
    VENDOR_CONFIRMATION_REQUIRED,
    is_family_level,
    is_option3,
    ordinal,
    slots_for,
)
from pharma_layout.vendor.options import OPTION_COLUMNS, cluster_for, option_rows
from pharma_layout.vendor.ranking import OPTION3_WEIGHTS, WEIGHTS, weights_for
from pharma_layout.vendor.readiness import release_of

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

#: One cached candidate that passes every gate, in the shape a reply arrives in.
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


class TestReadingTheOptionOrdinal:
    def test_it_reads_the_number_off_tab_ones_label(self) -> None:
        """Tab 1 writes the Option as prose -- "3 - Lowest-cost" -- because
        that is the register's own wording. §2A addresses "Option 3", so the
        ordinal has to be recovered rather than matched as a string."""
        assert ordinal("1 - Premium") == 1
        assert ordinal("2 - Budget") == 2
        assert ordinal("3 - Lowest-cost") == 3

    def test_a_bare_number_reads_the_same(self) -> None:
        assert ordinal("3") == 3
        assert ordinal(" 3 ") == 3

    def test_a_label_with_no_number_claims_no_ordinal(self) -> None:
        """`None`, not a default. §2A's rules apply to Option 3 and to nothing
        else, so guessing here would apply them to a tier that never asked."""
        assert ordinal("Premium") is None
        assert ordinal("") is None

    def test_only_the_third_option_is_section_two_as(self) -> None:
        assert is_option3("3 - Lowest-cost")
        assert not is_option3("1 - Premium")
        assert not is_option3("2 - Budget")
        assert not is_option3("Lowest-cost")


class TestTheModelIdentityRule:
    def test_the_family_suffix_is_section_two_as_own_words(self) -> None:
        """§2A: Option 3 "may use the verified family name followed by ' -
        exact model/configuration TBC' in Equipment Model Name"."""
        assert FAMILY_SUFFIX == " - exact model/configuration TBC"

    def test_a_family_level_identity_is_recognised(self) -> None:
        assert is_family_level(f"ASDT series{FAMILY_SUFFIX}")

    def test_an_exact_model_is_not(self) -> None:
        assert not is_family_level("ASDT-950")


class TestTheFlagVocabulary:
    def test_the_flags_are_the_scripts_own_tokens(self) -> None:
        """Each is matched literally by a reader filtering the sheet, so a
        paraphrase is a flag nobody finds."""
        assert LIMITED_PUBLIC_DATA == "OPTION3_LIMITED_PUBLIC_DATA"
        assert VENDOR_CONFIRMATION_REQUIRED == "VENDOR_CONFIRMATION_REQUIRED"
        assert CONDITIONAL_CANDIDATE == "CONDITIONAL_CANDIDATE"
        assert FAMILY_LEVEL == "OPTION3_FAMILY_LEVEL"
        assert REPUTABLE_OEM_TIER == "OPTION3_REPUTABLE_OEM_TIER"

    def test_the_candidate_depth_is_three(self) -> None:
        """§2A: "retain up to three distinct reputable-OEM candidates per
        Equipment Requirement ID + Option 3 + Configuration Variant"."""
        assert DEPTH == 3


class TestTheDepthOnTheSheet:
    """§2A's ceiling of three, and the reason a third empty row is not one."""

    def test_options_one_and_two_keep_two_slots(self) -> None:

        assert slots_for("1 - Premium", held=3) == (1, 2)
        assert slots_for("2 - Budget", held=3) == (1, 2)

    def test_option_three_takes_a_third_when_one_was_researched(self) -> None:

        assert slots_for("3 - Lowest-cost", held=3) == (1, 2, 3)

    def test_it_does_not_take_a_third_that_does_not_exist(self) -> None:
        """§2A: "Stop at fewer candidates when evidence is insufficient or the
        additional candidate adds no material value." A third slot the cache
        cannot fill is a row that states UNRESOLVED forty-four times, which is
        not decision value."""

        assert slots_for("3 - Lowest-cost", held=2) == (1, 2)
        assert slots_for("3 - Lowest-cost", held=0) == (1, 2)


class TestTheFlagsOnARealRow:
    """§2A's and §9's flags, over rows the pipeline actually built."""

    def _rows(self, source, **overrides: object):

        raw: dict[str, object] = {**_RAW, **overrides}
        first = VendorModel.from_json(raw)
        second = VendorModel.from_json({**raw, "rank": 2})
        keys = {cluster_for(source, r) for r in source.requirements}
        cache = VendorCache(entries={k: [first, second] for k in keys})
        return option_rows(source, cache, config=load_config())

    def _by_option(self, rows) -> dict[int, list[str]]:
        """Every row's Status / Flags, grouped by Option ordinal.

        A list per Option rather than one string: §2A's flags are conditional on
        a candidate's gates, so a requirement whose gates all passed carries
        none of them, and a check that collapsed the tier to one cell would be
        reading whichever row happened to come last.
        """

        at = OPTION_COLUMNS.index("Option")
        flags = OPTION_COLUMNS.index("Status / Flags")
        found: dict[int, list[str]] = {}
        for row in rows:
            number = ordinal(str(row[at]))
            if number is not None:
                found.setdefault(number, []).append(str(row[flags]))
        return found

    def test_every_option_three_row_carries_the_tier_flag(self, source) -> None:
        """§2A's contract governs that tier and no other. A
        `VENDOR_CONFIRMATION_REQUIRED` on an Option 1 row would state something
        §2A never claimed."""
        stated = self._by_option(self._rows(source))
        assert all(REPUTABLE_OEM_TIER in cell for cell in stated[3])
        assert not any(REPUTABLE_OEM_TIER in cell for cell in stated[1] + stated[2])

    def test_a_family_level_identity_declares_itself(self, source) -> None:
        """§2A: the family-level exception "never implies an exact manufacturer
        specification", so the row must say which it is."""
        rows = self._rows(source, equipment_model_name=f"ASDT series{FAMILY_SUFFIX}")
        stated = self._by_option(rows)
        assert all(FAMILY_LEVEL in cell for cell in stated[3])
        assert all(VENDOR_CONFIRMATION_REQUIRED in cell for cell in stated[3])
        assert not any(FAMILY_LEVEL in cell for cell in stated[1])

    def test_an_unresolved_gate_makes_an_option_three_row_conditional(
        self, source
    ) -> None:
        """§9's visibility exception. The candidate keeps its identity and
        stops being an offer."""

        rows = self._rows(source, supports_qualification="unknown")
        stated = self._by_option(rows)
        conditional_threes = [c for c in stated[3] if CONDITIONAL_CANDIDATE in c]
        assert conditional_threes, "an unresolved gate must reach §9's exception"
        assert all(LIMITED_PUBLIC_DATA in cell for cell in conditional_threes)
        assert all(VENDOR_CONFIRMATION_REQUIRED in cell for cell in conditional_threes)
        assert not any(
            CONDITIONAL_CANDIDATE in cell for cell in stated[1] + stated[2]
        ), "§9 grants the exception to Option 3 alone"

        named = OPTION_COLUMNS.index("Equipment Manufacturer")
        option_at = OPTION_COLUMNS.index("Option")
        threes = [r for r in rows if ordinal(str(r[option_at])) == 3]
        assert all(str(r[named]) == "Maker" for r in threes), "identity is kept"

    def test_a_rejected_candidate_is_not_made_conditional(self, source) -> None:
        """The distinction §9's exception turns on. A rejected candidate was
        researched and found incompatible; calling it "vendor confirmation
        required" would say a datasheet could fix it."""
        rows = self._rows(source, supports_qualification="not_supported")
        stated = self._by_option(rows)
        assert not any(CONDITIONAL_CANDIDATE in cell for cell in stated[3])
        assert all(REPUTABLE_OEM_TIER in cell for cell in stated[3])

    def test_a_conditional_option_three_row_cannot_release_a_configuration(
        self, source
    ) -> None:
        """§2A: such a candidate "may not be released as an ordinary compliant
        Choice or drive FACILITY_INPUT_READY"."""

        rows = self._rows(source, supports_qualification="unknown")
        released = release_of(rows)
        assert released, "the fixture must produce configurations to judge"
        for (_, option, _), (status, _) in released.items():
            if ordinal(option) == 3:
                assert status != "FACILITY_INPUT_READY", option


class TestSectionThirteensTwoWeightings:
    """§13 gained a second table on 24 Aug: Option 3 is prioritised on six
    different axes, and one of them is a fact about the manufacturer rather than
    about any gate."""

    def test_each_table_sums_to_one_hundred(self) -> None:
        assert sum(WEIGHTS.values()) == 100
        assert sum(OPTION3_WEIGHTS.values()) == 100

    def test_option_threes_weights_are_the_scripts_six(self) -> None:
        assert OPTION3_WEIGHTS == {
            "gmp": 30,
            "capacity": 20,
            "oem": 15,
            "service": 15,
            "evidence": 15,
            "commercial": 5,
        }

    def test_the_tables_weigh_different_axes(self) -> None:
        """Options 1 and 2 weigh utility/environment fit; Option 3 weighs
        established OEM capability and does not mention utilities."""
        assert "utility" in WEIGHTS and "utility" not in OPTION3_WEIGHTS
        assert "oem" in OPTION3_WEIGHTS and "oem" not in WEIGHTS

    def test_the_option_selects_the_table(self) -> None:
        assert weights_for("3 - Lowest-cost") is OPTION3_WEIGHTS
        assert weights_for("1 - Premium") is WEIGHTS
        assert weights_for("") is WEIGHTS

    def test_an_unverified_oem_indicator_scores_nothing(self) -> None:
        """§2A: "Brand familiarity, price, country of origin or marketing
        language alone is insufficient." A default of anything above zero would
        award the axis to every manufacturer nobody checked."""
        assert VendorModel.from_json(_RAW).supports_oem_capability == "unknown"
