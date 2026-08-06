"""Shared assembly for the twelve planning documents.

Every module writes one file and stops, but all twelve share a cover, a
disclaimer, a table style and the pagination rule -- so those live here once.
Twelve copies of a cover is twelve covers that can disagree about what the
package is, and §22 gates the disclaimer on every output, which is a check worth
being unable to fail by construction.

**§7.1, and why every diagram starts a page.** The rule is that a diagram sits on
the same page as its own section title, scaled down to fit the space remaining
beneath that title, and moved to the top of the next page if it cannot. Measuring
the space remaining part-way down a page needs a layout engine, and python-docx
is not one -- Word decides where the text breaks, and it decides after this
program has exited.

So the space is not measured; it is *made*. Each diagram section begins on a
fresh page, which makes the remaining space a known quantity -- page height, less
the margins, less the declared reserve for the title and its note -- and the
scale falls out of that and the drawing's own aspect ratio. §7.1's closing
sentence asks for exactly that: a scale derived from fixed page geometry and the
diagram's intrinsic dimensions. The title also carries ``keep-with-next``, so a
reader who edits the document afterwards does not break the binding the rule is
about.

**The xlsx outputs carry the disclaimer too.** Three of the twelve are workbooks,
and a workbook has no cover page. Each gets a first worksheet holding the §0
statement, so the gate that looks for it on every output finds it on all twelve
rather than on nine.
"""

from __future__ import annotations

import io
from collections.abc import Iterable, Sequence
from decimal import Decimal
from pathlib import Path

import docx
from docx.document import Document
from docx.enum.text import WD_BREAK
from docx.shared import Cm, Length, Pt
from docx.table import Table

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.plan.model import PlanningModel
from pharma_layout.report.file3 import Diagram, aspect_ratio, embed_svg, fit_to_page
from pharma_layout.report.ooxml import normalize_zip, page_setup, pin_properties
from pharma_layout.report.xlsx import Sheet, workbook_of, write_workbook

__all__ = [
    "SCOPE_SHEET_TITLE",
    "bullets",
    "diagram_of",
    "gaps_section",
    "heading",
    "new_document",
    "note",
    "paragraph",
    "place_diagram",
    "row",
    "scope_sheet",
    "sheet_table",
    "table",
    "write_document",
    "write_planning_workbook",
]

#: A4 portrait, with File 4's margins: these are running text and tables, which
#: a diagram page's 1 cm margin sets uncomfortably close to the edge.
_PAGE_W, _PAGE_H = Cm(21.0), Cm(29.7)
_MARGIN = Cm(2.0)
_TABLE_STYLE = "Table Grid"
_NOTE_PT = Pt(9)

#: The first worksheet of every planning workbook.
SCOPE_SHEET_TITLE = "Scope & Responsibility"


def new_document(
    plan: PlanningModel, title: str, subtitle: str
) -> tuple[Document, tuple[Length, Length]]:
    """A document with its cover, the §0 statement, and its page set.

    Returns the area content may occupy, because the caller sizing a drawing is
    the only one that knows what page it is being drawn on.
    """
    doc = docx.Document()
    pin_properties(doc)
    available = page_setup(doc, width=_PAGE_W, height=_PAGE_H, margin=_MARGIN)

    doc.add_heading(plan.config.text("project.name"), level=0)
    doc.add_heading(title, level=1)
    note(doc, subtitle)
    note(doc, plan.tables.scope_statement)
    _disclaimer(doc, plan)
    return doc, available


def _disclaimer(doc: Document, plan: PlanningModel) -> None:
    """§0 -- verbatim, never softened, on the opening section of every output."""
    block = doc.add_paragraph(plan.tables.disclaimer)
    for run in block.runs:
        run.font.size = _NOTE_PT
        run.bold = True


def heading(doc: Document, text: str, level: int = 1) -> None:
    doc.add_heading(text, level=level)


def paragraph(doc: Document, text: str) -> None:
    doc.add_paragraph(text)


def note(doc: Document, text: str) -> None:
    """A smaller line: a caption, a basis statement, a qualification."""
    block = doc.add_paragraph(text)
    for run in block.runs:
        run.font.size = _NOTE_PT


def bullets(doc: Document, items: Iterable[str]) -> None:
    for item in items:
        doc.add_paragraph(item, style="List Bullet")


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


# ------------------------------------------------------------------ diagrams


def diagram_of(label: str, svg: bytes) -> Diagram:
    """Wrap rendered SVG bytes with the aspect ratio the fit is computed from."""
    return Diagram(label=label, svg=svg, ratio=aspect_ratio(svg))


def place_diagram(
    doc: Document,
    plan: PlanningModel,
    title: str,
    diagram: Diagram,
    *,
    available: tuple[Length, Length],
    caption: str = "",
    level: int = 1,
    page_break: bool = True,
) -> None:
    """§7.1 -- one diagram, on the same page as the title that introduces it."""
    if page_break:
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    title_block = doc.add_heading(title, level=level)
    title_block.paragraph_format.keep_with_next = True

    reserve: Length = Cm(float(plan.tables.diagram_number("title_reserve_cm")))
    if caption:
        caption_block = doc.add_paragraph(caption)
        caption_block.paragraph_format.keep_with_next = True
        for run in caption_block.runs:
            run.font.size = _NOTE_PT
        reserve = Length(reserve + Cm(float(plan.tables.diagram_number("note_reserve_cm"))))

    width, height = fit_to_page(diagram.ratio, (available[0], Length(available[1] - reserve)))
    block = doc.add_paragraph()
    block.paragraph_format.space_before = Cm(0)
    embed_svg(doc, block.add_run(), diagram, width=width, height=height)


# ------------------------------------------------------------------ §23


def gaps_section(doc: Document, plan: PlanningModel, subjects: Sequence[str] | None = None) -> None:
    """§23 -- the Assumptions & Gaps Register this document relied on.

    Filtered to the subjects the document actually covers where one is given, so
    a Room Data Sheet set carries its rooms' entries and not the whole package's;
    Module 12 passes nothing and consolidates them all, which is what §23's
    closing sentence asks for.
    """
    doc.add_heading("Assumptions & Gaps Register", level=1)
    note(
        doc,
        "Every value taken from a fixed concept table because the input was silent, and every "
        "field the input did not state. Recorded against the room or record it applies to, in "
        "plain sentences, so nothing here was assumed invisibly.",
    )
    wanted = None if subjects is None else set(subjects)
    entries = [n for n in plan.notes if wanted is None or n.subject in wanted]
    if not entries:
        note(doc, "No assumption or gap was recorded against the subjects of this document.")
        return
    built = table(doc, ("Type", "Applies to", "Statement"))
    for entry in entries:
        row(built, (entry.kind, entry.subject, entry.text))


# ------------------------------------------------------------------- writing


def write_document(doc: Document, config: ResolvedConfig, path: Path) -> Path:
    """Serialise deterministically and write, returning the path."""
    raw = io.BytesIO()
    doc.save(raw)
    data = raw.getvalue()
    if config.flag("output.docx_normalize_zip_timestamps"):
        data = normalize_zip(data)
    path.write_bytes(data)
    return path


def scope_sheet(plan: PlanningModel) -> Sheet:
    """The §0 statement as the first worksheet of a planning workbook."""
    return Sheet(
        SCOPE_SHEET_TITLE,
        ("Item", "Statement"),
        [
            ["Scope", plan.tables.scope_statement],
            ["Professional responsibility", plan.tables.disclaimer],
            ["Option", plan.parameters.option or "not stated"],
            ["Vendor choice", plan.parameters.vendor_choice or "not stated"],
        ],
    )


def write_planning_workbook(plan: PlanningModel, sheets: Sequence[Sheet], path: Path) -> Path:
    """A workbook output: the scope sheet first, then the document's own."""
    write_workbook(workbook_of((scope_sheet(plan), *sheets)), path)
    return path


def quantise(value: Decimal, places: str = "0.01") -> str:
    """A figure at a fixed number of decimals, as text for a cell."""
    return str(value.quantize(Decimal(places)))
