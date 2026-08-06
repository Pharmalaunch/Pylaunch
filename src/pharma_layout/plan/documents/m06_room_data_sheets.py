"""Module 6 -- the Room Data Sheets (Step 6 §14).

One sheet per room, in the fixed field block §14 names: geometry and
classification from the registers, environmental setpoints and finishes from the
concept tables, equipment and utilities from the join.

**Every field says where it came from.** §14 requires that a value present in the
input be used verbatim and a value not present be flagged as a standard concept
default. So each row carries a source column, and the reader can tell at a glance
which half of the sheet is the customer's data and which half is an engineering
convention waiting to be confirmed.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from docx.document import Document
from docx.enum.text import WD_BREAK

from pharma_layout.naming import artifact_name
from pharma_layout.plan.model import PlanningModel, RoomPlan
from pharma_layout.plan.writers import (
    gaps_section,
    heading,
    new_document,
    note,
    row,
    table,
    write_document,
)

__all__ = ["build"]

TITLE = "Room Data Sheets"
_SUBTITLE = (
    "One concept data sheet per room: what it is, what it holds, what it is served with "
    "and what environment it is designed to."
)

_INPUT = "Input"
_CONCEPT = "Concept default"
_DERIVED = "Derived"


def build(plan: PlanningModel, out_dir: Path) -> Path:
    doc, _available = new_document(plan, TITLE, _SUBTITLE)
    note(
        doc,
        f"{len(plan.rooms)} rooms, in Room_ID order. A row sourced from the input is the "
        f"customer's own value; a row marked as a concept default is an engineering "
        f"convention taken from the fixed tables because the input was silent, and every one "
        f"of those appears in the Assumptions & Gaps Register at the end.",
    )

    for index, room in enumerate(plan.rooms):
        if index:
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        _sheet(plan, doc, room)

    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    gaps_section(doc, plan, [room.room_id for room in plan.rooms])

    return write_document(
        doc, plan.config, out_dir / artifact_name(plan.config, "plan06", ".docx")
    )


def _sheet(plan: PlanningModel, doc: Document, room: RoomPlan) -> None:
    heading(doc, f"{room.room_id}  {room.room.name}", level=1)
    built = table(doc, ("Field", "Value", "Source"))

    for field, value, source in _fields(plan, room):
        row(built, (field, value, source))

    _equipment(plan, doc, room)


def _fields(plan: PlanningModel, room: RoomPlan) -> tuple[tuple[str, str, str], ...]:
    formatter = plan.formatter
    regime = room.room.pressure.regime
    return (
        ("Room_ID", room.room_id, _DERIVED),
        ("Room name", room.room.name, _DERIVED),
        ("Functional zone", room.room.zone, _DERIVED),
        ("Cleanroom grade (zone class)", room.zone_class.label, _DERIVED),
        ("Floor area", f"{_round(room.area)} m2", _DERIVED),
        ("Dimensions (L x W)", formatter.render(room.room.dims), _DERIVED),
        ("Occupancy", f"{room.occupancy} person(s)", _CONCEPT),
        (
            "Pressure regime",
            regime.value if regime is not None else "not stated by the input",
            _INPUT if room.room.pressure.is_sourced else _CONCEPT,
        ),
        ("Target differential", f"{room.target_dp} Pa relative to ambient", _CONCEPT),
        ("Air changes per hour", room.air.ach_basis, _CONCEPT),
        ("Airflow type", room.air.airflow, _CONCEPT),
        ("Recovery time", f"{room.air.recovery_minutes} min" if room.air.recovery_minutes
         else "not applicable", _CONCEPT),
        ("Temperature", room.environment.stated_temperature, _CONCEPT),
        ("Relative humidity", room.environment.stated_humidity, _CONCEPT),
        ("Lighting", f"{room.lighting.stated}", _CONCEPT),
        ("Floor finish", room.finishes.floor, _CONCEPT),
        ("Wall finish", room.finishes.walls, _CONCEPT),
        ("Ceiling finish", room.finishes.ceiling, _CONCEPT),
        ("Supply filtration", room.filtration.terminal, _CONCEPT),
        ("Pre-filtration", room.filtration.prefilter, _CONCEPT),
        (
            "Environmental monitoring",
            "; ".join(room.monitoring) or "not stated by the input",
            _INPUT if room.monitoring else _CONCEPT,
        ),
        (
            "Door",
            formatter.render(room.room.door) if room.room.door else "not derived",
            _DERIVED,
        ),
        (
            "Utilities served",
            ", ".join(room.utilities) or "none named by the input",
            _INPUT if room.utilities else _CONCEPT,
        ),
        (
            "Material of construction",
            "; ".join(room.materials_of_construction) or "not stated by the input",
            _INPUT if room.materials_of_construction else _CONCEPT,
        ),
        (
            "Cleaning method",
            "; ".join(room.cleaning_methods) or "not stated by the input",
            _INPUT if room.cleaning_methods else _CONCEPT,
        ),
        ("Special requirements", _special(room), _DERIVED),
    )


def _special(room: RoomPlan) -> str:
    parts: list[str] = []
    if room.containment:
        parts.append("containment: negative cascade, airlocks as sinks")
    if room.room.boundary is not None:
        lower, upper = room.room.boundary
        parts.append(f"personnel transition bridging {lower.label} to {upper.label}")
    if room.room.sharing is not None and room.room.sharing.shared:
        parts.append(f"shared between {len(room.room.drugs)} product(s)")
    if not room.equipment:
        parts.append("no equipment placed; support or circulation space")
    return "; ".join(parts) or "none"


def _equipment(plan: PlanningModel, doc: Document, room: RoomPlan) -> None:
    """§14 -- the machines in this room, one row each.

    One row per machine, not per Equipment Register row: the register lists a
    shared machine once per drug it serves, and a data sheet showing the same
    filling line twice would read as two lines in one room. The records the
    machine collapses are named in their own column, so the join back to the
    register is still on the page.
    """
    heading(doc, "Equipment", level=2)
    machines = [m for m in plan.machines if m.room_id == room.room_id]
    if not machines:
        note(doc, "No equipment is placed in this room.")
        return
    built = table(
        doc,
        ("Source_Record_ID", "Equipment", "Model", "Category", "Qty", "Footprint", "Serves"),
    )
    for machine in machines:
        row(
            built,
            (
                ", ".join(machine.sids),
                machine.name,
                machine.model or "not stated",
                machine.category,
                machine.qty,
                str(machine.items[0].dims),
                ", ".join(machine.drugs),
            ),
        )


def _round(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))
