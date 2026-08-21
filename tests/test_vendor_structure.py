"""Step 3 §4 -- requirement decomposition and composite-equipment logic.

§4 classifies each Equipment Requirement ID into one of five structures, and
the treatment each earns differs: a COMPOSITE_MANDATORY requirement may never
have its components split across competing Choices, and a
SITE_CONFIGURED_SYSTEM must not be given "a fictitious model footprint".

The failure this guards is a classifier that reads only the equipment name.
§4 forbids exactly that -- "not merely the equipment name" -- and the register
supplies the counter-example: `Material Receipt & Verification System` carries
a mandatory-sounding `&` and is a non-contact, unclassified goods-receipt
workflow, so a name-only rule calls it composite and splits a workflow that has
no components.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.structure import (
    STRUCTURES,
    components_of,
    structure_of,
    structures_in,
)

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}

#: A real Tab 1 cell. Step 1 always populates `Cleanroom Grade`, so a test
#: built on `grade=""` would pass on input no register produces.
_CNC_GRADE = "Unclassified / Controlled-Not-Classified (CNC)"


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


@pytest.fixture
def requirement(source):
    """One real requirement, varied per test with `replace`."""
    return source.requirements[0]


class TestTheFiveStructures:
    """§4's table, each row reached by the signal §4 names for it."""

    def test_they_are_section_fours_five(self) -> None:
        assert STRUCTURES == (
            "SINGLE",
            "INTEGRATED_ASSEMBLY",
            "COMPOSITE_MANDATORY",
            "ALTERNATIVE_ARCHITECTURE",
            "SITE_CONFIGURED_SYSTEM",
        )

    def test_a_line_is_an_integrated_assembly(self, requirement) -> None:
        found = replace(requirement, category="Liquid Filling Line")
        assert structure_of(found, variants=1) == "INTEGRATED_ASSEMBLY"

    def test_a_skid_is_an_integrated_assembly(self, requirement) -> None:
        found = replace(requirement, category="Sterilizing Filtration Skid")
        assert structure_of(found, variants=1) == "INTEGRATED_ASSEMBLY"

    def test_a_plain_machine_is_single(self, requirement) -> None:
        found = replace(requirement, category="Capping / Crimping Machine")
        assert structure_of(found, variants=1) == "SINGLE"

    def test_storage_with_no_contact_is_site_configured(self, requirement) -> None:
        found = replace(
            requirement,
            category="Controlled Storage (Cold Room / Warehouse)",
            contact_product="No",
            grade=_CNC_GRADE,
        )
        assert structure_of(found, variants=1) == "SITE_CONFIGURED_SYSTEM"

    def test_more_than_one_variant_is_alternative_architecture(self, requirement) -> None:
        """§4 represents each valid architecture as a distinct Variant."""
        assert structure_of(requirement, variants=2) == "ALTERNATIVE_ARCHITECTURE"

    def test_two_technologies_joined_by_and_are_composite(self, requirement) -> None:
        found = replace(requirement, category="Washing Machine and Depyrogenation Tunnel")
        assert structure_of(found, variants=1) == "COMPOSITE_MANDATORY"


class TestTheNameIsNotEnough:
    """§4: classify on "the full intended function and process/GMP
    architecture, not merely the equipment name"."""

    def test_a_contact_vessel_named_storage_is_not_site_configured(
        self, requirement
    ) -> None:
        """The architecture overrules the noun: a classified, product-contact
        vessel is a machine whatever it is called, and calling it site-
        configured would size a sterile vessel by floor area."""
        found = replace(
            requirement,
            category="Bulk Storage Vessel",
            contact_product="Yes",
            grade="Grade C",
        )
        assert structure_of(found, variants=1) == "SINGLE"

    def test_receipt_and_verification_is_site_configured_not_composite(
        self, requirement
    ) -> None:
        """A real category carrying '&'. It would be COMPOSITE_MANDATORY if the
        composite test ran before the site-configured one -- the order in
        `structure_of` is what keeps it a goods-receipt workflow."""
        found = replace(
            requirement,
            category="Material Receipt & Verification System",
            contact_product="No",
            grade=_CNC_GRADE,
        )
        assert structure_of(found, variants=1) == "SITE_CONFIGURED_SYSTEM"

    def test_a_slash_is_alternation_and_not_composite(self, requirement) -> None:
        """'Powder Blending / Sizing Unit' is one machine that does either.
        Reading '/' as a conjunction turns thirty requirements composite."""
        found = replace(requirement, category="Powder Blending / Sizing Unit")
        assert structure_of(found, variants=1) == "SINGLE"


class TestComponentIds:
    """§4: "add deterministic Component IDs such as C01, C02"."""

    def test_a_composite_names_each_component(self, requirement) -> None:
        found = replace(requirement, category="Washing Machine and Depyrogenation Tunnel")
        assert components_of(found) == ("C01: Washing Machine", "C02: Depyrogenation Tunnel")

    def test_a_single_has_no_components(self, requirement) -> None:
        assert components_of(replace(requirement, category="Capping / Crimping Machine")) == ()

    def test_the_ids_are_stable_across_calls(self, requirement) -> None:
        """Deterministic, in §4's word: the same category yields the same IDs."""
        found = replace(requirement, category="Washer and Tunnel")
        assert components_of(found) == components_of(found)


class TestOverTheTrackedRegister:
    def test_every_requirement_classifies(self, source) -> None:
        found = structures_in(source)
        assert len(found) == len(source.requirements)
        assert set(found.values()) <= set(STRUCTURES)

    def test_the_register_has_already_decomposed_its_composites(self, source) -> None:
        """Measured: Lyophilizer and Partial Stoppering Unit are separate
        Equipment Requirement IDs, not one requirement naming both. Zero is the
        right answer here, and a non-zero count means '/' has been read as a
        conjunction."""
        found = structures_in(source)
        assert "COMPOSITE_MANDATORY" not in found.values()

    def test_it_is_keyed_by_section_eighteens_join_key(self, source) -> None:
        found = structures_in(source)
        assert source.requirements[0].key in found


@pytest.mark.parametrize("variants", [0, -1])
def test_a_nonsensical_variant_count_is_refused(requirement, variants: int) -> None:
    with pytest.raises(ValueError, match="at least one"):
        structure_of(requirement, variants=variants)
