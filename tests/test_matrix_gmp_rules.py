"""Step 2 §6 -- plant-level GMP wording.

§6 changes what Tab 1 says about a requirement without touching the product-level
record in Tab 2, and §9 requires every such change to be reported. So each rule
returns its note as well as its value: a normalisation nobody can see is a
normalisation nobody can check.
"""

from __future__ import annotations

from pharma_layout.matrix.gmp_rules import normalise_em, normalise_hvac, normalise_sip

_RULES = {
    "sip": {"cycle_equipment": ["autoclave", "washer", "dry-heat", "depyrogenation tunnel"]},
    "em": {"grade_a_prefixes": ["grade a"],
           "grade_a_text": "Non-viable particle monitoring continuously throughout critical "
                           "processing; viable monitoring throughout critical aseptic operations "
                           "using a CCS/risk-based combination of suitable methods that does not "
                           "compromise Grade A conditions."},
    "hvac": {"label": "DESIGN BASIS - VERIFY BY CCS/HVAC DESIGN/RECOVERY STUDY"},
}


class TestSipTerminology:
    def test_a_sterilising_unit_is_not_sip_equipment(self) -> None:
        """§6.1 -- an autoclave runs a sterilisation cycle; that is not the same
        as an installed process circuit being sterilised in place."""
        value, note = normalise_sip("Autoclave", "Double-Door Autoclave", "Yes", _RULES)
        assert value == "No"
        assert "sterilised in place" in note

    def test_a_real_sip_circuit_keeps_its_yes(self) -> None:
        value, note = normalise_sip("Bulk Hold Vessel", "Jacketed Vessel", "Yes", _RULES)
        assert value == "Yes"
        assert note == ""

    def test_a_no_is_never_promoted(self) -> None:
        """The rule only ever removes a claim. Turning a No into a Yes would be
        inventing a requirement the source did not state."""
        value, note = normalise_sip("Autoclave", "Double-Door Autoclave", "No", _RULES)
        assert value == "No"
        assert note == ""


class TestEnvironmentalMonitoring:
    def test_grade_a_gets_operation_based_wording(self) -> None:
        """§6.2 forbids reducing Grade A viable monitoring to a per-shift line."""
        value, note = normalise_em("Grade A", "Once per shift", _RULES)
        assert "CCS/risk-based" in value
        assert note

    def test_other_grades_keep_their_source_wording(self) -> None:
        """§6.2 -- do not invent a universal sampling frequency for B/C/D."""
        value, note = normalise_em("Grade C", "Risk-based per CCS", _RULES)
        assert value == "Risk-based per CCS"
        assert note == ""


class TestHvacLanguage:
    def test_a_numeric_value_is_labelled_a_design_basis(self) -> None:
        """§6.3 -- ACH and pressure numbers are planning bases, not regulatory
        constants."""
        value, note = normalise_hvac("Grade D, 20 ACH", _RULES)
        assert "DESIGN BASIS" in value
        assert note

    def test_an_empty_value_is_left_alone(self) -> None:
        value, note = normalise_hvac("", _RULES)
        assert value == ""
        assert note == ""
