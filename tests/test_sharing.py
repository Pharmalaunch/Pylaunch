"""The §12 shared-room engine.

The room count is the single most consequential number this generator produces,
and it is decided here. So these tests care less about arithmetic than about
disclosure: a criterion nobody could decide must not read as one that passed.
"""

from __future__ import annotations

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.derive.sharing import (
    SOURCE_INPUT,
    SOURCE_POLICY,
    SOURCE_PRESUMED,
    DrugFacts,
    SharingPolicy,
    presumption_notes,
)
from pharma_layout.errors import ConfigError, DeriveError
from pharma_layout.model.enums import Confidence, ZoneClass
from tests.helpers import record


def facts(drug: str, **over: object) -> DrugFacts:
    return DrugFacts.of(drug, [record(drug=drug, **over)])


@pytest.fixture(scope="module")
def policy() -> SharingPolicy:
    """The default: §12's five criteria and nothing else."""
    return SharingPolicy.from_config(load_config())


@pytest.fixture(scope="module")
def dedicated() -> SharingPolicy:
    """The opt-in posture that adds a sixth, non-spec criterion."""
    return SharingPolicy.from_config(load_config(sharing_policy="sterile-core-dedicated"))


PAIR = (
    facts("Artesunate Powder for Injection", ingredient="Artesunate"),
    facts("Pantoprazole Sodium for Injection", ingredient="Pantoprazole Sodium"),
)


class TestDefaultPolicy:
    """§12 states five criteria. The default applies those five and no more.

    Two compatible small-molecule injectables carrying no compatibility column
    and matching no §12c segregation stem share every room, at every grade.
    That is where §12a's fallback chain lands, and §25b requires the room count
    entering layout be the deduplicated one rather than D x rooms-per-drug.
    """

    def test_a_classified_room_is_shared(self, policy) -> None:
        decision = policy.decide(PAIR, ZoneClass.GRADE_B)
        assert decision.shared
        assert decision.deciding_criterion is None
        assert policy.policy_id == "permissive-shared"

    def test_an_unclassified_room_stays_shared(self, policy) -> None:
        assert policy.decide(PAIR, ZoneClass.UNCLASSIFIED_CNC).shared

    def test_no_grade_dedicates_on_its_own(self, policy) -> None:
        """Grade is not a sharing criterion under §12; only the five are."""
        for grade in ZoneClass:
            if grade is ZoneClass.UNRESOLVED:
                continue
            assert policy.decide(PAIR, grade).shared, grade


class TestDedicatedPosture:
    """The opt-in sixth criterion, for a facility running concurrent campaigns."""

    def test_a_classified_room_is_dedicated_per_product(self, dedicated) -> None:
        decision = dedicated.decide(PAIR, ZoneClass.GRADE_B)
        assert not decision.shared
        assert decision.deciding_criterion == "p1_classified_dedicated"

    def test_grade_d_is_already_above_the_threshold(self, dedicated) -> None:
        """`min_scale: 1` is Grade D, not Grade C -- an off-by-one here splits
        or merges every inspection room in the facility."""
        assert not dedicated.decide(PAIR, ZoneClass.GRADE_D).shared
        assert dedicated.decide(PAIR, ZoneClass.UNCLASSIFIED_CNC).shared

    def test_the_posture_is_additive_to_the_five(self, dedicated, policy) -> None:
        """It adds a criterion; it never removes or weakens one."""
        assert {c.id for c in policy.criteria} < {c.id for c in dedicated.criteria}
        assert dedicated.policy_id == "sterile-core-dedicated"


class TestDisclosure:
    def test_a_presumed_criterion_is_never_reported_as_decided(self, policy) -> None:
        """The failure this whole module is shaped around."""
        results = policy.decide(PAIR, ZoneClass.UNCLASSIFIED_CNC).results
        presumed = [r for r in results if r.source == SOURCE_PRESUMED]
        assert {r.criterion_id for r in presumed} == {
            "c1_cross_contamination",
            "c2_cleaning_validation",
            "c3_concurrent_production",
            "c4_process_technology",
        }

    def test_a_shared_room_resting_on_presumptions_is_assumed_not_confirmed(self, policy) -> None:
        decision = policy.decide(PAIR, ZoneClass.UNCLASSIFIED_CNC)
        assert decision.shared
        assert decision.confidence is Confidence.ASSUMED

    def test_the_rationale_counts_the_presumptions(self, policy) -> None:
        assert "presumed" in policy.decide(PAIR, ZoneClass.UNCLASSIFIED_CNC).rationale

    def test_every_criterion_is_evaluated_not_short_circuited(self, policy) -> None:
        """The register prints the whole row, not only the one that fired."""
        results = policy.decide(PAIR, ZoneClass.GRADE_A).results
        assert len(results) == len(policy.criteria)

    def test_presumptions_group_by_criterion_and_list_their_rooms(self, policy) -> None:
        decisions = [
            ("R-01", policy.decide(PAIR, ZoneClass.UNCLASSIFIED_CNC)),
            ("R-02", policy.decide(PAIR, ZoneClass.UNCLASSIFIED_CNC)),
        ]
        notes = dict(
            (criterion.id, rooms)
            for criterion, rooms in presumption_notes(decisions, policy.criteria)
        )
        assert notes["c2_cleaning_validation"] == ("R-01", "R-02")

    def test_a_criterion_marked_unreported_stays_out_of_the_appendix(self, policy) -> None:
        decisions = [("R-01", policy.decide(PAIR, ZoneClass.UNCLASSIFIED_CNC))]
        reported = {c.id for c, _ in presumption_notes(decisions, policy.criteria)}
        assert "c5_regulatory_segregation" not in reported


class TestSegregationStems:
    def test_a_stem_match_is_never_shared(self, policy) -> None:
        """Under the default policy nothing else would split this room."""
        pair = (facts("Cefazolin for Injection", ingredient="Cefazolin Sodium"), PAIR[1])
        decision = policy.decide(pair, ZoneClass.UNCLASSIFIED_CNC)
        assert not decision.shared
        assert decision.deciding_criterion == "c5_regulatory_segregation"

    @pytest.mark.parametrize(
        ("drug", "ingredient", "why"),
        [
            ("Amoxicillin for Injection", "Amoxicillin Sodium", "penicillin"),
            ("Ceftriaxone for Injection", "Ceftriaxone Sodium", "cephalosporin"),
            ("Meropenem for Injection", "Meropenem Trihydrate", "carbapenem"),
            ("Imipenem-Cilastatin", "Imipenem Monohydrate", "carbapenem"),
            ("Ertapenem for Injection", "Ertapenem Sodium", "carbapenem"),
            ("Aztreonam for Injection", "Aztreonam", "monobactam"),
            ("Piperacillin-Tazobactam", "Tazobactam Sodium", "beta-lactamase inhibitor"),
        ],
    )
    def test_every_beta_lactam_class_is_segregated(
        self, policy, drug: str, ingredient: str, why: str
    ) -> None:
        """All four classes, not just the two the first list named.

        Penicillins and cephalosporins were caught by stem; carbapenems and
        monobactams were not, so a meropenem line was reported as shareable --
        the one answer this criterion exists to prevent. Beta-lactam
        cross-contamination is an anaphylaxis risk, and segregation is a legal
        requirement rather than an engineering preference, so the cost of a
        false positive here is a wasted room and the cost of a false negative
        is a recall.
        """
        decision = policy.decide((facts(drug, ingredient=ingredient), PAIR[1]),
                                 ZoneClass.UNCLASSIFIED_CNC)
        assert not decision.shared, f"{why} not segregated"
        assert decision.deciding_criterion == "c5_regulatory_segregation"

    @pytest.mark.parametrize(
        ("drug", "ingredient"),
        [
            ("Pantoprazole Sodium for Injection", "Pantoprazole Sodium"),
            ("Metformin Hydrochloride Tablets", "Metformin Hydrochloride"),
            ("Sodium Chloride Injection", "Sodium Chloride"),
        ],
    )
    def test_an_ordinary_product_is_not_caught_by_a_widened_stem(
        self, policy, drug: str, ingredient: str
    ) -> None:
        """Widening the list must not start segregating everything. A stem that
        matched ordinary products would double the plant for no reason and
        teach whoever read it to ignore the register."""
        decision = policy.decide((facts(drug, ingredient=ingredient), PAIR[1]),
                                 ZoneClass.UNCLASSIFIED_CNC)
        assert decision.shared, f"{drug} should not need segregation"

    def test_the_matching_stem_is_named_in_the_rationale(self, policy) -> None:
        pair = (facts("Paclitaxel (cytotoxic)", ingredient="Paclitaxel"), PAIR[1])
        deciding = next(
            r for r in policy.decide(pair, ZoneClass.UNCLASSIFIED_CNC).results if not r.shared
        )
        assert "cytotox" in deciding.rationale

    def test_the_ingredient_is_checked_as_well_as_the_drug_name(self, policy) -> None:
        """A segregated API not named in the product string would go undetected."""
        pair = (facts("Product X 40 mg", ingredient="Amoxicillin Trihydrate"), PAIR[1])
        assert not policy.decide(pair, ZoneClass.UNCLASSIFIED_CNC).shared

    def test_a_clean_pair_passes_the_criterion_positively(self, policy) -> None:
        """No stem is a decided pass, not a presumption -- the spec supplies the rule."""
        result = next(
            r
            for r in policy.decide(PAIR, ZoneClass.UNCLASSIFIED_CNC).results
            if r.criterion_id == "c5_regulatory_segregation"
        )
        assert result.shared
        assert result.source != SOURCE_PRESUMED


class TestExplicitCompatibility:
    def test_a_declared_dedication_overrides_the_keyword_fallback(self, policy) -> None:
        pair = (facts(PAIR[0].drug, compatibility_raw="Dedicated line required"), PAIR[1])
        decision = policy.decide(pair, ZoneClass.UNCLASSIFIED_CNC)
        assert not decision.shared
        assert decision.confidence is Confidence.CONFIRMED

    def test_a_declared_sharing_is_decided_rather_than_presumed(self, policy) -> None:
        pair = tuple(facts(f.drug, compatibility_raw="Shared") for f in PAIR)
        result = next(
            r
            for r in policy.decide(pair, ZoneClass.UNCLASSIFIED_CNC).results
            if r.criterion_id == "c1_cross_contamination"
        )
        assert result.shared
        assert result.source == SOURCE_INPUT

    def test_dedicated_is_tested_before_shared(self, policy) -> None:
        """`not shared` must not be read as `shared` by a looser pattern."""
        pair = (facts(PAIR[0].drug, compatibility_raw="Not shared"), PAIR[1])
        assert not policy.decide(pair, ZoneClass.UNCLASSIFIED_CNC).shared

    def test_an_unreadable_statement_is_flagged_not_silently_ignored(self, policy) -> None:
        pair = (facts(PAIR[0].drug, compatibility_raw="see SOP-114 appendix 3"), PAIR[1])
        result = next(
            r
            for r in policy.decide(pair, ZoneClass.UNCLASSIFIED_CNC).results
            if r.criterion_id == "c1_cross_contamination"
        )
        assert result.source == SOURCE_PRESUMED
        assert "sharing.compatibility_vocab" in result.rationale


class TestGrouping:
    def test_a_shared_room_is_one_group(self, policy) -> None:
        assert policy.groups(PAIR, ZoneClass.UNCLASSIFIED_CNC) == ((PAIR[0].drug, PAIR[1].drug),)

    def test_a_dedicated_room_is_one_group_per_product(self, dedicated) -> None:
        """Grade alone no longer splits, so this needs the posture that does."""
        assert dedicated.groups(PAIR, ZoneClass.GRADE_B) == ((PAIR[0].drug,), (PAIR[1].drug,))

    def test_grade_alone_does_not_split_under_the_default(self, policy) -> None:
        assert policy.groups(PAIR, ZoneClass.GRADE_B) == ((PAIR[0].drug, PAIR[1].drug),)

    def test_only_the_non_shareable_product_splits_out(self, policy) -> None:
        """The spec splits per *non-shareable* product, not per product."""
        trio = (
            facts("Alpha 10 mg", ingredient="Alpha"),
            facts("Beta 20 mg", ingredient="Beta"),
            facts("Cefepime 1 g", ingredient="Cefepime"),
        )
        cover = policy.groups(trio, ZoneClass.UNCLASSIFIED_CNC)
        assert cover == (("Alpha 10 mg", "Beta 20 mg"), ("Cefepime 1 g",))

    def test_every_group_is_a_clique(self, policy) -> None:
        """A room shared by three products needs all three pairs compatible.

        Asserted as the invariant rather than as an expected cover, so it holds
        whatever predicates a project configures.
        """
        trio = (
            facts("Alpha 10 mg", ingredient="Alpha"),
            facts("Cefepime 1 g", ingredient="Cefepime"),
            facts("Beta 20 mg", ingredient="Beta"),
        )
        by_name = {f.drug: f for f in trio}
        for group in policy.groups(trio, ZoneClass.UNCLASSIFIED_CNC):
            members = [by_name[d] for d in group]
            assert policy.decide(members, ZoneClass.UNCLASSIFIED_CNC).shared

    def test_the_cover_partitions_every_product_exactly_once(self, policy) -> None:
        trio = (
            facts("Alpha 10 mg", ingredient="Alpha"),
            facts("Cefepime 1 g", ingredient="Cefepime"),
            facts("Beta 20 mg", ingredient="Beta"),
        )
        placed = [d for group in policy.groups(trio, ZoneClass.UNCLASSIFIED_CNC) for d in group]
        assert sorted(placed) == sorted(f.drug for f in trio)
        assert len(placed) == len(set(placed))

    def test_grouping_does_not_depend_on_input_order(self, policy) -> None:
        trio = (
            facts("Alpha 10 mg", ingredient="Alpha"),
            facts("Beta 20 mg", ingredient="Beta"),
            facts("Cefepime 1 g", ingredient="Cefepime"),
        )
        assert policy.groups(trio, ZoneClass.UNCLASSIFIED_CNC) == policy.groups(
            tuple(reversed(trio)), ZoneClass.UNCLASSIFIED_CNC
        )


class TestFieldAgreement:
    def test_products_declaring_the_same_value_may_share(self) -> None:
        cfg = load_config(
            set_overrides=[
                'sharing.criteria={"$replace":[{"id":"c4_process_technology",'
                '"test":"field_agreement","field":"equipment_category"}]}'
            ]
        )
        pol = SharingPolicy.from_config(cfg)
        pair = tuple(facts(f.drug, equipment_category="Liquid Filling Line") for f in PAIR)
        result = next(
            r
            for r in pol.decide(pair, ZoneClass.UNCLASSIFIED_CNC).results
            if r.criterion_id == "c4_process_technology"
        )
        assert result.shared
        assert result.source == SOURCE_INPUT

    def test_products_declaring_different_values_do_not(self) -> None:
        cfg = load_config(
            sharing_policy="permissive-shared",
            set_overrides=[
                'sharing.criteria={"$replace":[{"id":"c4_process_technology",'
                '"test":"field_agreement","field":"equipment_category"}]}'
            ],
        )
        pol = SharingPolicy.from_config(cfg)
        pair = (
            facts(PAIR[0].drug, equipment_category="Lyophilizer"),
            facts(PAIR[1].drug, equipment_category="Liquid Filling Line"),
        )
        decision = pol.decide(pair, ZoneClass.UNCLASSIFIED_CNC)
        assert not decision.shared
        assert decision.deciding_criterion == "c4_process_technology"


class TestConfigurationIsRefusedNotAbsorbed:
    def test_an_unimplemented_test_name_is_rejected_by_the_schema(self) -> None:
        """A mis-typed test must not fall through to a default verdict."""
        with pytest.raises(ConfigError) as exc:
            load_config(
                set_overrides=[
                    'sharing.criteria={"$replace":[{"id":"c3_concurrent_production",'
                    '"test":"vibes"}]}'
                ]
            )
        assert exc.value.code == "E-CFG-020"

    def test_an_unimplemented_test_name_is_also_refused_by_the_policy(self) -> None:
        """Second line of defence, for a config loaded with validation off."""
        cfg = load_config(
            validate=False,
            set_overrides=[
                'sharing.criteria={"$replace":[{"id":"c3_concurrent_production","test":"vibes"}]}'
            ],
        )
        with pytest.raises(DeriveError) as exc:
            SharingPolicy.from_config(cfg)
        assert exc.value.code == "E-DRV-005"

    def test_field_agreement_naming_a_nonexistent_field_is_refused(self) -> None:
        cfg = load_config(
            set_overrides=[
                'sharing.criteria={"$replace":[{"id":"c2_cleaning_validation",'
                '"test":"field_agreement","field":"vibes"}]}'
            ]
        )
        with pytest.raises(DeriveError) as exc:
            SharingPolicy.from_config(cfg)
        assert exc.value.code == "E-DRV-005"
        assert "equipment_category" in (exc.value.remediation or "")

    def test_an_unknown_grouping_strategy_is_refused(self) -> None:
        cfg = load_config(validate=False, set_overrides=["sharing.grouping=magic"])
        with pytest.raises(DeriveError) as exc:
            SharingPolicy.from_config(cfg)
        assert exc.value.code == "E-DRV-006"

    def test_requiring_positive_clearance_dedicates_everything(self) -> None:
        """`assume_not_satisfied` is the conservative posture, and it must bite."""
        cfg = load_config(
            sharing_policy="permissive-shared",
            set_overrides=[
                'sharing.criteria={"$replace":[{"id":"c2_cleaning_validation",'
                '"when_unstated":"assume_not_satisfied"}]}'
            ],
        )
        pol = SharingPolicy.from_config(cfg)
        assert not pol.decide(PAIR, ZoneClass.UNCLASSIFIED_CNC).shared


class TestPolicySourcesAreDistinguishable:
    def test_a_house_policy_split_is_labelled_as_one(self, dedicated) -> None:
        """A reader must be able to tell which splits the spec required.

        This is the label that made the old default auditable after the fact:
        every one of the twenty rooms it split on the calibration matrix came
        back tagged `policy`, and not one came back tagged `spec`.
        """
        results = dedicated.decide(PAIR, ZoneClass.GRADE_B).results
        deciding = next(r for r in results if not r.shared)
        assert deciding.source == SOURCE_POLICY
        criterion = next(c for c in dedicated.criteria if c.id == deciding.criterion_id)
        assert criterion.is_policy

    def test_the_five_spec_criteria_are_labelled_spec(self, policy) -> None:
        spec = [c.id for c in policy.criteria if not c.is_policy]
        assert len(spec) == 5
        assert all(c.startswith("c") for c in spec)

    def test_the_default_carries_no_policy_criterion_at_all(self, policy) -> None:
        """§12 states five criteria; the default must state exactly those five."""
        assert [c.id for c in policy.criteria if c.is_policy] == []
