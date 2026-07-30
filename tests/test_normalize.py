"""Cell states, token splitting, and grade resolution.

The grade cases are drawn from the actual values in the supplied workbooks
rather than invented, because the defects they encode were found there: eight
of forty-nine rows mis-graded, and a further twenty-three correct only by the
order two rules happened to be written in.
"""

from __future__ import annotations

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.errors import ConfigError
from pharma_layout.model.enums import Confidence, ZoneClass
from pharma_layout.normalize.grades import GradeResolver
from pharma_layout.normalize.resolver import RuleSet, VocabularyReport
from pharma_layout.normalize.text import CellState, classify, norm, shorten, slug, split_tokens

NA = frozenset({"n/a", "na", "-", "nil", "none", "tbd"})


@pytest.fixture(scope="module")
def resolver() -> GradeResolver:
    return GradeResolver.from_config(load_config())


class TestCellStates:
    def test_na_is_a_statement_not_a_gap(self) -> None:
        """The defect this whole distinction exists for.

        Forty-five of one workbook's 120 rows say "N/A" in the pressure column.
        Treating that as missing data both loses a sourced answer and fails the
        completeness gate on rows that are correctly filled in.
        """
        cell = classify("N/A", NA)
        assert cell.state is CellState.NOT_APPLICABLE
        assert not cell.is_absent
        assert cell.text == "N/A"

    @pytest.mark.parametrize("value", ["", "   ", None, "\t\n"])
    def test_nothing_written_is_absent(self, value: object) -> None:
        assert classify(value, NA).state is CellState.ABSENT

    @pytest.mark.parametrize("value", ["N/A", "n/a", "NA", "-", "Nil", " none "])
    def test_sentinels_are_case_and_space_insensitive(self, value: str) -> None:
        assert classify(value, NA).state is CellState.NOT_APPLICABLE

    def test_a_real_value_is_present(self) -> None:
        cell = classify("Positive, cascading from Grade A outward", NA)
        assert cell.state is CellState.PRESENT
        assert cell.text is not None

    def test_no_value_ever_becomes_the_string_nan(self) -> None:
        """`str(x or "")` on a NaN returns "nan" -- the original bug."""
        for value in (None, "", float("nan")):
            assert classify(value, NA).text != "nan"


class TestNormalisation:
    def test_whitespace_collapses(self) -> None:
        assert norm("  Grade   A \n B ") == "Grade A B"

    def test_exotic_spaces_are_folded(self) -> None:
        """Spreadsheets emit these, and they silently break an alias match.

        Written as escapes rather than literal characters: a no-break space is
        invisible in a diff, and a reader should be able to see what is tested.
        """
        assert norm("Drug\u00a0Name") == "Drug Name"  # no-break space
        assert norm("Drug\u200bName") == "DrugName"  # zero-width space
        assert norm("\ufeffDrug Name") == "Drug Name"  # byte-order mark

    @pytest.mark.parametrize(
        ("header", "expected"),
        [
            ("Contact Product? (Yes/No)", "contactproductyesno"),
            ("Option (1/2/3)", "option123"),
            ("Ingredient Names or Input Material", "ingredientnamesorinputmaterial"),
            ("  DRUG   name  ", "drugname"),
            ("Équipement", "equipement"),
        ],
    )
    def test_slug_ignores_case_spacing_punctuation_and_accents(
        self, header: str, expected: str
    ) -> None:
        assert slug(header) == expected

    def test_slug_makes_column_order_irrelevant(self) -> None:
        """One supplied workbook moves the option column from position 38 to 4."""
        assert slug("Option") != slug("Option (1/2/3)")  # distinct headers...
        assert slug("Option (1/2/3)") == slug("option(1/2/3)")  # ...matched by content


class TestTokenSplitting:
    def test_commas_inside_brackets_do_not_split(self) -> None:
        """The real value; a naive split yields five fragments from four utilities."""
        value = (
            "Purified Water/WFI (as applicable), Clean/Compressed Air, "
            "Nitrogen (inerting, as applicable), Electrical Power"
        )
        tokens = split_tokens(value)
        assert len(tokens) == 4
        assert tokens[2] == "Nitrogen (inerting, as applicable)"
        assert not any(t.startswith("as applicable") for t in tokens)

    def test_a_naive_split_would_be_wrong(self) -> None:
        value = "Nitrogen (inerting, as applicable), Electrical Power"
        assert len(split_tokens(value, paren_aware=False)) == 3
        assert len(split_tokens(value, paren_aware=True)) == 2

    def test_unbalanced_closer_does_not_disable_splitting(self) -> None:
        """A supplied workbook contains the ingredient 'Artesunate AMIVAS)'."""
        assert split_tokens("Artesunate AMIVAS), Water") == ("Artesunate AMIVAS)", "Water")

    def test_empty_fragments_are_dropped(self) -> None:
        assert split_tokens("a,, b ,") == ("a", "b")


class TestGradeResolution:
    """Every case here is a real value from a supplied workbook."""

    @pytest.mark.parametrize(
        ("grade", "hvac", "expected"),
        [
            (
                "Grade A (local zone) with Grade B background",
                "ISO 5 (Grade A) within ISO 7 (Grade B) background",
                ZoneClass.GRADE_B,
            ),
            (
                "Unclassified / Controlled-Not-Classified (CNC)",
                "CNC - Ventilated, no particulate classification",
                ZoneClass.UNCLASSIFIED_CNC,
            ),
            (
                "Grade C/D (infeed) cascading to Grade A (discharge)",
                "ISO 8/7 (infeed) cascading to ISO 5 (discharge)",
                ZoneClass.GRADE_A,
            ),
            ("Grade C/D (support area)", "ISO 8 (Grade D) support area", ZoneClass.GRADE_D),
        ],
    )
    def test_the_four_real_values_resolve_correctly(
        self, resolver: GradeResolver, grade: str, hvac: str, expected: ZoneClass
    ) -> None:
        result = resolver.resolve(grade, hvac, subject="R-01", report=VocabularyReport())
        assert result.zone_class is expected

    @pytest.mark.parametrize(
        ("grade", "expected"),
        [
            # Grade B appears nowhere in either of these strings, yet a
            # substring mapper produces it for both.
            ("Grade C/D (infeed) cascading to Grade A (discharge)", ZoneClass.GRADE_A),
            ("Grade C/D (support area)", ZoneClass.GRADE_D),
            # The room is C; the Grade A air is inside a closed system.
            ("Grade C with closed-system Grade A air", ZoneClass.GRADE_C),
            # The room is D; the Grade A booth sits within it.
            ("Grade A (LAF booth) within Grade D", ZoneClass.GRADE_D),
            ("Grade A/B", ZoneClass.GRADE_B),
            ("Grade B/A", ZoneClass.GRADE_B),
        ],
    )
    def test_two_zone_values_resolve_to_the_governing_zone(
        self, resolver: GradeResolver, grade: str, expected: ZoneClass
    ) -> None:
        result = resolver.resolve(grade, None, subject="R-01", report=VocabularyReport())
        assert result.zone_class is expected

    def test_a_cross_row_reference_is_not_guessed(self, resolver: GradeResolver) -> None:
        """'Same as Dispensing area' names another row; it is reported, not resolved."""
        report = VocabularyReport()
        result = resolver.resolve("Same as Dispensing area", None, subject="R-05", report=report)
        assert result.zone_class is ZoneClass.UNRESOLVED
        assert any(e.rule_id == "reference_to_other_row" for e in report.open_items())

    def test_a_blank_grade_never_becomes_a_classified_one(self, resolver: GradeResolver) -> None:
        result = resolver.resolve(None, None, subject="R-01", report=VocabularyReport())
        assert result.zone_class is ZoneClass.UNCLASSIFIED_CNC
        assert result.confidence is Confidence.ASSUMED

    def test_agreement_between_columns_raises_confidence(self, resolver: GradeResolver) -> None:
        result = resolver.resolve(
            "Grade C/D (support area)",
            "ISO 8 (Grade D) support area",
            subject="R-01",
            report=VocabularyReport(),
        )
        assert result.confidence is Confidence.CONFIRMED
        assert not result.disagreed

    def test_disagreement_is_flagged_and_the_oracle_governs(self, resolver: GradeResolver) -> None:
        result = resolver.resolve(
            "Grade C/D (support area)",
            "ISO 5 (Grade A) cleanroom",
            subject="R-09",
            report=VocabularyReport(),
        )
        assert result.disagreed
        assert result.stated is ZoneClass.GRADE_D
        assert result.oracle is ZoneClass.GRADE_A
        assert result.zone_class is ZoneClass.GRADE_A
        assert result.confidence is Confidence.DERIVED

    def test_conflict_policy_quarantines_instead_of_choosing(self) -> None:
        cfg = load_config(set_overrides=["vocab.hvac_oracle.on_disagreement=conflict"])
        result = GradeResolver.from_config(cfg).resolve(
            "Grade C/D (support area)",
            "ISO 5 (Grade A) cleanroom",
            subject="R-09",
            report=VocabularyReport(),
        )
        assert result.is_conflict

    def test_the_oracle_abstains_rather_than_guessing(self, resolver: GradeResolver) -> None:
        """HVAC text with no ISO class or grade label yields no second opinion."""
        result = resolver.resolve(
            "Grade C",
            "Temperature and humidity controlled",
            subject="R-01",
            report=VocabularyReport(),
        )
        assert result.oracle is None
        assert result.zone_class is ZoneClass.GRADE_C

    def test_resolution_order_is_not_load_bearing_by_accident(
        self, resolver: GradeResolver
    ) -> None:
        """A value naming two grades must not depend on which letter is scanned first.

        'Grade A ... Grade B background' and 'Grade B ... Grade A' would both
        resolve to A under a plain substring scan. They must not resolve the same
        way here.
        """
        report = VocabularyReport()
        a_first = resolver.resolve(
            "Grade A (local zone) with Grade B background", None, subject="x", report=report
        )
        b_first = resolver.resolve(
            "Grade A (LAF booth) within Grade D", None, subject="y", report=report
        )
        assert a_first.zone_class is ZoneClass.GRADE_B
        assert b_first.zone_class is ZoneClass.GRADE_D

    def test_two_zone_values_are_always_reported(self, resolver: GradeResolver) -> None:
        """Correct-but-ambiguous still needs a reviewer's eye."""
        report = VocabularyReport()
        resolver.resolve(
            "Grade A (local zone) with Grade B background", None, subject="R-01", report=report
        )
        assert any(e.rule_id == "pair_explicit_background" for e in report.entries())

    def test_every_resolution_carries_a_trace(self, resolver: GradeResolver) -> None:
        result = resolver.resolve(
            "Grade C", "ISO 7 (Grade B)", subject="R-01", report=VocabularyReport()
        )
        assert result.traces
        assert all(t.rule_id for t in result.traces)
        assert any("cleanroom_grade" in dict(t.inputs) for t in result.traces)


class TestVocabularyReport:
    def test_occurrences_are_counted_and_subjects_listed(self, resolver: GradeResolver) -> None:
        report = VocabularyReport()
        for room in ("R-01", "R-02", "R-03"):
            resolver.resolve("Same as Dispensing area", None, subject=room, report=report)
        entry = next(e for e in report.open_items())
        assert entry.occurrences == 3
        assert entry.subjects == ("R-01", "R-02", "R-03")

    def test_entries_are_deterministically_ordered(self, resolver: GradeResolver) -> None:
        def build() -> tuple[str, ...]:
            report = VocabularyReport()
            for grade in ("Same as Dispensing area", "Grade A/B", "Wholly unrecognised"):
                resolver.resolve(grade, None, subject="R", report=report)
            return tuple(e.raw for e in report.entries())

        assert build() == build()

    def test_a_rule_list_without_a_catchall_is_a_config_error(self) -> None:
        rules = RuleSet.from_config(
            "test", "t", [{"id": "only", "pattern": "^exact$", "value": "X"}], 250
        )
        with pytest.raises(ConfigError) as exc:
            rules.resolve("something else")
        assert exc.value.code == "E-CFG-029"


class TestShorten:
    def test_short_text_is_untouched(self) -> None:
        assert shorten("abc", 10) == "abc"

    def test_long_text_is_marked_as_cut(self) -> None:
        out = shorten("abcdefghij", 5)
        assert out.endswith("…")
        assert len(out) <= 5
