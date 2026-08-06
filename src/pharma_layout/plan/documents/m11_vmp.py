"""Module 11 -- the Validation Master Plan framework (Step 6 §19).

The concept VMP and, at the centre of it, the qualification matrix: one row per
qualifiable item with the activities it requires.

**The scope is derived by rule, so it is the same scope every run.** §19: an
equipment-bearing room or a classified area takes the full set; a support room
with neither is reduced. That question is asked once, on the room, by
:attr:`~pharma_layout.plan.model.RoomPlan.is_qualifiable` -- the Room Data Sheets
read the same property, so the two documents cannot disagree about which rooms
are in scope.

Design qualification is the one activity every item takes, including the reduced
ones: a room whose design is never reviewed is a room built to nobody's
requirement, and the reduction §19 permits is in what is tested afterwards.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from docx.document import Document

from pharma_layout.naming import artifact_name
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

__all__ = ["build", "qualification_rows"]

TITLE = "Validation Master Plan Framework"
_SUBTITLE = (
    "The concept validation lifecycle, the qualification matrix it produces, and the "
    "cleaning, process and computer-system validation approaches that follow from it."
)

_REQUIRED = "Required"
_REDUCED = "Reduced"
_NOT_APPLICABLE = "n/a"


@dataclass(frozen=True, slots=True)
class Qualifiable:
    """One item of the qualification matrix, and what it requires."""

    item_id: str
    description: str
    system: str
    activities: tuple[str, ...]
    basis: str


def build(plan: PlanningModel, out_dir: Path) -> Path:
    doc, _available = new_document(plan, TITLE, _SUBTITLE)

    _policy(doc)
    _scope(plan, doc)
    _matrix(plan, doc)
    _computer_systems(plan, doc)
    _cleaning(plan, doc)
    _process(plan, doc)
    _utilities(plan, doc)
    _deliverables(plan, doc)
    gaps_section(doc, plan)

    return write_document(
        doc, plan.config, out_dir / artifact_name(plan.config, "plan11", ".docx")
    )


def _policy(doc: Document) -> None:
    heading(doc, "1  Validation policy & lifecycle")
    paragraph(
        doc,
        "Qualification follows the V-model: user requirements, design qualification, "
        "installation qualification, operational qualification, performance qualification, "
        "and continued process verification through the product lifecycle. Effort is "
        "allocated by risk, in the sense ICH Q9 gives it -- the depth of testing at each "
        "stage follows from the impact of the system on product quality, not from its cost.",
    )
    bullets(
        doc,
        (
            "DQ -- the design is checked against the user requirements before anything is built.",
            "IQ -- the installation is checked against the design and the vendor documentation.",
            "OQ -- the system is challenged across its operating range.",
            "PQ -- the system is shown to perform, repeatedly, with the actual process.",
        ),
    )


def _scope(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "2  Scope")
    qualifiable = [room for room in plan.rooms if room.is_qualifiable]
    paragraph(
        doc,
        f"In scope: {len(qualifiable)} of {len(plan.rooms)} rooms, "
        f"{len(group_ahus(plan))} air-handling set(s), "
        f"{len(plan.tables.utility_columns)} utility systems and "
        f"{len(plan.machines)} machine(s). A room that neither holds "
        f"equipment nor carries a classification takes a reduced set: its installation is "
        f"verified and its design reviewed, and there is nothing on which to run an "
        f"operational or performance challenge.",
    )
    paragraph(
        doc,
        "Out of scope for this framework: the protocols themselves, the acceptance criteria "
        "for each test, and the qualification of the site infrastructure outside the building.",
    )


def _matrix(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "3  Qualification matrix")
    note(
        doc,
        "One row per qualifiable item, derived from the model by fixed rule. The same inputs "
        "yield the same scope.",
    )
    activities = plan.tables.vmp_activities
    built = table(doc, ("Item", "Description", "System", *activities, "Basis"))
    for item in qualification_rows(plan):
        row(built, (item.item_id, item.description, item.system, *item.activities, item.basis))


def qualification_rows(plan: PlanningModel) -> tuple[Qualifiable, ...]:
    """§19.3 -- every qualifiable item, in a fixed order: rooms, AHUs, utilities, equipment."""
    activities = plan.tables.vmp_activities
    items: list[Qualifiable] = []

    for room in plan.rooms:
        full = room.is_qualifiable
        items.append(
            Qualifiable(
                item_id=room.room_id,
                description=room.room.name,
                system="Room / cleanroom envelope",
                activities=tuple(
                    _REQUIRED if full or name == "DQ" else _NOT_APPLICABLE for name in activities
                ),
                basis=(
                    "classified area or equipment-bearing room"
                    if full
                    else "support room: design reviewed and installation verified only"
                ),
            )
        )

    items.extend(
        Qualifiable(
            item_id=ahu.ahu_id,
            description=f"{ahu.zone_class.label}, {len(ahu.rooms)} room(s)",
            system="HVAC",
            activities=tuple(_REQUIRED for _ in activities),
            basis="every air-handling set serving a classified area is fully qualified",
        )
        for ahu in group_ahus(plan)
    )
    items.extend(
        Qualifiable(
            item_id=column.id.upper(),
            description=column.heading,
            system="Utility",
            activities=tuple(_REQUIRED for _ in activities),
            basis="a utility reaching a product-contact operation is fully qualified",
        )
        for column in plan.tables.utility_columns
    )

    for machine in plan.machines:
        contact = machine.detail.is_contact_product
        items.append(
            Qualifiable(
                item_id=machine.sid,
                description=f"{machine.name} ({machine.room_id})",
                system="Equipment",
                activities=tuple(
                    _REQUIRED if contact or name in ("DQ", "IQ", "OQ") else _REDUCED
                    for name in activities
                ),
                basis=(
                    "product-contact equipment: full qualification including performance"
                    if contact
                    else "non-contact equipment: performance qualification reduced to a "
                    "functional check"
                ),
            )
        )

    return tuple(items)


def _computer_systems(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "4  Computer system validation & data integrity")
    automated = [
        record for record in plan.facility.records if record.detail.requires_computer_validation
    ]
    paragraph(
        doc,
        f"{len(automated)} equipment record(s) declare a PLC or SCADA connection and are "
        f"therefore GxP computerised systems. Each is categorised under GAMP 5, and the "
        f"validation effort follows the category: configuration and data controls for a "
        f"configurable package, full lifecycle for anything bespoke.",
    )
    bullets(
        doc,
        (
            "Access control with individual, attributable accounts; no shared logins.",
            "Audit trails enabled, protected from amendment, and reviewed on a stated cycle.",
            "Backup, restore and archive procedures verified rather than assumed.",
            "Electronic records and signatures assessed against 21 CFR Part 11 and EU Annex 11.",
        ),
    )


def _cleaning(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "5  Cleaning validation approach")
    contact = [r for r in plan.facility.records if r.detail.is_contact_product]
    paragraph(
        doc,
        f"{len(contact)} product-contact record(s) fall within cleaning validation. The "
        f"worst-case product brackets the group by solubility, toxicity and difficulty to "
        f"clean, and the acceptance limit follows from the health-based exposure limit -- "
        f"which is why the Contamination Control Strategy carries MACO as a placeholder "
        f"rather than a figure at this stage.",
    )


def _process(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "6  Process validation approach")
    built = table(doc, ("Product", "Operations", "Critical process parameters identified"))
    for product in plan.products:
        stated = sum(
            1 for record in product.records if record.detail.critical_process_parameters
        )
        row(built, (product.name, str(len(product.operations)), f"{stated} operation(s)"))
    note(
        doc,
        "Process performance qualification runs consecutive batches at commercial scale "
        "against predefined criteria; the number of batches is set by risk and by process "
        "understanding, not by convention.",
    )


def _utilities(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "7  Utilities & environmental qualification")
    paragraph(
        doc,
        "Water systems are qualified in three phases before routine release; clean steam, "
        "compressed air and nitrogen are qualified against the pharmacopoeial or ISO quality "
        "they are specified to. Cleanroom classification is qualified at rest and in "
        "operation, with recovery time demonstrated at every grade that states one.",
    )
    built = table(doc, ("Grade", "Recovery to be demonstrated"))
    for zone_class in plan.zone_classes:
        first = next(r for r in plan.rooms if r.zone_class is zone_class)
        row(
            built,
            (
                zone_class.label,
                f"{first.air.recovery_minutes} minutes"
                if first.air.recovery_minutes
                else "not applicable at this classification",
            ),
        )


def _deliverables(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "8  Documentation, deliverables & responsibilities")
    items = qualification_rows(plan)
    paragraph(
        doc,
        f"The matrix in section 3 produces {len(items)} qualifiable item(s). Each requires a "
        f"protocol, an executed report and a deviation record where the two differ. The "
        f"validation lead owns the plan; system owners execute; quality assurance approves "
        f"every protocol before execution and every report before release.",
    )
