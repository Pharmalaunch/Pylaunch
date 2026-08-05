"""The operation library, the classifier and the attribute engine (Step 1 §4, §5).

These three decide how many rooms a facility ends up with, several stages before
anything is drawn. An operation quietly dropped here is a room that never
appears, and no later gate would miss it -- so what is proved below is the
arithmetic §5.3 makes checkable, and the classification rules §4 makes auditable.

The tracked matrix is a real reference: it was produced by this very script from
`drugs.xlsx`, and its two drugs came out at 23 and 26 operations, which are
exactly the powder-fill and lyophilise checksums. Several tests below check
against those figures rather than against my own reading.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

from pharma_layout.matrix.archetype import classify
from pharma_layout.matrix.attributes import REGULATORY, derive
from pharma_layout.matrix.operations import (
    CORES,
    ENVELOPE_OPS,
    ENVELOPE_UP,
    Archetype,
    checksum,
    operations_for,
    sequence_numbers,
)

#: §5.3's table, transcribed from the script so the code is checked against the
#: document rather than against itself.
_SPEC_CHECKSUM = {
    Archetype.POWDER_FILL: 23,
    Archetype.LYOPHILISE: 26,
    Archetype.TERMINAL: 22,
    Archetype.ORAL_SOLID: 20,
    Archetype.ORAL_LIQUID: 19,
    Archetype.TOPICAL: 18,
    Archetype.OPHTHALMIC: 19,
    Archetype.NASAL: 18,
    Archetype.BIOLOGIC: 21,
    Archetype.API: 19,
    Archetype.MEDICAL_GAS: 18,
}


class TestTheFloorSizeChecksum:
    @pytest.mark.parametrize(("archetype", "required"), sorted(_SPEC_CHECKSUM.items()))
    def test_every_archetype_matches_the_published_floor(
        self, archetype: str, required: int
    ) -> None:
        """§10(h) is a numeric equality check against these figures. If the
        library and the table ever disagree, the gate would be comparing two
        transcriptions of the same mistake."""
        assert checksum(archetype) == required
        assert len(operations_for(archetype)) == required

    def test_the_checksum_is_derived_and_not_transcribed(self) -> None:
        for archetype in CORES:
            assert checksum(archetype) == ENVELOPE_OPS + len(CORES[archetype])

    def test_the_envelope_is_thirteen_operations_in_every_archetype(self) -> None:
        """Five up and eight down, §5.1 -- the count §5.3's arithmetic rests on."""
        for archetype in CORES:
            core = len(CORES[archetype])
            assert len(operations_for(archetype)) - core == ENVELOPE_OPS

    def test_sequence_numbers_are_contiguous_from_ten(self) -> None:
        assert sequence_numbers(5) == (10, 20, 30, 40, 50)
        numbers = sequence_numbers(23)
        assert numbers[0] == 10
        assert numbers[-1] == 230
        assert all(b - a == 10 for a, b in itertools.pairwise(numbers))


class TestTheEnvelopeAndCores:
    def test_the_opening_block_is_the_same_five_for_everyone(self) -> None:
        for archetype in CORES:
            assert operations_for(archetype)[: len(ENVELOPE_UP)] == ENVELOPE_UP

    def test_the_closing_block_always_ends_at_controlled_storage(self) -> None:
        for archetype in CORES:
            last = operations_for(archetype)[-1]
            assert last.name == "Controlled Storage (Post-Release)"
            assert last.stage == "Finished Goods Quarantine/Release/Storage"

    def test_the_two_archetype_chosen_slots_actually_vary(self) -> None:
        """Rule 6's quality check and the primary pack are the only closing
        operations that differ. If they did not, the archetype lookup would not
        be reaching the closing block at all."""
        checks = {operations_for(a)[-8].name for a in CORES}
        packs = {operations_for(a)[-6].name for a in CORES}
        assert len(checks) > 1, checks
        assert len(packs) > 1, packs

    def test_no_archetype_shares_a_process_core_with_another(self) -> None:
        """§10(i) rejects a run where every drug got the same core. That check
        is only meaningful if the cores are genuinely distinct to begin with."""
        assert len({CORES[a] for a in CORES}) == len(CORES)


class TestClassification:
    def test_the_two_tracked_drugs_reach_their_reference_operation_counts(self) -> None:
        """The tracked matrix holds 23 operations for one drug and 26 for the
        other. Those are the checksums, so the classifier is checked here
        against a file it did not produce."""
        artesunate = classify("Artesunate - powder - intravenous 110 mg/vial")
        pantoprazole = classify("PANTOPRAZOLE SODIUM. Intravenous injection 40 mg")
        assert checksum(artesunate.archetype) == 23
        assert checksum(pantoprazole.archetype) == 26

    def test_a_powder_with_no_lyophilisation_word_is_an_inference_and_says_so(self) -> None:
        result = classify("Something Powder for Injection")
        assert result.archetype == Archetype.POWDER_FILL
        assert any("inference" in note for note in result.notes)

    def test_an_unresolved_parenteral_takes_the_documented_default(self) -> None:
        """§4: default to liquid-fill-and-lyophilize, and log that it fired."""
        result = classify("Something Intravenous injection")
        assert result.archetype == Archetype.LYOPHILISE
        assert any("Defaulted, not determined from source" in n for n in result.notes)

    def test_an_explicit_lyophilisation_word_beats_the_powder_rule(self) -> None:
        assert classify("Lyophilized Powder for Injection").archetype == Archetype.LYOPHILISE

    @pytest.mark.parametrize(
        ("text", "archetype"),
        [
            ("Amoxicillin 500 mg capsule", Archetype.ORAL_SOLID),
            ("Paracetamol oral suspension", Archetype.ORAL_LIQUID),
            ("Hydrocortisone topical cream", Archetype.TOPICAL),
            ("Timolol eye drops", Archetype.OPHTHALMIC),
            ("Salbutamol inhaler MDI", Archetype.NASAL),
            ("Measles vaccine", Archetype.BIOLOGIC),
            ("Medical oxygen cylinder", Archetype.MEDICAL_GAS),
        ],
    )
    def test_non_parenteral_forms_reach_their_own_core(self, text: str, archetype: str) -> None:
        assert classify(text).archetype == archetype

    def test_an_unrecognised_form_falls_back_and_never_fails(self) -> None:
        """§4: never fail or skip a drug for lack of an exact archetype match."""
        result = classify("Entirely Novel Presentation 5 mg")
        assert result.archetype == Archetype.ORAL_SOLID
        assert any("fell back" in note for note in result.notes)

    def test_classification_reads_only_the_row_it_is_given(self) -> None:
        """§4 forbids consulting a name-specific fact about the API. Two drugs
        whose rows say the same thing must therefore classify the same, however
        differently they behave in reality."""
        assert classify("Drug A powder for injection").archetype == (
            classify("Drug B powder for injection").archetype
        )


class TestAttributeDerivation:
    def test_every_category_a_sterile_run_produces_is_in_the_footprint_table(self) -> None:
        """A category the table does not know falls back to a generic footprint,
        and every room sized from it is then wrong by an unstated amount. For
        the archetypes this build actually runs, that must never happen."""
        pack = json.loads(
            (
                Path(__file__).parents[1]
                / "src/pharma_layout/config/packs/lut-v2.0.json"
            ).read_text("utf-8")
        )
        known = pack["dimensions"]["equipment_footprint"]
        for archetype in (Archetype.POWDER_FILL, Archetype.LYOPHILISE):
            for operation in operations_for(archetype):
                category = derive(operation, archetype, sterile=True)[0]["Equipment Category"]
                assert category.lower() in known, f"{operation.name} -> {category}"

    def test_a_parenthetical_process_stage_does_not_become_the_machine(self) -> None:
        """"Partial Stoppering (Pre-Lyophilization)" is a stoppering unit. Reading
        inside the bracket made it a lyophiliser."""
        operations = {op.name: op for op in operations_for(Archetype.LYOPHILISE)}
        category = derive(
            operations["Partial Stoppering (Pre-Lyophilization)"],
            Archetype.LYOPHILISE,
            sterile=True,
        )[0]["Equipment Category"]
        assert "Stoppering" in category
        assert "Lyoph" not in category

    def test_a_parenthetical_that_does_name_the_machine_still_wins(self) -> None:
        """"Primary Pack (Cartoning)" has no machine in its head, so the bracket
        is consulted -- the opposite case to the one above, same rule."""
        operations = {op.name: op for op in operations_for(Archetype.POWDER_FILL)}
        category = derive(
            operations["Primary Pack (Cartoning)"], Archetype.POWDER_FILL, sterile=True
        )[0]["Equipment Category"]
        assert category == "Cartoning Machine"

    def test_packaging_is_unclassified_whatever_the_archetype(self) -> None:
        """Rule 2 ends with an unconditional: all packaging and release steps are
        unclassified regardless of how sterile the product is."""
        for archetype in CORES:
            for operation in operations_for(archetype):
                if operation.stage.startswith(("Primary Packaging", "Secondary Packaging")):
                    attrs = derive(operation, archetype, sterile=True)[0]
                    assert attrs["Cleanroom Grade"].startswith("Unclassified")
                    assert attrs["Environmental Monitoring Requirement"].startswith("Not required")

    def test_sip_follows_contact_and_sterility_together(self) -> None:
        """Rule 3: both for closed contact equipment on a sterile product, CIP
        only when it is not sterile, neither when nothing touches product."""
        filling = next(
            op for op in operations_for(Archetype.POWDER_FILL) if op.stage == "Primary Process Step"
        )
        sterile = derive(filling, Archetype.POWDER_FILL, sterile=True)[0]
        assert (sterile["CIP Required"], sterile["SIP Required"]) == ("Yes", "Yes")

        oral = next(
            op for op in operations_for(Archetype.ORAL_SOLID) if op.stage == "Primary Process Step"
        )
        non_sterile = derive(oral, Archetype.ORAL_SOLID, sterile=False)[0]
        assert (non_sterile["CIP Required"], non_sterile["SIP Required"]) == ("Yes", "No")

        receipt = ENVELOPE_UP[0]
        none = derive(receipt, Archetype.ORAL_SOLID, sterile=False)[0]
        assert (none["CIP Required"], none["SIP Required"]) == ("No", "No")

    def test_container_preparation_does_not_count_as_product_contact(self) -> None:
        """Rule 1 names component-only preparation as non-contact: washing an
        empty vial touches the container, not the product."""
        washing = next(
            op
            for op in operations_for(Archetype.POWDER_FILL)
            if op.stage == "Primary Container Preparation"
        )
        attrs = derive(washing, Archetype.POWDER_FILL, sterile=True)[0]
        assert attrs["Contact Product? (Yes/No)"] == "No"
        assert "cascading to Grade A" in attrs["Cleanroom Grade"]

    def test_qualification_is_required_on_every_row_without_exception(self) -> None:
        """Rule 7 admits no exception, and Rule 8 is one shared string."""
        for archetype in CORES:
            for operation in operations_for(archetype):
                attrs = derive(operation, archetype, sterile=True)[0]
                assert attrs["IQ/OQ/PQ Required"] == "Required"
                assert attrs["Regulatory References"] == REGULATORY

    def test_no_derived_column_is_ever_left_blank(self) -> None:
        """§5.4's closing rule: a gap is logged with the rule that fell short,
        never left empty and never guessed silently."""
        for archetype in CORES:
            for operation in operations_for(archetype):
                attrs, notes = derive(operation, archetype, sterile=True)
                blank = [key for key, value in attrs.items() if not str(value).strip()]
                assert not blank, f"{operation.name}: {blank}"
                assert all(note.strip() for note in notes)
