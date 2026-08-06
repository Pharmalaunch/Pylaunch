"""The table of contents, and the conflict it resolves (Step 4 §3, §0.5, C9).

§3 wants page numbers computed from rendered pagination; the determinism
contract forbids obtaining them that way, because a page number from a renderer
is a function of the font stack on the machine. The resolution is two halves --
a computed section index that is exact everywhere, and a Word field the reader's
own software populates -- and the half this program owns has to be exactly right,
because nothing about it raises when it is wrong. A section number that skips,
collides or renumbers between runs is a cross-reference pointing at the wrong
place in a GMP document.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import docx
import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import ConfigError, ReportError
from pharma_layout.report.contents import (
    field_instruction,
    headings_of,
    insert_contents,
    number_headings,
)
from pharma_layout.report.docx import heading, new_document, paragraph, write_document

_STRUCTURE = (
    (1, "Executive Overview"),
    (2, "What Is Included"),
    (2, "Comparison of Options"),
    (3, "Criteria"),
    (1, "Option 1 (Premium)"),
    (2, "Plant Layout"),
    (2, "Equipment Selection"),
    (1, "Option 2 (Budget-Friendly)"),
)


@pytest.fixture(scope="module")
def config():
    return load_config()


@pytest.fixture
def written(config, tmp_path: Path) -> Path:
    doc, _ = new_document("Consolidated Equipment Options Report")
    anchor = doc.add_paragraph("")
    for level, title in _STRUCTURE:
        heading(doc, title, level=level)
        paragraph(doc, "body")
    insert_contents(doc, anchor, config)
    return write_document(doc, config, tmp_path / "report.docx")


class TestTheSectionNumbers:
    def test_they_follow_the_heading_tree(self) -> None:
        numbers = [entry.number for entry in number_headings(_STRUCTURE)]
        assert numbers == ["1", "1.1", "1.2", "1.2.1", "2", "2.1", "2.2", "3"]

    def test_a_skipped_level_opens_at_zero_rather_than_being_promoted(self) -> None:
        """A level 3 directly under a level 1 happens wherever a writer skips a
        rung. Renumbering it to 2.1 would point a cross-reference at a sibling
        it is not; 2.0.1 is ugly and correct, and shows the rung was skipped."""
        entries = number_headings(((1, "Part"), (3, "Orphan"), (2, "Proper")))
        assert [e.number for e in entries] == ["1", "1.0.1", "1.1"]

    def test_every_number_is_unique(self) -> None:
        numbers = [entry.number for entry in number_headings(_STRUCTURE)]
        assert len(set(numbers)) == len(numbers)

    def test_numbering_is_a_pure_function_of_the_structure(self) -> None:
        """The half of the contents this program owns must not move between
        runs -- that is the whole reason the other half is delegated."""
        assert number_headings(_STRUCTURE) == number_headings(_STRUCTURE)


class TestWhatIsReadOffTheDocument:
    def test_the_index_covers_every_heading_in_order(self) -> None:
        doc, _ = new_document("A report")
        for level, title in _STRUCTURE:
            heading(doc, title, level=level)
        entries = headings_of(doc)
        assert [e.title for e in entries] == [title for _, title in _STRUCTURE]

    def test_the_document_title_is_not_a_heading_of_itself(self) -> None:
        doc, _ = new_document("A report")
        heading(doc, "First real heading", level=1)
        titles = [entry.title for entry in headings_of(doc)]
        assert "A report" not in titles
        assert titles == ["First real heading"]

    def test_depth_caps_the_index_the_way_the_section_asks(self) -> None:
        """§0.5 caps the master index at Part/Section/major-subsection once the
        matrix is large, so a 200-drug manual stays navigable."""
        doc, _ = new_document("A report")
        for level, title in ((1, "Part"), (2, "Section"), (3, "Sub"), (4, "Too deep")):
            heading(doc, title, level=level)
        assert [e.title for e in headings_of(doc, depth=2)] == ["Part", "Section"]
        assert len(headings_of(doc, depth=4)) == 4


class TestTheWrittenDocument:
    def test_the_contents_sits_where_the_anchor_was(self, written: Path) -> None:
        reread = docx.Document(str(written))
        headings = [p.text for p in reread.paragraphs if p.style.name.startswith("Heading")]
        assert headings[0] == "Table of Contents"

    def test_the_index_lists_every_heading_of_the_body(self, written: Path) -> None:
        reread = docx.Document(str(written))
        listed = {row.cells[1].text.strip() for row in reread.tables[0].rows[1:]}
        assert listed == {title for _, title in _STRUCTURE}

    def test_a_real_toc_field_carries_the_page_numbers(self, written: Path) -> None:
        """Not a "right-click to update" placeholder: a field the reader's own
        word processor evaluates, which is the only engine that knows what page
        anything is on."""
        with zipfile.ZipFile(written) as archive:
            body = archive.read("word/document.xml").decode("utf-8")
            settings = archive.read("word/settings.xml").decode("utf-8")
        assert field_instruction().strip() in body
        assert "fldChar" in body
        assert "updateFields" in settings

    def test_no_page_number_is_written_into_the_file(self, written: Path) -> None:
        """The point of the whole arrangement. A page number in the bytes would
        be a page number produced by this machine's idea of pagination."""
        reread = docx.Document(str(written))
        for row in reread.tables[0].rows[1:]:
            assert not row.cells[1].text.strip().endswith(tuple("0123456789"))

    def test_two_builds_produce_identical_bytes(self, config, tmp_path: Path) -> None:
        def build(name: str) -> bytes:
            doc, _ = new_document("Consolidated Equipment Options Report")
            anchor = doc.add_paragraph("")
            for level, title in _STRUCTURE:
                heading(doc, title, level=level)
                paragraph(doc, "body")
            insert_contents(doc, anchor, config)
            return write_document(doc, config, tmp_path / name).read_bytes()

        assert build("one.docx") == build("two.docx")


class TestTheConflictIsRecorded:
    def test_the_resolution_is_configuration_and_not_an_assumption_in_code(
        self, config
    ) -> None:
        assert config.text("conformance.C9_toc_pagination") == "section_index_and_field"

    def test_the_schema_refuses_a_resolution_nobody_implemented(self) -> None:
        """The first line of defence, and the strongest: the value is locked to
        one member, so an override naming another never reaches a writer at
        all. This is the same shape C1 uses for the same reason."""
        with pytest.raises(ConfigError) as caught:
            load_config(set_overrides=["conformance.C9_toc_pagination=render_pages"])
        assert caught.value.code == "E-CFG-020"
        assert "C9_toc_pagination" in str(caught.value)

    def test_the_writer_refuses_it_too_if_it_ever_arrives(self) -> None:
        """Guarded a second time in the writer, for the day somebody widens the
        enum and forgets there is code to write. A setting with no writer behind
        it must say so rather than quietly producing something else."""
        cfg = ResolvedConfig(
            data={"conformance": {"C9_toc_pagination": "render_pages"}},
            provenance={},
            layers=(),
        )
        doc, _ = new_document("A report")
        anchor = doc.add_paragraph("")
        heading(doc, "Something", level=1)
        with pytest.raises(ReportError) as caught:
            insert_contents(doc, anchor, cfg)
        assert caught.value.code == "E-RPT-030"
        assert "conformance.C9_toc_pagination" in str(caught.value)
