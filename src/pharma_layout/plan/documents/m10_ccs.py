"""Module 10 -- the Contamination Control Strategy (Step 6 §18).

The holistic, Annex-1-aligned CCS at concept level: nine elements in a fixed
order, each filled from what the model actually says about this facility rather
than from a template of what a facility usually says.

**The dedicated-versus-shared narrative is selected by rule.** §18 requires it:
a potent, cytotoxic, sensitising or biological product -- detected by the
segregation-keyword class the sharing policy already applies -- triggers the
dedicated-facility narrative, and everything else triggers shared-with-controls.
Neither is chosen per run, and both are stated with the evidence that selected
them, so a reviewer can disagree with the classification rather than with the
conclusion.

**MACO is a placeholder and says so.** §21k requires it. A concept package that
printed a milligram figure for maximum allowable carryover would be handing a
cleaning limit to somebody entitled to assume it had been calculated, and the
three quantities it needs -- a confirmed PDE, the next product's smallest batch,
the largest shared surface -- are none of them fixed at this stage.
"""

from __future__ import annotations

from pathlib import Path

from docx.document import Document

from pharma_layout.model.enums import RoomKind
from pharma_layout.naming import artifact_name
from pharma_layout.plan.documents import m03_compliance
from pharma_layout.plan.documents.m08_hvac import group_ahus
from pharma_layout.plan.model import PlanningModel
from pharma_layout.plan.writers import (
    bullets,
    gaps_section,
    heading,
    new_document,
    note,
    paragraph,
    row,
    table,
    write_document,
)

__all__ = ["build"]

TITLE = "Contamination Control Strategy"
_SUBTITLE = (
    "The concept CCS across premises, personnel, utilities, process, cross-contamination, "
    "cleaning, monitoring and the quality system."
)


def build(plan: PlanningModel, out_dir: Path) -> Path:
    doc, _available = new_document(plan, TITLE, _SUBTITLE)
    elements = plan.tables.ccs_elements
    sections = (
        _premises,
        _personnel,
        _utilities,
        _process,
        _cross_contamination,
        _cleaning,
        _monitoring,
        _quality_system,
        _review,
    )
    for index, (title, section) in enumerate(zip(elements, sections, strict=True), start=1):
        heading(doc, f"{index}  {title}")
        section(plan, doc)

    gaps_section(doc, plan)
    return write_document(
        doc, plan.config, out_dir / artifact_name(plan.config, "plan10", ".docx")
    )


def _premises(plan: PlanningModel, doc: Document) -> None:
    ahus = group_ahus(plan)
    changes = [r for r in plan.rooms if r.room.kind is RoomKind.CHANGE]
    paragraph(
        doc,
        f"The facility is zoned into {len(plan.zone_classes)} classification(s) served by "
        f"{len(ahus)} air-handling set(s), with a differential-pressure cascade of "
        f"{plan.tables.cascade_pa(containment=False)} Pa across each grade boundary and the "
        f"highest pressure at the highest grade. {len(changes)} change room(s) bridge the "
        f"grade boundaries; a grade boundary crossed without one is reported as a segregation "
        f"finding in the Room Adjacency Matrix.",
    )
    built = table(doc, ("Grade", "Rooms", "Finishes -- floor", "Terminal filtration"))
    for zone_class in plan.zone_classes:
        rooms = [r for r in plan.rooms if r.zone_class is zone_class]
        first = rooms[0]
        row(
            built,
            (zone_class.label, str(len(rooms)), first.finishes.floor, first.filtration.terminal),
        )


def _personnel(plan: PlanningModel, doc: Document) -> None:
    changes = [r for r in plan.rooms if r.room.kind is RoomKind.CHANGE]
    paragraph(
        doc,
        "Personnel enter classified space only through a change room and leave only through "
        "a de-gowning transition. Gowning is specified for the grade being entered, not for "
        "the grade being left, and the airlock between two grades is operated as a bubble "
        "where the higher grade is aseptic and as a sink where it is contained.",
    )
    if changes:
        built = table(doc, ("Room_ID", "Transition", "Grade boundary bridged", "Occupancy"))
        for room in changes:
            lower, upper = room.room.boundary if room.room.boundary is not None else (None, None)
            row(
                built,
                (
                    room.room_id,
                    room.room.name,
                    f"{lower.label} to {upper.label}"
                    if lower is not None and upper is not None
                    else "not derived",
                    str(room.occupancy),
                ),
            )
    else:
        note(doc, "No change room is derivable from the input; this is a recorded gap.")


def _utilities(plan: PlanningModel, doc: Document) -> None:
    named = sorted({utility for room in plan.rooms for utility in room.utilities})
    paragraph(
        doc,
        "Water, process gases and HVAC are contamination-control systems in their own right. "
        "Each is generated, stored and distributed to a specification appropriate to the "
        "grade it serves, monitored continuously where the grade demands it, and qualified "
        "before use.",
    )
    if named:
        bullets(doc, named)
    else:
        note(doc, "The input names no utility against any operation; this is a recorded gap.")


def _process(plan: PlanningModel, doc: Document) -> None:
    records = plan.facility.records
    contact = [r for r in records if r.detail.is_contact_product]
    cleaned = [r for r in records if r.detail.cip_or_sip]
    materials = sorted({m for room in plan.rooms for m in room.materials_of_construction})
    paragraph(
        doc,
        f"{len(contact)} of {len(records)} equipment record(s) are product-contact and "
        f"{len(cleaned)} declare clean-in-place or steam-in-place. Transfers between "
        f"operations are closed wherever the process permits, and every product-contact "
        f"surface is of a material qualified for the product it touches.",
    )
    if materials:
        paragraph(doc, "Materials of construction the input names:")
        bullets(doc, materials)


def _cross_contamination(plan: PlanningModel, doc: Document) -> None:
    tables = plan.tables
    contained = [room.room_id for room in plan.rooms if room.containment]
    paragraph(doc, tables.hbel("method"))
    if contained:
        paragraph(doc, tables.hbel("potent_default"))
        paragraph(
            doc,
            f"{len(contained)} room(s) carry the containment signal: {', '.join(contained)}. "
            f"Each takes a dedicated once-through air-handling unit and a negative cascade.",
        )
    else:
        paragraph(doc, tables.hbel("standard_default"))
        paragraph(
            doc,
            f"The facility manufactures {len(plan.products)} product(s) with no segregation "
            f"keyword, so it is operated as a shared facility with controls: campaign "
            f"changeover, validated cleaning between products, and line clearance verified "
            f"before each campaign.",
        )
    paragraph(doc, "Worst-case bracketing selects the product that governs the group by:")
    bullets(doc, tables.worst_case_criteria)


def _cleaning(plan: PlanningModel, doc: Document) -> None:
    methods = sorted({method for room in plan.rooms for method in room.cleaning_methods})
    paragraph(doc, plan.tables.hbel("maco_note"))
    if methods:
        paragraph(doc, "Cleaning methods the input states against its operations:")
        bullets(doc, methods)
    else:
        note(doc, "The input states no cleaning method; this is a recorded gap.")


def _monitoring(plan: PlanningModel, doc: Document) -> None:
    paragraph(
        doc,
        "Environmental and personnel monitoring is set by grade: viable and non-viable "
        "particulate, surface and personnel sampling, with alert and action limits and a "
        "trending programme. The requirement each room carries is the input's own.",
    )
    built = table(doc, ("Room_ID", "Grade", "Monitoring requirement"))
    for room in plan.rooms:
        row(
            built,
            (
                room.room_id,
                room.zone_class.label,
                "; ".join(room.monitoring) or "not stated by the input",
            ),
        )


def _quality_system(plan: PlanningModel, doc: Document) -> None:
    automated = [
        record.sid
        for record in plan.facility.records
        if record.detail.requires_computer_validation
    ]
    paragraph(
        doc,
        f"The contamination control strategy is owned by the pharmaceutical quality system: "
        f"change control, deviation and CAPA, periodic review, and training. "
        f"{len(automated)} equipment record(s) declare a PLC or SCADA connection and are "
        f"therefore GxP computerised systems, subject to access control, audit trail review "
        f"and the data-integrity expectations of the standards in the frame of reference.",
    )


def _review(plan: PlanningModel, doc: Document) -> None:
    areas = len(m03_compliance.rows_for(plan))
    paragraph(
        doc,
        f"The strategy is reviewed as a whole rather than element by element: monitoring "
        f"trends, deviations, change control and product quality review are read together to "
        f"judge whether the controls remain effective. The {areas} requirement areas of the "
        f"Regulatory Compliance Matrix are the checklist that review works from, and any area "
        f"whose status is not fully addressed is an input to it.",
    )
