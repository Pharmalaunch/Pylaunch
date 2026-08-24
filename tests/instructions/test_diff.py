"""Reading a revised specification as a change rather than as a document."""

from __future__ import annotations

from pathlib import Path

from pharma_layout.instructions.diff import compare, sections

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "src" / "pharma_layout" / "instructions" / "scripts"


def script(stem: str) -> str:
    return (SCRIPTS / f"{stem}.md").read_text(encoding="utf-8")


class TestTheSectionIndex:
    def test_a_numbered_clause_keeps_its_number(self) -> None:
        found = sections("## 4. Modular Execution Model\n\nbody\n")
        assert found[0].section_id == "4"
        assert found[0].title == "Modular Execution Model"

    def test_a_lettered_sub_clause_keeps_its_letter(self) -> None:
        found = sections("### 1b-1. Input-Local No-Network Readiness Gate\n\nbody\n")
        assert found[0].section_id == "1b-1"
        assert found[0].key == "1b-1"

    def test_an_unnumbered_heading_is_kept_and_keyed_on_its_text(self) -> None:
        """Dropping it would make the next section look like a child of the wrong parent."""
        found = sections("# Pharmaceutical Equipment Matrix Generator\n\nbody\n")
        assert found[0].section_id is None
        assert found[0].key == "Pharmaceutical Equipment Matrix Generator"

    def test_the_committed_scripts_all_parse(self) -> None:
        for stem in ("step-1-equipment-matrix", "step-3-vendor-listing", "step-6-planning-package"):
            assert sections(script(stem)), stem

    def test_a_body_reference_is_collected(self) -> None:
        found = sections("## 9. Layout\n\nSized under §8e and proved against §21f.\n")
        assert found[0].references == ("8e", "21f")


class TestTheRenumberingTrap:
    """The failure this project has already had, reproduced as a fixture.

    §15 of the Step 3 script grew from 42 columns to 44 on 24 August, inserting
    two at position 13. Every `§15 column N` comment written before that day
    changed meaning. A body-text diff says only "changed"; this must say what.
    """

    BEFORE = (
        "## 15. Workbook\n\n"
        "| A | B | C | D |\n|---|---|---|---|\n| 1 | 2 | 3 | 4 |\n"
    )
    AFTER = (
        "## 15. Workbook\n\n"
        "| A | B | Price | Status | C | D |\n|---|---|---|---|---|---|\n"
        "| 1 | 2 | x | y | 3 | 4 |\n"
    )

    def test_the_column_count_change_is_reported(self) -> None:
        result = compare(self.BEFORE, self.AFTER)
        notes = result.reshaped["15"]
        assert any("4 columns -> 6" in n for n in notes)

    def test_the_new_columns_are_named(self) -> None:
        notes = compare(self.BEFORE, self.AFTER).reshaped["15"]
        assert any("Price" in n and "Status" in n for n in notes)

    def test_an_insertion_is_distinguished_from_an_append(self) -> None:
        """Appending is harmless; inserting moves every later column number."""
        notes = compare(self.BEFORE, self.AFTER).reshaped["15"]
        assert any("inserted, not appended" in n for n in notes)

    def test_appending_is_not_flagged_as_an_insertion(self) -> None:
        appended = (
            "## 15. Workbook\n\n"
            "| A | B | C | D | Price |\n|---|---|---|---|---|\n| 1 | 2 | 3 | 4 | x |\n"
        )
        notes = compare(self.BEFORE, appended).reshaped["15"]
        assert not any("inserted, not appended" in n for n in notes)


class TestComparingRevisions:
    def test_a_document_against_itself_reports_nothing(self) -> None:
        text = script("step-3-vendor-listing")
        assert compare(text, text).is_empty

    def test_an_added_section_is_reported(self) -> None:
        before = "## 1. One\n\nbody\n"
        after = "## 1. One\n\nbody\n\n## 2. Two\n\nmore\n"
        result = compare(before, after)
        assert [s.key for s in result.added] == ["2"]

    def test_a_removed_section_is_reported(self) -> None:
        before = "## 1. One\n\nbody\n\n## 2. Two\n\nmore\n"
        after = "## 1. One\n\nbody\n"
        result = compare(before, after)
        assert [s.key for s in result.removed] == ["2"]

    def test_two_different_scripts_are_mostly_difference(self) -> None:
        result = compare(script("step-1-equipment-matrix"), script("step-3-vendor-listing"))
        assert not result.is_empty
        assert result.added and result.removed
