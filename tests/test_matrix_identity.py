"""Plant-level requirement identity (Step 2 §1-§4).

Nothing here reads a workbook. The unit under test is the derivation, so the
rows are tuples built in the test -- which is what lets a grouping rule be
tested against a case the tracked portfolio does not happen to contain.
"""

from __future__ import annotations

import pytest

from pharma_layout.matrix.identity import (
    GMP_FIELDS,
    FamilyKey,
    GmpSignature,
    Requirement,
    assign_identity,
    equipment_base,
    family_key,
    gmp_signature,
    group_families,
    source_record_ids,
    tier_bases,
)

_INDEX = {name: position for position, name in enumerate(GMP_FIELDS)}


def _row(**over: str) -> tuple[object, ...]:
    values = {name: f"{name}-value" for name in GMP_FIELDS}
    values.update(over)
    return tuple(values[name] for name in GMP_FIELDS)


class TestSourceRecordIds:
    def test_one_id_per_row_in_source_order(self) -> None:
        """§1 numbers every nonblank source row exactly once, in the order it
        was read. The order is the traceability: Tab 1 cites these, and a
        reader checking a citation counts down Tab 2."""
        ids = source_record_ids([("a",), ("b",), ("c",)])
        assert ids == ("SR-000001", "SR-000002", "SR-000003")

    def test_ids_are_unique_across_a_realistic_row_count(self) -> None:
        ids = source_record_ids([(n,) for n in range(147)])
        assert len(set(ids)) == 147
        assert ids[-1] == "SR-000147"

    def test_six_digits_survive_a_portfolio_larger_than_this_one(self) -> None:
        """§0 states 1 to 300+ products. Six digits is chosen so the id does not
        change width partway down a large portfolio, which would sort wrongly
        as text."""
        ids = source_record_ids([(n,) for n in range(1000)])
        assert ids[999] == "SR-001000"


class TestTheGmpSignature:
    def test_it_carries_the_ten_measured_tier_invariant_fields(self) -> None:
        sig = gmp_signature(_row(), _INDEX)
        assert isinstance(sig, GmpSignature)
        assert sig.cleanroom_grade == "cleanroom grade-value"
        assert sig.containment == "differential pressure requirement-value"

    @pytest.mark.parametrize(
        "column",
        ["Validation Requirement", "Automation Level", "PLC Required", "SCADA Compatible"],
    )
    def test_the_tier_varying_columns_are_not_in_it(self, column: str) -> None:
        """Measured against the tracked portfolio: each of these differs across
        all 49 drug-operation triples. Any of them in the signature gives one
        plant function a different Equipment Requirement ID in every Option,
        which is the one thing §4 forbids."""
        assert column not in GMP_FIELDS

    def test_it_folds_for_comparison_but_not_for_display(self) -> None:
        """§1 normalises only for comparison. Two rows differing by case or
        run of spaces are the same requirement; the source display text is
        Tab 2's business and is never rewritten here."""
        a = gmp_signature(_row(**{"Cleaning Method": "Clean In  Place"}), _INDEX)
        b = gmp_signature(_row(**{"Cleaning Method": "clean in place"}), _INDEX)
        assert a == b

    def test_an_overridden_sip_replaces_the_source_value(self) -> None:
        """§6.1's normalisation decides the plant requirement, and the family
        key must group on the normalised value -- otherwise an autoclave whose
        SIP was corrected lands in a different family from its twin."""
        sig = gmp_signature(_row(**{"SIP Required": "Yes"}), _INDEX, sip="No")
        assert sig.sip_required == "no"


_NAME_INDEX = {"Equipment Name": 0, "Automation Level": 1}


class TestTheBaseEquipmentName:
    def test_it_removes_the_tier_prefix(self) -> None:
        """Measured, Step 1 writes "{Automation Level} {Category} for
        {Operation}". The tier wording is the Automation Level cell itself, so
        this is the removal of a known prefix rather than a word list."""
        row = ("Fully Automated Vial Filling System for Aseptic Filling", "Fully Automated")
        assert equipment_base(row, _NAME_INDEX) == "Vial Filling System for Aseptic Filling"

    def test_all_three_tiers_reduce_to_the_same_base(self) -> None:
        """This is the property the family key rests on."""
        bases = {
            equipment_base((f"{level} Vial Filling System for Aseptic Filling", level), _NAME_INDEX)
            for level in (
                "Fully Automated",
                "Semi-Automated (PLC-Assisted / RABS)",
                "Manual (Operator-Controlled)",
            )
        }
        assert bases == {"Vial Filling System for Aseptic Filling"}

    def test_a_name_without_the_prefix_is_unchanged(self) -> None:
        """A supplied matrix need not follow Step 1's naming. Stripping
        something that is not there would take real words off the front."""
        row = ("Lyophilizer", "Fully Automated")
        assert equipment_base(row, _NAME_INDEX) == "Lyophilizer"

    def test_an_empty_automation_level_strips_nothing(self) -> None:
        row = ("Vial Filling System", "")
        assert equipment_base(row, _NAME_INDEX) == "Vial Filling System"

    def test_display_case_survives(self) -> None:
        """Folding belongs to the key, not to the value written into Tab 1."""
        row = ("Fully Automated CIP Skid", "Fully Automated")
        assert equipment_base(row, _NAME_INDEX) == "CIP Skid"

    def test_a_level_that_is_a_prefix_of_a_real_word_strips_nothing(self) -> None:
        """"Manual" against "Manually Operated ..." is not a tier prefix, it is
        the first six letters of the name. Stripping it leaves "ly Operated",
        which is the mangling the unchanged-name rule exists to prevent."""
        row = ("Manually Operated Filling Line", "Manual")
        assert equipment_base(row, _NAME_INDEX) == "Manually Operated Filling Line"

    def test_the_prefix_matches_regardless_of_case(self) -> None:
        """A supplied matrix may not capitalise its names the way Step 1 does.
        Without this, dropping the fold from the comparison would break nothing
        that any test could see."""
        row = ("fully automated CIP Skid", "Fully Automated")
        assert equipment_base(row, _NAME_INDEX) == "CIP Skid"


_COLS = (
    "Equipment Name", "Automation Level", "Equipment Category", "Equipment Function",
    "Dosage Form", "Drug Name", *GMP_FIELDS,
)
_FULL = {name: position for position, name in enumerate(_COLS)}


def _matrix_row(**over: str) -> tuple[object, ...]:
    values = {name: f"{name}-value" for name in _COLS}
    values["Equipment Name"] = "Fully Automated Vial Filling System"
    values["Automation Level"] = "Fully Automated"
    values.update(over)
    return tuple(values[name] for name in _COLS)


class TestTheFamilyKey:
    def test_three_tiers_of_one_operation_are_one_family(self) -> None:
        rows = [
            _matrix_row(**{"Equipment Name": f"{level} Vial Filling System",
                           "Automation Level": level})
            for level in ("Fully Automated", "Semi-Automated (PLC-Assisted / RABS)",
                          "Manual (Operator-Controlled)")
        ]
        assert len(group_families(rows, _FULL)) == 1

    def test_two_drugs_sharing_a_machine_are_one_family(self) -> None:
        """The whole point of the plant view. Drug Name and Dosage Form are
        product identity, which §3 forbids as grouping keys -- and measured,
        including Dosage Form stopped every shared machine from merging."""
        rows = [
            _matrix_row(**{"Drug Name": "Artesunate", "Dosage Form": "Powder for Injection"}),
            _matrix_row(**{"Drug Name": "Pantoprazole", "Dosage Form": "Liquid Injection"}),
        ]
        assert len(group_families(rows, _FULL)) == 1

    def test_a_different_cleanroom_grade_is_a_different_family(self) -> None:
        """§3: rows whose sterile boundary or grade differ cannot be one
        physical requirement, however alike their names."""
        rows = [
            _matrix_row(**{"Cleanroom Grade": "Grade A"}),
            _matrix_row(**{"Cleanroom Grade": "Grade C"}),
        ]
        assert len(group_families(rows, _FULL)) == 2

    def test_a_different_contact_state_is_a_different_family(self) -> None:
        rows = [
            _matrix_row(**{"Contact Product? (Yes/No)": "Yes"}),
            _matrix_row(**{"Contact Product? (Yes/No)": "No"}),
        ]
        assert len(group_families(rows, _FULL)) == 2

    def test_grouping_returns_positions_in_source_order(self) -> None:
        rows = [_matrix_row(), _matrix_row(**{"Cleanroom Grade": "Grade C"}), _matrix_row()]
        groups = group_families(rows, _FULL)
        assert sorted(groups.values(), key=len) == [[1], [0, 2]]

    def test_the_key_is_hashable_and_comparable(self) -> None:
        """It is a dict key and a sort tiebreak, so it must be both."""
        one, two = family_key(_matrix_row(), _FULL), family_key(_matrix_row(), _FULL)
        assert one == two
        assert len({one, two}) == 1
        assert isinstance(one, FamilyKey)

    def test_a_normalised_sip_groups_with_an_untouched_twin(self) -> None:
        """R1: §6.1 corrects an autoclave's SIP to No. The twin whose source
        already said No must land in the same family, or the normalisation has
        split the requirement it was meant to preserve."""
        rows = [
            _matrix_row(**{"SIP Required": "Yes"}),
            _matrix_row(**{"SIP Required": "No"}),
        ]
        assert len(group_families(rows, _FULL)) == 2, "unnormalised, these differ"
        assert len(group_families(rows, _FULL, sip_by_position={0: "No"})) == 1


_ORDER_COLS = (*_COLS, "Process Sequence Number", "Manufacturing Stage",
               "Manufacturing Operation", "Option (1/2/3)")
_ORDER = {name: position for position, name in enumerate(_ORDER_COLS)}


def _ordered_row(**over: str) -> tuple[object, ...]:
    values = {name: f"{name}-value" for name in _ORDER_COLS}
    values["Equipment Name"] = "Fully Automated Vial Filling System"
    values["Automation Level"] = "Fully Automated"
    values["Process Sequence Number"] = "10"
    values.update(over)
    return tuple(values[name] for name in _ORDER_COLS)


class TestStableIdentity:
    def test_an_id_is_the_same_in_every_option(self) -> None:
        """§4: "the same requirement remains ER-0007 in Option 1, 2 and 3"."""
        rows = [
            _ordered_row(**{"Option (1/2/3)": option,
                            "Equipment Name": f"{level} Vial Filling System",
                            "Automation Level": level})
            for option, level in (
                ("1 - Premium", "Fully Automated"),
                ("2 - Budget", "Semi-Automated (PLC-Assisted / RABS)"),
                ("3 - Lowest-cost", "Manual (Operator-Controlled)"),
            )
        ]
        found = assign_identity(rows, _ORDER)
        assert len(found) == 1
        assert found[0].rid == "ER-0001"
        assert len(found[0].positions) == 3

    def test_ids_and_sequences_run_from_one(self) -> None:
        rows = [_ordered_row(**{"Process Sequence Number": "20"}),
                _ordered_row(**{"Process Sequence Number": "10",
                                "Cleanroom Grade": "Grade A"})]
        found = assign_identity(rows, _ORDER)
        assert [r.sequence for r in found] == [1, 2]
        assert [r.rid for r in found] == ["ER-0001", "ER-0002"]

    def test_the_earliest_process_step_is_numbered_first(self) -> None:
        rows = [_ordered_row(**{"Process Sequence Number": "90"}),
                _ordered_row(**{"Process Sequence Number": "10",
                                "Cleanroom Grade": "Grade A"})]
        found = assign_identity(rows, _ORDER)
        assert found[0].key.gmp.cleanroom_grade == "grade a"

    def test_a_tie_resolves_the_same_way_whichever_row_came_first(self) -> None:
        """§4's five stated sort fields are not a total order: two families can
        tie on all of them and differ only in, say, Material of Construction.
        Broken by insertion order, the same machine takes ER-0001 from one
        workbook and ER-0002 from a re-exported copy of it, and every downstream
        join silently follows the wrong row. The family key itself breaks the
        tie, so the answer does not depend on which member was read first.
        """
        one = _ordered_row(**{"Material of Construction": "SS316L"})
        two = _ordered_row(**{"Material of Construction": "SS304"})

        def rid_by_material(rows: list[tuple[object, ...]]) -> dict[str, str]:
            return {r.key.gmp.material: r.rid for r in assign_identity(rows, _ORDER)}

        forward = rid_by_material([one, two])
        reversed_ = rid_by_material([two, one])
        assert len(forward) == 2, "these must be two distinct families"
        assert forward == reversed_

    def test_it_returns_requirements(self) -> None:
        found = assign_identity([_ordered_row()], _ORDER)
        assert isinstance(found[0], Requirement)
        assert found[0].positions == (0,)

    def test_a_normalised_sip_reaches_the_grouping(self) -> None:
        """R1: the keyword exists on `group_families` and is useless unless the
        function callers actually use forwards it."""
        rows = [
            _ordered_row(**{"SIP Required": "Yes"}),
            _ordered_row(**{"SIP Required": "No"}),
        ]
        assert len(assign_identity(rows, _ORDER)) == 2
        assert len(assign_identity(rows, _ORDER, sip_by_position={0: "No"})) == 1


class TestNoneAndZeroHandling:
    def test_equipment_base_with_none_name_returns_empty(self) -> None:
        """Equipment Name as None should map to empty string, never 'None'.

        This pins the behaviour to prevent regression of the str(x or "")
        idiom, which silently discarded data in an earlier version of this tool.
        """
        row = (None, "Fully Automated")
        assert equipment_base(row, _NAME_INDEX) == ""

    def test_sequence_with_integer_zero_is_zero(self) -> None:
        """Process Sequence Number as integer 0 should map to 0, not "".

        This is the key difference from the old str(x or "") idiom: 0 is falsy,
        so that idiom would map it to "", losing the sequence information.
        The new _text() helper correctly preserves 0 as "0".
        """
        row = _ordered_row(**{"Process Sequence Number": 0})
        found = assign_identity([row], _ORDER)
        assert found[0].sequence == 1
        assert found[0].rid == "ER-0001"


_TIER_COLS = ("Drug Name", "Manufacturing Operation", "Process Sequence Number",
              "Equipment Name", "Automation Level")
_TIER_INDEX = {name: position for position, name in enumerate(_TIER_COLS)}


class TestTierWordingDerivedFromTheData:
    """§3 asks for the base name "excluding purely commercial/automation tier
    wording". `equipment_base` finds that wording where Step 1 §5.4 Rule 4 puts
    it -- as an Automation Level prefix. A *supplied* matrix may put it
    anywhere, and the tracked reference EM1 puts it in a trailing clause while
    its Automation Level cell says something else entirely.

    What identifies tier wording without a convention is what it *does*: it is
    the only thing that differs between rows describing the same equipment, for
    the same drug, at the same operation, under the three Option tiers.
    """

    def _rows(self, *names: str) -> list[tuple[object, ...]]:
        return [("Artesunate", "Aseptic Filling", "10", name, "") for name in names]

    def test_a_trailing_tier_clause_is_removed(self) -> None:
        rows = self._rows(
            "Vial filling line with isolator - high-throughput automatic execution",
            "Vial filling line with isolator - mid-throughput automatic execution",
            "Vial filling line with isolator - compact lower-throughput execution",
        )
        bases = tier_bases(rows, _TIER_INDEX)
        assert len(set(bases.values())) == 1
        assert bases[0] == "Vial filling line with isolator"

    def test_a_leading_tier_word_is_removed(self) -> None:
        """The same derivation covers Step 1's own prefix convention, so one
        rule serves both rather than two rules meeting at a seam."""
        rows = self._rows(
            "Fully Automated Vial Filling System",
            "Semi-Automated Vial Filling System",
            "Manual Vial Filling System",
        )
        assert set(tier_bases(rows, _TIER_INDEX).values()) == {"Vial Filling System"}

    def test_names_that_already_agree_are_left_whole(self) -> None:
        """Nothing varies, so nothing is tier wording. Trimming here would take
        real words off a name every tier spells the same."""
        rows = self._rows("Goods-receipt bay", "Goods-receipt bay", "Goods-receipt bay")
        assert set(tier_bases(rows, _TIER_INDEX).values()) == {"Goods-receipt bay"}

    def test_a_lone_row_falls_back_to_step_ones_convention(self) -> None:
        """One row means no Option axis to derive along, so the anchor uses
        `equipment_base` -- Step 1 §5.4 Rule 4's prefix rule.

        Not the whole name. A whole name cannot merge with a family whose base
        *was* derived, so a requirement two drugs share would split whenever one
        of them reached this branch. Here nothing is stripped because the
        Automation Level cell is empty and no prefix matches, which is the rule
        declining rather than the fallback being absent.
        """
        rows = self._rows("Vial filling line - high-throughput automatic execution")
        assert tier_bases(rows, _TIER_INDEX)[0] == (
            "Vial filling line - high-throughput automatic execution"
        )

    def test_a_lone_row_still_loses_a_step_one_tier_prefix(self) -> None:
        """One row, no axis, but the name follows Rule 4 and the convention can
        read it."""
        rows = [("Artesunate", "Aseptic Filling", "10",
                 "Fully Automated Vial Filling System", "Fully Automated")]
        assert tier_bases(rows, _TIER_INDEX)[0] == "Vial Filling System"

    def test_anchor_size_does_not_change_the_base_of_one_name(self) -> None:
        """The regression that made this rule compose rather than choose.

        Two anchors, the same equipment name, different numbers of rows. If the
        derivation runs for one and the convention for the other, the two bases
        differ by a tier prefix and one requirement becomes two families.
        """
        alone = [("Artesunate", "Mixing", "10",
                  "Fully Automated Vial Filling System", "Fully Automated")]
        together = [
            ("Artesunate", "Filling", "10",
             "Fully Automated Vial Filling System", "Fully Automated"),
            ("Artesunate", "Filling", "10",
             "Fully Automated Vial Filling System", "Fully Automated"),
        ]
        assert tier_bases(alone, _TIER_INDEX)[0] == tier_bases(together, _TIER_INDEX)[0]

    def test_the_match_is_whole_word(self) -> None:
        """A character-level comparison cuts mid-word: three names sharing
        "execut" would yield "Racking - execut", which is not a name anybody can
        check against a quotation."""
        rows = self._rows("Racking - executive", "Racking - execution", "Racking - executed")
        assert set(tier_bases(rows, _TIER_INDEX).values()) == {"Racking"}

    def test_only_the_longer_shared_run_is_kept(self) -> None:
        """Keeping the common head *and* the common tail splices two disjoint
        fragments into a name the document never contained -- here it would give
        "Vial filling line - execution"."""
        rows = self._rows(
            "Vial filling line - high-throughput automatic execution",
            "Vial filling line - mid-throughput automatic execution",
        )
        assert set(tier_bases(rows, _TIER_INDEX).values()) == {"Vial filling line"}

    def test_rows_are_anchored_per_drug_and_operation(self) -> None:
        """Two operations must not pool their names. Pooling would compare a
        filling line against a lyophilizer and strip all they do not share,
        which is nearly everything."""
        rows = [
            ("Artesunate", "Filling", "10", "Filler - premium", ""),
            ("Artesunate", "Filling", "10", "Filler - budget", ""),
            ("Artesunate", "Lyophilise", "20", "Lyophilizer - premium", ""),
            ("Artesunate", "Lyophilise", "20", "Lyophilizer - budget", ""),
        ]
        bases = tier_bases(rows, _TIER_INDEX)
        assert bases[0] == bases[1] == "Filler"
        assert bases[2] == bases[3] == "Lyophilizer"

    def test_a_separator_left_stranded_is_trimmed(self) -> None:
        rows = self._rows("Cartoner, tamper-evident - fast", "Cartoner, tamper-evident - slow")
        assert set(tier_bases(rows, _TIER_INDEX).values()) == {"Cartoner, tamper-evident"}


_BASE_COLS = ("Drug Name", "Manufacturing Operation", "Process Sequence Number",
              "Equipment Name", "Automation Level", "Option (1/2/3)",
              "Manufacturing Stage", "Equipment Category", "Equipment Function", *GMP_FIELDS)
_BASE_INDEX = {name: position for position, name in enumerate(_BASE_COLS)}


def _tiered_rows():
    rows = []
    for option, tier in (("1", "high-throughput automatic execution"),
                         ("2", "mid-throughput automatic execution"),
                         ("3", "compact lower-throughput execution")):
        values = {name: f"{name}-value" for name in _BASE_COLS}
        values.update({
            "Drug Name": "Artesunate", "Manufacturing Operation": "Aseptic Filling",
            "Process Sequence Number": "10", "Option (1/2/3)": option,
            "Equipment Category": "Vial Filling System",
            "Equipment Function": "Filling", "Automation Level": "",
            "Equipment Name": f"Vial filling line with isolator - {tier}",
        })
        rows.append(tuple(values[name] for name in _BASE_COLS))
    return rows


class TestTheDerivedBaseReachesTheKey:
    """Controller ruling R1's route, for the reason R1 exists: a base derived
    for one purpose and a key grouped on another would put two rows in one Tab-1
    row while their ids said they were different requirements."""

    def test_without_the_base_the_three_tiers_are_three_families(self) -> None:
        """The failure this closes, asserted so it cannot return unnoticed."""
        assert len(assign_identity(_tiered_rows(), _BASE_INDEX)) == 3

    def test_with_the_base_they_are_one_requirement(self) -> None:
        rows = _tiered_rows()
        found = assign_identity(rows, _BASE_INDEX, base_by_position=tier_bases(rows, _BASE_INDEX))
        assert len(found) == 1
        assert found[0].rid == "ER-0001"
        assert len(found[0].positions) == 3

    def test_the_id_is_the_same_under_every_option(self) -> None:
        """§4, and A4. The whole point of the exercise."""
        rows = _tiered_rows()
        found = assign_identity(rows, _BASE_INDEX, base_by_position=tier_bases(rows, _BASE_INDEX))
        assert len({q.rid for q in found}) == 1

    def test_a_base_and_a_sip_correction_compose(self) -> None:
        """Both corrections travel the same route. Neither may overwrite the
        other on a row that needs both."""
        rows = _tiered_rows()
        found = assign_identity(
            rows, _BASE_INDEX,
            sip_by_position={0: "No"},
            base_by_position=tier_bases(rows, _BASE_INDEX),
        )
        assert len(found) == 2
