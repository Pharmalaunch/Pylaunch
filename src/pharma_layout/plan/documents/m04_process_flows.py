"""Module 4 -- the Product Process Flow Diagrams (Step 6 §12).

One diagram per drug, from raw-material receipt to finished-goods dispatch, its
operations ordered by Process Sequence Number. A *manufacturing* flow: the
sequence of operations, not the physical layout. The floor plan already answers
where a room sits, and a document that tried to answer both questions at once
would answer neither well.

Each box is coloured by the grade of the room the operation was collapsed into,
so a grade change is visible as a colour change before anyone reads the label --
and the connector across such a change is dashed and named, because a boundary
crossed without an airlock is the defect this diagram exists to make obvious.
"""

from __future__ import annotations

from pathlib import Path

from docx.document import Document
from docx.shared import Length

from pharma_layout.naming import artifact_name
from pharma_layout.plan.diagrams import process_flow_svg
from pharma_layout.plan.model import PlanningModel, ProductPlan
from pharma_layout.plan.writers import (
    diagram_of,
    gaps_section,
    heading,
    new_document,
    note,
    place_diagram,
    row,
    table,
    write_document,
)

__all__ = ["build"]

TITLE = "Product Process Flow Diagrams"
_SUBTITLE = (
    "One concept process flow per product, operations in process-sequence order, with the "
    "critical parameters, quality attributes and in-process controls each step carries."
)


def build(plan: PlanningModel, out_dir: Path) -> Path:
    doc, available = new_document(plan, TITLE, _SUBTITLE)
    _legend(plan, doc)

    for product in plan.products:
        _product(plan, doc, product, available=available)

    heading(doc, "Concept status")
    note(
        doc,
        "These flows are concept-level. Operation sequence, hold points, rework loops and "
        "the parameters that govern each step are subject to detailed process design and to "
        "the development data for each product.",
    )
    gaps_section(doc, plan)

    return write_document(
        doc, plan.config, out_dir / artifact_name(plan.config, "plan04", ".docx")
    )


def _legend(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "Legend", level=1)
    note(
        doc,
        "Box colour is the cleanroom grade of the room the operation is carried out in. A "
        "dashed connector marks a grade change between consecutive operations. The call-outs "
        "beside each box are the input's own CPP, CQA, in-process-control and utility text.",
    )
    built = table(doc, ("Colour key", "Grade", "Rooms at this grade"))
    for zone_class in plan.zone_classes:
        rooms = [r.room_id for r in plan.rooms if r.zone_class is zone_class]
        row(built, (plan.tables.grade_colour(zone_class), zone_class.label, ", ".join(rooms)))


def _product(
    plan: PlanningModel,
    doc: Document,
    product: ProductPlan,
    *,
    available: tuple[Length, Length],
) -> None:
    operations = product.operations
    diagram = diagram_of(f"Process flow -- {product.name}", process_flow_svg(plan, product))
    place_diagram(
        doc,
        plan,
        f"Process flow -- {product.name}",
        diagram,
        available=available,
        caption=(
            f"{len(operations)} operation(s), sequence "
            f"{operations[0].process_seq} to {operations[-1].process_seq}, "
            f"dosage form {product.dosage_form or 'not stated'}."
            if operations
            else "This product has no operation at the selected option."
        ),
    )
