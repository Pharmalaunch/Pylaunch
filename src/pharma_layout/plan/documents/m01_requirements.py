"""Module 1 -- the Project Requirements Document (Step 6 §9).

What the facility must do and the constraints it must satisfy, at the level a
customer can sign and hand to a design team. Built from the two workbooks and
the run parameters, and from nothing else: this is the first module, so there is
no prior output to read and nothing here may reach forward to one.

Every sentence is a fixed template filled with computed values. That is §1.2(d),
and it is what makes the prose stable -- a document whose wording moved between
runs would fail the determinism gate as surely as a moved number, and would be
harder to notice.
"""

from __future__ import annotations

from pathlib import Path

from docx.document import Document

from pharma_layout.naming import artifact_name
from pharma_layout.plan.model import PlanningModel, ProductPlan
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

TITLE = "Project Requirements Document"
_SUBTITLE = (
    "A user-requirement-level brief: what the facility must make, at what rate, "
    "under which standards, and what has been assumed to say so."
)


def build(plan: PlanningModel, out_dir: Path) -> Path:
    doc, _available = new_document(plan, TITLE, _SUBTITLE)

    _purpose(plan, doc)
    _product_scope(plan, doc)
    _capacity(plan, doc)
    _regulatory(plan, doc)
    _classification(plan, doc)
    _user_requirements(plan, doc)
    _site_and_utilities(plan, doc)
    _exclusions(plan, doc)
    gaps_section(doc, plan)

    return write_document(
        doc, plan.config, out_dir / artifact_name(plan.config, "plan01", ".docx")
    )


def _purpose(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "1  Purpose & background")
    products = ", ".join(product.name for product in plan.products)
    paragraph(
        doc,
        f"This document states the requirements a manufacturing facility must satisfy to "
        f"produce {len(plan.products)} product(s) -- {products} -- at the volumes the "
        f"Equipment Matrix declares. It is derived from the Equipment Matrix and the Vendor "
        f"List for the selected option, together with the run parameters recorded in section 3.",
    )
    paragraph(
        doc,
        f"The concept facility comprises {len(plan.rooms)} rooms across "
        f"{len(plan.zone_classes)} classification(s), the highest being "
        f"{plan.highest_grade.label}. Section 5 states what that classification requires.",
    )


def _product_scope(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "2  Product scope")
    built = table(doc, ("Product", "Ingredient", "Strength", "Dosage form", "Option"))
    for product in plan.products:
        row(
            built,
            (
                product.name,
                product.ingredient or "not stated",
                product.strength or "not stated",
                product.dosage_form or "not stated",
                product.option or "not stated",
            ),
        )


def _capacity(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "3  Capacity & demand basis")
    parameters = plan.parameters
    note(
        doc,
        f"Run parameters: overall equipment effectiveness {parameters.oee}, "
        f"{parameters.working_days} working days per year, "
        f"{parameters.operating_hours} operating hours per day. Every figure below can be "
        f"re-derived from these three and the annual volume.",
    )
    built = table(
        doc,
        ("Product", "Annual", "Monthly", "Daily", "Recommended batch size"),
    )
    for product in plan.products:
        row(built, (product.name, *_volumes(product)))


def _volumes(product: ProductPlan) -> tuple[str, str, str, str]:
    return (
        _stated(product.annual),
        _stated(product.monthly),
        _stated(product.daily),
        _stated(product.batch_size),
    )


def _stated(value: object) -> str:
    """A production figure, or a statement that the input did not give one."""
    return "not stated" if value is None else str(value)


def _regulatory(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "4  Regulatory & quality requirements")
    paragraph(doc, "The design is to be developed against the following frame of reference.")
    bullets(doc, plan.tables.standards)
    references = plan.regulatory_references
    if references:
        paragraph(
            doc,
            f"In addition, the Equipment Matrix cites {len(references)} regulatory "
            f"reference(s) against its own operations:",
        )
        bullets(doc, references)
    else:
        note(doc, "The Equipment Matrix cites no operation-level regulatory reference.")


def _classification(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "5  Classified-area and containment requirements")
    built = table(doc, ("Classification", "Rooms", "Airflow", "Target differential"))
    for zone_class in plan.zone_classes:
        rooms = [r for r in plan.rooms if r.zone_class is zone_class]
        first = rooms[0]
        row(
            built,
            (
                zone_class.label,
                str(len(rooms)),
                first.air.airflow,
                f"{first.target_dp} Pa to ambient",
            ),
        )
    contained = [room.room_id for room in plan.rooms if room.containment]
    if contained:
        paragraph(
            doc,
            f"{len(contained)} room(s) carry a containment signal and require a negative "
            f"cascade with airlocks acting as sinks: {', '.join(contained)}.",
        )
    else:
        paragraph(
            doc,
            "No room carries a containment signal, so the facility is a shared facility "
            "operated with controls rather than a dedicated one.",
        )


def _user_requirements(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "6  Key user requirements")
    change_rooms = sum(1 for room in plan.rooms if room.room.boundary is not None)
    automated = sum(
        1
        for room in plan.rooms
        for record in room.room.records
        if record.detail.requires_computer_validation
    )
    bullets(
        doc,
        (
            "Unidirectional material, personnel and waste flows, with no route crossing "
            "another and no shared entry between clean and dirty movements.",
            f"Personnel entry to and exit from classified space through change rooms; the "
            f"concept layout provides {change_rooms} grade-bridging transition(s).",
            "Water systems appropriate to the dosage forms in scope, with the grades of water "
            "each product-contact operation names.",
            f"HVAC delivering the classification, differential pressure and recovery times of "
            f"section 5 across all {len(plan.rooms)} rooms.",
            f"Computerised systems: {automated} equipment record(s) declare a PLC or SCADA "
            f"connection and are therefore in scope for computer-system validation and "
            f"data-integrity controls.",
            "Environmental and personnel monitoring proportionate to each area's grade.",
        ),
    )


def _site_and_utilities(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "7  Site & utility assumptions")
    utilities = sorted({utility for room in plan.rooms for utility in room.utilities})
    programme = plan.programme
    paragraph(
        doc,
        f"The concept assumes a site parcel of {programme.total_parcel.value} m2, of which "
        f"{programme.building_footprint.value} m2 is the building block and "
        f"{programme.site_development.value} m2 is site development. The building gross area "
        f"is {programme.building_gross.value} m2 at a net-to-gross efficiency of "
        f"{programme.net_to_gross}.",
    )
    if utilities:
        paragraph(doc, "The utilities the input names against its operations are:")
        bullets(doc, utilities)


def _exclusions(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "8  Exclusions & interfaces")
    bullets(
        doc,
        (
            "Construction-ready and qualification-ready documents, which licensed "
            "professionals must produce from this concept.",
            "Structural, fire and life-safety design, which no input to this package states.",
            "Effluent treatment sizing and environmental consents beyond the waste egress route.",
            "Site infrastructure outside the parcel: incoming power, water supply and roads.",
            f"Equipment procurement terms. The Vendor List is a concept-level lookup and its "
            f"prices are estimates pending quotation; {len(plan.unpriced_records)} placed "
            f"record(s) carry no price at all.",
        ),
    )
