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
    equipment_base,
    family_key,
    gmp_signature,
    group_families,
    source_record_ids,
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
