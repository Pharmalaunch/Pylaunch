"""Step 2 §6 -- plant-level GMP wording.

§6 changes what Tab 1 says about a requirement without touching the product-level
record in Tab 2, and §9 requires every such change to be reported. So each rule
returns its note as well as its value: a normalisation nobody can see is a
normalisation nobody can check.
"""

from __future__ import annotations

from pharma_layout.matrix.gmp_rules import (
    normalise_em,
    normalise_hvac,
    normalise_pressure,
    normalise_sip,
)

_RULES = {
    "sip": {"cycle_equipment": ["autoclave", "washer", "dry-heat", "depyrogenation tunnel"]},
    "em": {"grade_a_prefixes": ["grade a"],
           "grade_a_text": "Non-viable particle monitoring continuously throughout critical "
                           "processing; viable monitoring throughout critical aseptic operations "
                           "using a CCS/risk-based combination of suitable methods that does not "
                           "compromise Grade A conditions."},
    "hvac": {
        "label": "DESIGN BASIS - VERIFY BY CCS/HVAC DESIGN/RECOVERY STUDY",
        "numeric_markers": ["ach", "air change", "pa", "pascal", "m3/h", "cfm", "l/s"],
    },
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


class TestControllerRulingR10:
    """R10: a classification (Cleanroom Grade / HVAC Classification) is a
    regulatory requirement stated by the source, not an unverified planning
    assumption -- labelling it DESIGN BASIS misrepresents it. Only an actual
    numeric HVAC planning figure earns the label: the value must both name a
    config-pack ``numeric_markers`` word and carry a digit. Before this gate,
    every non-empty HVAC value was labelled regardless of content, which is
    what made the Summary Tab's normalisation count meaningless (every one of
    Tab 1's rows would carry a note).
    """

    def test_a_numeric_planning_figure_is_labelled(self) -> None:
        """A pressure reading, not a classification -- carries a digit and a
        config-pack marker ('pa'), so the gate opens."""
        value, note = normalise_hvac("12 Pa positive to corridor", _RULES)
        assert "DESIGN BASIS" in value
        assert note

    def test_an_iso_classification_is_left_unchanged(self) -> None:
        """A real portfolio value (§6.3's own worked example): a
        classification, not a planning figure. It must come back exactly as
        stated, with an empty note -- the gate must stay shut for it."""
        classification = "ISO 5 (Grade A) within ISO 7 (Grade B) background"
        value, note = normalise_hvac(classification, _RULES)
        assert value == classification
        assert note == ""


class TestControllerRulingR11:
    r"""R11: a marker must match a whole word, not any substring.

    Verified against the shipped R10 code: ``normalise_hvac("ISO 8 area, no
    particulate control", ...)`` came back labelled DESIGN BASIS, because the
    old check was plain containment (``marker in text``) and "particulate"
    contains "pa" -- the config pack's marker for Pascals. That is an ISO
    classification being marked a design basis, the precise mislabelling R10
    was written to prevent. It does not fire against the current 147-row
    portfolio, but it is one input away, and the same defect class --
    substring standing in for word match -- already bit ``equipment_base``
    earlier in this plan.

    R11's fix: match each marker with word-boundary lookarounds
    (``(?<!\w)marker(?!\w)``, case-insensitive) instead of ``in``, still
    requiring a digit somewhere in the value. ``(?<!\w)``/``(?!\w)`` rather
    than ``\b``, because two markers (``m3/h``, ``l/s``) end in a
    non-word character where ``\b`` behaves inconsistently.
    """

    def test_an_ach_reading_is_labelled(self) -> None:
        value, note = normalise_hvac("Grade D, 20 ACH", _RULES)
        assert "DESIGN BASIS" in value
        assert note

    def test_a_pressure_reading_in_pascals_is_labelled(self) -> None:
        value, note = normalise_hvac("15 Pa positive to corridor", _RULES)
        assert "DESIGN BASIS" in value
        assert note

    def test_an_air_change_rate_in_m3_per_hour_is_labelled(self) -> None:
        value, note = normalise_hvac("2400 m3/h supply", _RULES)
        assert "DESIGN BASIS" in value
        assert note

    def test_particulate_control_wording_is_not_mistaken_for_pascals(self) -> None:
        """The false positive this ruling exists to fix. "particulate"
        contains the letters "pa", so a plain containment test against the
        "pa" (Pascal) marker mislabelled this ISO classification -- which
        does carry a digit ("ISO 8") -- as a design basis. Only a whole-word
        marker match keeps the gate shut for it; the digit check alone could
        never have caught this one."""
        classification = "ISO 8 area, no particulate control"
        value, note = normalise_hvac(classification, _RULES)
        assert value == classification
        assert note == ""

    def test_an_iso_classification_with_no_marker_word_stays_unlabelled(self) -> None:
        classification = "ISO 5 (Grade A) within ISO 7 (Grade B) background"
        value, note = normalise_hvac(classification, _RULES)
        assert value == classification
        assert note == ""

    def test_marker_wording_with_no_digit_stays_unlabelled(self) -> None:
        """No digit anywhere in the value, so the digit check alone rules
        this out regardless of the marker match."""
        value, note = normalise_hvac("particulate free", _RULES)
        assert value == "particulate free"
        assert note == ""


class TestControllerRulingR12:
    r"""R12: the same whole-word fix from R11 (`normalise_hvac`'s marker
    match), applied to `normalise_sip`'s `cycle_equipment` check.

    Verified against the shipped code: ``normalise_sip("Dishwasher-adjacent
    Skid", "Dishwasher-adjacent Skid", "Yes", rules)`` returned "No", because
    the old check was plain containment (``word in haystack``) and "washer"
    is a substring of "Dishwasher". `normalise_sip` only ever turns Yes into
    No, so this direction of error clears a GMP sterilisation-in-place
    requirement the source actually stated -- a compliance downgrade the
    governing script forbids outright, regardless of how rarely the false
    positive fires against the tracked portfolio (0 of 147 rows).

    The fix is the same lookaround form used in `normalise_hvac`:
    ``(?<!\w)word(?!\w)``, case-insensitive, rather than ``\b`` -- two
    `cycle_equipment` entries ("dry-heat", "depyrogenation tunnel") are
    hyphenated or multi-word, where ``\b`` is not reliable.
    """

    def test_a_real_washer_is_still_recognised(self) -> None:
        """The word-boundary fix must not break the true positive it sits on
        top of: "washer" as its own word still matches."""
        value, note = normalise_sip("Vial Washer / Sterilizer", "Vial Washer", "Yes", _RULES)
        assert value == "No"
        assert note

    def test_a_hyphenated_marker_still_matches(self) -> None:
        """"dry-heat" begins and ends on a hyphen rather than a plain word
        character -- exactly where a naive boundary check is unreliable --
        so this confirms the lookaround form still matches it."""
        value, note = normalise_sip(
            "Dry-Heat Tunnel", "Depyrogenation Dry-Heat Tunnel", "Yes", _RULES
        )
        assert value == "No"
        assert note

    def test_a_multi_word_marker_still_matches(self) -> None:
        value, note = normalise_sip("Depyrogenation Tunnel", "Unit", "Yes", _RULES)
        assert value == "No"
        assert note

    def test_dishwasher_is_not_mistaken_for_a_washer(self) -> None:
        """The false positive this ruling exists to fix. "washer" is a
        substring of "Dishwasher", so a plain containment test cleared a
        real, source-stated SIP requirement on equipment that is not a
        sterilisation-cycle unit at all -- and because `normalise_sip` only
        ever turns Yes into No, that is a compliance downgrade the governing
        script forbids outright. Must come back "Yes", unchanged, with an
        empty note."""
        value, note = normalise_sip(
            "Dishwasher-adjacent Skid", "Dishwasher-adjacent Skid", "Yes", _RULES
        )
        assert value == "Yes"
        assert note == ""


class TestControllerRulingR13:
    r"""R13: a marker still matches when the cell writes it in the plural.

    R11 and R12 replaced containment with ``(?<!\w)marker(?!\w)``, which fixed
    the substring false positives but made a trailing "s" disqualifying. Five
    of the eleven configured markers pluralise naturally, and one of those
    plurals -- "air changes" -- is the ordinary English spelling of the very
    figure §6.3 exists to label: "20 air changes per hour" came back
    unlabelled, and "Vial Washers" kept a SIP "Yes" that "Vial Washer" loses.
    Nothing in §6.1 or §6.3 turns on grammatical number, so a plural cell must
    read the same as a singular one.

    The fix allows one optional plural suffix inside the same lookarounds --
    ``(?<!\w)marker(?:s)?(?!\w)`` -- at both call sites, uniformly across
    every marker rather than by listing plurals in the config pack, where the
    next marker added is one more chance to forget one. It cannot reopen R11
    or R12: the lookarounds still require the match to stand alone as a word,
    so "particulate" and "Dishwasher" stay unmatched. Of the eleven markers,
    only ``pa`` -> ``pas`` spells a distinct English word, and no HVAC cell
    writes it as a standalone word.

    Zero rows of the tracked 147-row portfolio are affected -- the upstream
    stage writes singular equipment names -- which is why three rounds of
    testing against real data did not surface it. It fires on a user-supplied
    matrix.
    """

    def test_an_air_change_rate_written_in_the_plural_is_labelled(self) -> None:
        """"air changes per hour" is how the figure is normally written out in
        full; the singular "air change" is the config-pack marker."""
        value, note = normalise_hvac("20 air changes per hour", _RULES)
        assert "DESIGN BASIS" in value
        assert note

    def test_a_pressure_reading_written_in_pascals_is_labelled(self) -> None:
        value, note = normalise_hvac("12 pascals differential", _RULES)
        assert "DESIGN BASIS" in value
        assert note

    def test_a_plural_washer_is_still_cycle_equipment(self) -> None:
        value, note = normalise_sip("Vial Washers", "Vial Washers", "Yes", _RULES)
        assert value == "No"
        assert note

    def test_a_plural_autoclave_is_still_cycle_equipment(self) -> None:
        value, note = normalise_sip("Double Autoclaves", "Double Autoclaves", "Yes", _RULES)
        assert value == "No"
        assert note

    def test_a_plural_multi_word_marker_still_matches(self) -> None:
        """The plural suffix attaches to the end of the whole marker, not to
        its first word: "depyrogenation tunnel" -> "depyrogenation tunnels"."""
        value, note = normalise_sip(
            "Depyrogenation Tunnels", "Depyrogenation Tunnels", "Yes", _RULES
        )
        assert value == "No"
        assert note


_PRESSURE_RULES = {"pressure": {"label": "DESIGN BASIS", "numeric_markers": ["Pa", "pascal"]}}


class TestPressureNormalisation:
    """§6.3 covers differential pressure the way it covers HVAC: a planning
    figure an engineer chose is a design basis, a requirement the source stated
    is not. `gmp_rules` had three normalisers and passed this column through
    raw, which is roughly half of §6's remaining work by volume -- the reference
    workbook applies 123 pressure labels against 141 HVAC ones.
    """


    def test_a_numeric_pressure_earns_the_label(self) -> None:
        value, note = normalise_pressure("10-15 Pa positive to corridor", _PRESSURE_RULES)
        assert value.endswith("DESIGN BASIS")
        assert note

    def test_a_cascade_direction_with_no_figure_is_left_alone(self) -> None:
        """"Grade C positive to adjacent Grade D" is a stated requirement.
        Labelling it tells a reader that something verified is an assumption."""
        value, note = normalise_pressure("Grade C positive to adjacent Grade D", _PRESSURE_RULES)
        assert value == "Grade C positive to adjacent Grade D"
        assert note == ""

    def test_a_marker_inside_a_longer_word_does_not_count(self) -> None:
        """The defect `normalise_hvac` already carries a fix for (R11):
        "particulate" contains "pa"."""
        value, note = normalise_pressure("ISO 8 area, no particulate control", _PRESSURE_RULES)
        assert value == "ISO 8 area, no particulate control"
        assert note == ""

    def test_a_plural_marker_reads_like_its_singular(self) -> None:
        """R13, which HVAC also carries: a design basis is not less of one for
        being written in the plural."""
        value, _ = normalise_pressure("12 pascals differential", _PRESSURE_RULES)
        assert value.endswith("DESIGN BASIS")

    def test_an_empty_value_is_returned_unchanged(self) -> None:
        assert normalise_pressure("", _PRESSURE_RULES) == ("", "")

    def test_no_label_configured_means_no_change(self) -> None:
        assert normalise_pressure("10 Pa", {"pressure": {}}) == ("10 Pa", "")

    def test_hvac_still_behaves_exactly_as_it_did(self) -> None:
        """The two rules share a body now. This is the guard that sharing it did
        not quietly change the one that already worked."""
        rules = {"hvac": {"label": "DESIGN BASIS", "numeric_markers": ["ACH", "Pa"]}}
        assert normalise_hvac("20 ACH", rules)[0].endswith("DESIGN BASIS")
        assert normalise_hvac("ISO 5 (Grade A)", rules) == ("ISO 5 (Grade A)", "")
        assert normalise_hvac("ISO 8 area, no particulate control", rules)[1] == ""
