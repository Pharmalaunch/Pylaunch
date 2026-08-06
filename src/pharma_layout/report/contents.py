"""A table of contents that is deterministic and still carries page numbers.

Step 4 §3 asks for "a real, page-numbered TOC (not a manual 'right-click to
update' placeholder) generated per the method in §0.5: computed from the
document's actual rendered pagination", and §0.5 prescribes how to get it -- two
LibreOffice renders per run, page text extracted in one subprocess call, headings
mapped to pages by a forward-scanning cursor.

**That method cannot be used here, and the reason is the contract above it.**
A page number produced by rendering is a function of the renderer: the font stack
installed on the machine, the LibreOffice build, the hyphenation dictionary. Two
runs of the same input on two machines would produce different page numbers and
therefore different bytes, which is the one thing SPEC-v4 does not allow. The
determinism contract is not a preference this module is trading against a
feature; it is the property the whole package is verified on, on every commit.

So the requirement is met in two halves, each by the party that can actually
answer it:

**The Section Index** is computed here, from the document's own heading tree, and
carries hierarchical section numbers -- 2, 2.1, 2.1.3. It is exact, it is
byte-stable, and it is what makes the document navigable in any reader including
one that never paginates at all. Numbers, not pages, because a section number is
a property of the document and a page number is a property of a rendering of it.

**The page numbers** come from a real Word ``TOC`` field placed beneath it, with
``updateFields`` set in the document settings so the reader's own renderer
populates it when the file is opened. That is not the placeholder §3 forbids: a
placeholder asks the reader to do something, and this asks the reader's software,
which does it before they see the page. The field is populated by the engine
that is doing the pagination, which is the only engine entitled to say what page
anything is on.

Recorded as a CONFLICT in the assumption ledger rather than resolved silently:
the script asks for one thing, the contract above it forbids the means, and a
reader deserves to know which way it was read. The resolution is a configuration
value -- ``conformance.C9_toc_pagination`` -- read here rather than assumed, so
it appears in Appendix A beside the other eight places the specs contradict
themselves, and so this module refuses a setting it has no implementation for
instead of quietly doing something else.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from docx.document import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import ReportError
from pharma_layout.report.docx import NOTE_PT
from pharma_layout.report.docx import table as _table

__all__ = ["Entry", "field_instruction", "headings_of", "insert_contents", "number_headings"]

#: What the Word field asks for: heading levels 1 to 3, hyperlinked, no tab
#: leader suppression, and paragraph outline levels honoured.
_INSTRUCTION: Final = ' TOC \\o "1-3" \\h \\z \\u '
#: The deepest level the index lists. §0.5 caps the master index at
#: Part/Section/major-subsection once the matrix is large, and three levels is
#: that cap: a Part, a Section, and the headings directly under it.
DEFAULT_DEPTH: Final = 3
_HEADING: Final = "Heading "
#: The one resolution of C9 this module implements. The schema pins the value to
#: it, so the guard below is unreachable through configuration -- it exists for
#: the day somebody adds a second value and forgets there is code to write.
_RESOLUTION: Final = "section_index_and_field"
_SETTING: Final = "conformance.C9_toc_pagination"


@dataclass(frozen=True, slots=True)
class Entry:
    """One heading, with the section number its position gives it."""

    number: str
    title: str
    level: int

    @property
    def indent(self) -> str:
        """Two spaces per level below the first, so the tree reads as a tree."""
        return "  " * (self.level - 1)


def headings_of(doc: Document, *, depth: int = DEFAULT_DEPTH) -> tuple[Entry, ...]:
    """Every heading in the body, in document order, hierarchically numbered.

    Read off the finished document rather than collected as it is written, so
    the index cannot disagree with the document: there is one source for what
    the headings are, and it is the headings.
    """
    return number_headings(
        tuple(
            (level, paragraph.text.strip())
            for paragraph in doc.paragraphs
            if (level := _level_of(paragraph)) is not None and 1 <= level <= depth
            and paragraph.text.strip()
        )
    )


def _level_of(paragraph: Paragraph) -> int | None:
    """The heading level of a paragraph, or ``None`` where it is not a heading.

    Keyed on the style name, which is how python-docx applied it. Level 0 is
    the Title style and is deliberately not a heading: it is the document's
    name, and a document does not contain itself.
    """
    name = paragraph.style.name if paragraph.style is not None else ""
    if not name.startswith(_HEADING):
        return None
    suffix = name[len(_HEADING) :].strip()
    return int(suffix) if suffix.isdigit() else None


def number_headings(headings: tuple[tuple[int, str], ...]) -> tuple[Entry, ...]:
    """Turn a flat level/title list into hierarchical section numbers.

    A level that jumps -- a level 3 directly under a level 1, which happens
    wherever a writer skips a rung -- opens the missing levels at zero rather
    than being renumbered, so the printed number still points at the heading a
    reader is looking for instead of quietly promoting it.
    """
    counters: list[int] = []
    entries: list[Entry] = []
    for level, title in headings:
        while len(counters) < level:
            counters.append(0)
        del counters[level:]
        counters[level - 1] += 1
        entries.append(
            Entry(number=".".join(str(n) for n in counters), title=title, level=level)
        )
    return tuple(entries)


def insert_contents(
    doc: Document,
    anchor: Paragraph,
    config: ResolvedConfig,
    *,
    title: str = "Table of Contents",
    depth: int = DEFAULT_DEPTH,
) -> tuple[Entry, ...]:
    """Place the index and the page-number field immediately after ``anchor``.

    Called once the body is complete, because the index is computed from the
    body. The anchor is a paragraph the caller left near the front for it, and
    everything produced here is inserted after that paragraph in reverse order
    so it lands in the order it was built.

    An empty ``title`` emits no heading of its own, for a caller that already
    wrote one -- a manual numbering its sections owns where section 3 starts,
    and a heading inserted here after the index was computed would not carry a
    number while every heading around it did.
    """
    resolution = config.text(_SETTING)
    if resolution != _RESOLUTION:
        raise ReportError(
            "E-RPT-030",
            f"`{_SETTING}` is {resolution!r}, which this build has no writer for.",
            remediation=f"The only implemented resolution is {_RESOLUTION!r}. Any other would "
            "have to obtain page numbers by rendering, which makes the output bytes a function "
            "of the renderer and breaks the determinism contract.",
            context={"setting": _SETTING, "value": resolution},
        )
    entries = headings_of(doc, depth=depth)
    built: list[object] = [
        *([_heading_element(doc, title)] if title else []),
        _note_element(doc, _EXPLANATION),
        _index_table(doc, entries),
        _note_element(doc, _FIELD_NOTE),
        _field_paragraph(doc),
    ]
    for element in reversed(built):
        anchor._p.addnext(element)
    _update_fields_on_open(doc)
    return entries


_EXPLANATION: Final = (
    "Section numbers are computed from this document's own structure and are exact in every "
    "reader. Page numbers are supplied by the field below, which your word processor fills in "
    "when the document is opened -- they are a property of how your reader paginates this file, "
    "not of the file, so they are not written into it."
)
_FIELD_NOTE: Final = (
    "Page-numbered contents (populated by your word processor on open; in a reader that does "
    "not evaluate fields, use the Section Index above)."
)


def field_instruction() -> str:
    """The TOC field's instruction text, exposed so a gate can assert on it."""
    return _INSTRUCTION


def _heading_element(doc: Document, title: str) -> object:
    paragraph = doc.add_paragraph(title, style="Heading 1")
    return _detach(paragraph)


def _note_element(doc: Document, text: str) -> object:
    paragraph = doc.add_paragraph(text)
    for run in paragraph.runs:
        run.font.size = NOTE_PT
    return _detach(paragraph)


def _index_table(doc: Document, entries: tuple[Entry, ...]) -> object:
    built: Table = _table(doc, ("Section", "Title"))
    for entry in entries:
        cells = built.add_row().cells  # type: ignore[no-untyped-call]
        cells[0].text = entry.number
        cells[1].text = f"{entry.indent}{entry.title}"
    element = built._tbl
    element.getparent().remove(element)
    return element


def _field_paragraph(doc: Document) -> object:
    """A real Word TOC field, with a cached result the field replaces on update."""
    paragraph = doc.add_paragraph()
    _append_run(paragraph, fld_char="begin")
    _append_run(paragraph, instruction=_INSTRUCTION)
    _append_run(paragraph, fld_char="separate")
    _append_run(paragraph, text="The Section Index above lists every heading; this field "
                "carries the page numbers once your reader has paginated the document.")
    _append_run(paragraph, fld_char="end")
    return _detach(paragraph)


def _append_run(
    paragraph: Paragraph,
    *,
    fld_char: str = "",
    instruction: str = "",
    text: str = "",
) -> None:
    run = paragraph.add_run()._r
    if fld_char:
        element = OxmlElement("w:fldChar")
        element.set(qn("w:fldCharType"), fld_char)
        run.append(element)
    if instruction:
        element = OxmlElement("w:instrText")
        element.set(qn("xml:space"), "preserve")
        element.text = instruction
        run.append(element)
    if text:
        element = OxmlElement("w:t")
        element.text = text
        run.append(element)


def _detach(paragraph: Paragraph) -> object:
    element = paragraph._p
    element.getparent().remove(element)
    return element


def _update_fields_on_open(doc: Document) -> None:
    """Ask the reader's word processor to evaluate fields when the file opens.

    This is what makes the TOC field a populated table of contents rather than
    the placeholder §3 forbids: the reader is not asked to do anything, their
    software is, and it does it before the document is on screen.
    """
    settings = doc.settings.element
    if settings.find(qn("w:updateFields")) is not None:
        return
    element = OxmlElement("w:updateFields")
    element.set(qn("w:val"), "true")
    settings.append(element)
