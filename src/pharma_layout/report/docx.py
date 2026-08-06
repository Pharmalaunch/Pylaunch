"""The Word assembly every generated document shares.

A heading, a note, a bulleted list, a bordered table, a row. Nothing here knows
what document it is building, which is the point: the planning package and the
SOP set produce different documents and must not produce differently *shaped*
documents, and two copies of a table builder is how two deliverables come to
look like they came from two tools.

**The pagination rule lives here too.** §7.1 of the planning script and §0.9 of
the SOP script ask for the same thing in almost the same words -- a figure never
split across a page boundary, never orphaned from its title, scaled to fit the
space its page actually leaves. Neither can be satisfied by measuring, because
Word decides where text breaks and decides it long after this program exits. So
the space is *made*: a figure section starts a fresh page, and the scale falls
out of the fixed page geometry and the drawing's own aspect ratio. The title
carries keep-with-next as well, so a reader editing the document afterwards does
not break the binding the rule is about.
"""

from __future__ import annotations

import io
from collections.abc import Iterable, Sequence
from pathlib import Path

import docx
from docx.document import Document
from docx.enum.text import WD_BREAK
from docx.shared import Cm, Length, Pt
from docx.table import Table

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.report.file3 import Diagram, aspect_ratio, embed_svg, fit_to_page
from pharma_layout.report.ooxml import normalize_zip, page_setup, pin_properties
from pharma_layout.report.xlsx import Sheet

__all__ = [
    "A4_MARGIN",
    "A4_PORTRAIT",
    "NOTE_PT",
    "bullets",
    "diagram_of",
    "heading",
    "new_document",
    "note",
    "page_break",
    "paragraph",
    "place_diagram",
    "row",
    "sheet_table",
    "table",
    "write_document",
]

#: A4 portrait with margins wide enough for running text and tables. A diagram
#: page could take less, but a document that changed its margins per page reads
#: as two documents stapled together.
A4_PORTRAIT: tuple[Length, Length] = (Cm(21.0), Cm(29.7))
A4_MARGIN: Length = Cm(2.0)
NOTE_PT: Length = Pt(9)
_TABLE_STYLE = "Table Grid"


def new_document(title: str) -> tuple[Document, tuple[Length, Length]]:
    """A pinned, page-set document and the area its content may occupy.

    The area is returned rather than recomputed by the caller, because the two
    numbers that matter to a full-page image -- how wide and how tall it may be
    -- are a function of the page just set, and a file that sized an image
    against a page it did not set is how File 4 once spilled a 17.6 cm drawing
    into a 15.2 cm column.
    """
    doc = docx.Document()
    pin_properties(doc)
    width, height = A4_PORTRAIT
    available = page_setup(doc, width=width, height=height, margin=A4_MARGIN)
    doc.add_heading(title, level=0)
    return doc, available


def heading(doc: Document, text: str, level: int = 1) -> None:
    doc.add_heading(text, level=level)


def paragraph(doc: Document, text: str) -> None:
    doc.add_paragraph(text)


def note(doc: Document, text: str) -> None:
    """A smaller line: a caption, a basis statement, a qualification."""
    block = doc.add_paragraph(text)
    for run in block.runs:
        run.font.size = NOTE_PT


def bullets(doc: Document, items: Iterable[str]) -> None:
    for item in items:
        doc.add_paragraph(item, style="List Bullet")


def page_break(doc: Document) -> None:
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def table(doc: Document, headers: Sequence[str]) -> Table:
    built: Table = doc.add_table(rows=1, cols=len(headers))
    built.style = _TABLE_STYLE
    for cell, text in zip(built.rows[0].cells, headers, strict=True):
        cell.text = text
        for block in cell.paragraphs:
            for run in block.runs:
                run.bold = True
    return built


def row(built: Table, values: Iterable[object], *, bold: bool = False) -> None:
    cells = built.add_row().cells  # type: ignore[no-untyped-call]
    for cell, value in zip(cells, values, strict=True):
        cell.text = "" if value is None else str(value)
        if bold:
            for block in cell.paragraphs:
                for run in block.runs:
                    run.bold = True


def sheet_table(doc: Document, sheet: Sheet, *, level: int = 2) -> None:
    """One worksheet's worth of rows, as a table under its own heading."""
    doc.add_heading(sheet.title, level=level)
    built = table(doc, sheet.columns)
    for values in sheet.rows:
        row(built, ["" if value is None else value for value in values])


def diagram_of(label: str, svg: bytes) -> Diagram:
    """Wrap rendered SVG bytes with the aspect ratio the fit is computed from."""
    return Diagram(label=label, svg=svg, ratio=aspect_ratio(svg))


def place_diagram(
    doc: Document,
    title: str,
    diagram: Diagram,
    *,
    available: tuple[Length, Length],
    reserve: Length,
    caption: str = "",
    level: int = 1,
    break_page: bool = True,
) -> None:
    """One diagram, on the same page as the title that introduces it.

    ``reserve`` is the vertical space the title and its caption will take, which
    the caller declares because it is the caller's page: the drawing is sized
    against what is genuinely left rather than against the whole sheet.
    """
    if break_page:
        page_break(doc)

    title_block = doc.add_heading(title, level=level)
    title_block.paragraph_format.keep_with_next = True

    if caption:
        caption_block = doc.add_paragraph(caption)
        caption_block.paragraph_format.keep_with_next = True
        for run in caption_block.runs:
            run.font.size = NOTE_PT

    width, height = fit_to_page(diagram.ratio, (available[0], Length(available[1] - reserve)))
    block = doc.add_paragraph()
    block.paragraph_format.space_before = Cm(0)
    embed_svg(doc, block.add_run(), diagram, width=width, height=height)


def write_document(doc: Document, config: ResolvedConfig, path: Path) -> Path:
    """Serialise deterministically and write, returning the path."""
    raw = io.BytesIO()
    doc.save(raw)
    data = raw.getvalue()
    if config.flag("output.docx_normalize_zip_timestamps"):
        data = normalize_zip(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path
