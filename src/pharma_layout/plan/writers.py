"""What the twelve planning documents share beyond the generic Word assembly.

The headings, tables and pagination live in :mod:`pharma_layout.report.docx`,
which the SOP set uses too. What is here is what is specific to *this* package:
the cover that states the §0 scope and disclaimer, the §23 Assumptions & Gaps
register, and the workbook wrapper that puts the disclaimer on a scope worksheet
because a workbook has no cover page.

Three of the twelve are workbooks, and §22 gates the disclaimer on every output.
Putting it in the shared wrapper rather than in each of the three is what makes
that gate unable to fail by construction rather than by remembering.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

from docx.document import Document
from docx.shared import Cm, Length

from pharma_layout.plan.model import PlanningModel
from pharma_layout.report.docx import (
    NOTE_PT,
    bullets,
    diagram_of,
    heading,
    note,
    paragraph,
    row,
    sheet_table,
    table,
    write_document,
)
from pharma_layout.report.docx import (
    new_document as _new_document,
)
from pharma_layout.report.docx import place_diagram as _place_diagram
from pharma_layout.report.file3 import Diagram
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
    "quantise",
    "row",
    "scope_sheet",
    "sheet_table",
    "table",
    "write_document",
    "write_planning_workbook",
]

#: The first worksheet of every planning workbook.
SCOPE_SHEET_TITLE = "Scope & Responsibility"


def new_document(
    plan: PlanningModel, title: str, subtitle: str
) -> tuple[Document, tuple[Length, Length]]:
    """A document with its cover, the §0 statement, and its page set."""
    doc, available = _new_document(plan.config.text("project.name"))
    doc.add_heading(title, level=1)
    note(doc, subtitle)
    note(doc, plan.tables.scope_statement)
    _disclaimer(doc, plan)
    return doc, available


def _disclaimer(doc: Document, plan: PlanningModel) -> None:
    """§0 -- verbatim, never softened, on the opening section of every output."""
    block = doc.add_paragraph(plan.tables.disclaimer)
    for run in block.runs:
        run.font.size = NOTE_PT
        run.bold = True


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
    """§7.1 -- one diagram, on the same page as the title that introduces it.

    The reserve is this package's own: the §21 tables declare how much vertical
    space a title and its caption take, so a change to either is a config edit
    rather than a number moved in code.
    """
    reserve: Length = Cm(float(plan.tables.diagram_number("title_reserve_cm")))
    if caption:
        reserve = Length(reserve + Cm(float(plan.tables.diagram_number("note_reserve_cm"))))
    _place_diagram(
        doc,
        title,
        diagram,
        available=available,
        reserve=reserve,
        caption=caption,
        level=level,
        break_page=page_break,
    )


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
