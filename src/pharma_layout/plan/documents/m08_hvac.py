"""Module 8 -- the HVAC & Pressure-Cascade Concept (Step 6 §16).

Five parts, in §16's order: how the rooms group into air-handling units, what
each room's air is, how the cascade steps, the cascade drawn, and what happens
to the air that is not recirculated.

**The AHU grouping rule is fixed, and it is two sentences long.** §16.1: one AHU
set per contiguous same-grade zone, and potent or containment areas on dedicated
once-through units. Contiguity is read off the layout -- rooms sharing a
corridor -- rather than judged, so the grouping is a consequence of the plan and
not an opinion about it. Where a grade appears on two corridors it takes two AHU
sets, which is the answer the rule gives and usually the right one: a duct run
across a building is a duct run across a grade boundary.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from docx.document import Document
from docx.shared import Length

from pharma_layout.model.enums import ZoneClass
from pharma_layout.naming import artifact_name
from pharma_layout.plan.diagrams import cascade_svg
from pharma_layout.plan.loads import build_loads
from pharma_layout.plan.model import PlanningModel, RoomPlan
from pharma_layout.plan.writers import (
    bullets,
    diagram_of,
    gaps_section,
    heading,
    new_document,
    note,
    paragraph,
    place_diagram,
    row,
    table,
    write_document,
)

__all__ = ["build", "group_ahus"]

TITLE = "HVAC & Pressure-Cascade Concept"
_SUBTITLE = (
    "Air-handling grouping, per-room design air, and the differential-pressure cascade "
    "the classification requires."
)


@dataclass(frozen=True, slots=True)
class Ahu:
    """One air-handling set: a grade, a corridor, and the rooms it serves."""

    ahu_id: str
    zone_class: ZoneClass
    corridor: int | None
    dedicated: bool
    rooms: tuple[RoomPlan, ...]

    @property
    def area(self) -> Decimal:
        return sum((room.area for room in self.rooms), Decimal(0))


def build(plan: PlanningModel, out_dir: Path) -> Path:
    doc, available = new_document(plan, TITLE, _SUBTITLE)
    ahus = group_ahus(plan)

    _grouping(doc, ahus)
    _per_room(plan, doc)
    _cascade_scheme(plan, doc)
    _cascade_diagram(plan, doc, available=available)
    _fresh_air(plan, doc, ahus)
    gaps_section(doc, plan, [room.room_id for room in plan.rooms])

    return write_document(
        doc, plan.config, out_dir / artifact_name(plan.config, "plan08", ".docx")
    )


def group_ahus(plan: PlanningModel) -> tuple[Ahu, ...]:
    """§16.1 -- one set per contiguous same-grade zone; containment on its own.

    Contiguity is "served by the same corridor", which is the layout's own
    statement of which rooms sit together. A contained room is never grouped: it
    takes a dedicated once-through unit, alone, because the whole point of the
    containment cascade is that its air does not join anyone else's.
    """
    corridors = {
        room_id: row.corridor
        for building in plan.facility.buildings
        for row in building.rows
        for room_id in row.room_ids
    }
    groups: dict[tuple[int, str, int], list[RoomPlan]] = {}
    dedicated: list[RoomPlan] = []
    for room in plan.rooms:
        if room.containment:
            dedicated.append(room)
            continue
        corridor = corridors.get(room.room_id, 0)
        groups.setdefault((int(room.zone_class), room.zone_class.name, corridor), []).append(room)

    ahus: list[Ahu] = []
    for index, key in enumerate(sorted(groups, reverse=True), start=1):
        rank, _name, corridor = key
        ahus.append(
            Ahu(
                ahu_id=f"AHU-{index:02d}",
                zone_class=ZoneClass(rank),
                corridor=corridor,
                dedicated=False,
                rooms=tuple(groups[key]),
            )
        )
    for offset, room in enumerate(dedicated, start=len(ahus) + 1):
        ahus.append(
            Ahu(
                ahu_id=f"AHU-{offset:02d}",
                zone_class=room.zone_class,
                corridor=corridors.get(room.room_id),
                dedicated=True,
                rooms=(room,),
            )
        )
    return tuple(ahus)


def _grouping(doc: Document, ahus: tuple[Ahu, ...]) -> None:
    heading(doc, "1  Air-handling unit grouping")
    note(
        doc,
        "One air-handling set per contiguous same-grade zone; every containment area on a "
        "dedicated once-through unit of its own.",
    )
    built = table(
        doc,
        ("AHU", "Grade", "Corridor served", "Rooms", "Floor area (m2)", "Type", "Room_IDs"),
    )
    for ahu in ahus:
        row(
            built,
            (
                ahu.ahu_id,
                ahu.zone_class.label,
                f"Corridor {ahu.corridor}" if ahu.corridor is not None else "not corridor-served",
                str(len(ahu.rooms)),
                _round(ahu.area),
                "Dedicated, once-through" if ahu.dedicated else "Recirculating",
                ", ".join(room.room_id for room in ahu.rooms),
            ),
        )


def _per_room(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "2  Per-room HVAC schedule")
    loads = build_loads(plan)
    supply = {room.room_id: room.supply_volume for room in loads.rooms}
    built = table(
        doc,
        (
            "Room_ID",
            "Grade",
            "Airflow",
            "Design ACH",
            "Supply (m3/h)",
            "Supply filtration",
            "Pre-filtration",
            "Temperature",
            "Humidity",
            "Target dP",
        ),
    )
    for room in plan.rooms:
        row(
            built,
            (
                room.room_id,
                room.zone_class.label,
                room.air.airflow,
                room.air.ach_basis,
                _round(supply.get(room.room_id, Decimal(0))),
                room.filtration.terminal,
                room.filtration.prefilter,
                room.environment.stated_temperature,
                room.environment.stated_humidity,
                f"{room.target_dp} Pa",
            ),
        )


def _cascade_scheme(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "3  Pressure-cascade scheme")
    tables = plan.tables
    low, high = tables.cascade_range(containment=False)
    paragraph(
        doc,
        f"{low} to {high} Pa is held across each grade boundary, designed at "
        f"{tables.cascade_pa(containment=False)} Pa. {tables.cascade('direction')}",
    )
    if plan.containment_required:
        clow, chigh = tables.cascade_range(containment=True)
        paragraph(
            doc,
            f"Containment areas reverse the cascade: {clow} to {chigh} Pa relative to the "
            f"adjacent space, designed at {tables.cascade_pa(containment=True)} Pa.",
        )
    bullets(
        doc,
        (
            tables.cascade("airlock_positive"),
            tables.cascade("airlock_negative"),
            tables.cascade("monitoring"),
        ),
    )
    built = table(doc, ("Grade", "Cascade step", "Target dP to ambient", "Rooms"))
    for zone_class in plan.zone_classes:
        rooms = [r for r in plan.rooms if r.zone_class is zone_class]
        first = rooms[0]
        row(
            built,
            (
                zone_class.label,
                str(first.cascade_step),
                f"{first.target_dp} Pa",
                str(len(rooms)),
            ),
        )


def _cascade_diagram(
    plan: PlanningModel, doc: Document, *, available: tuple[Length, Length]
) -> None:
    place_diagram(
        doc,
        plan,
        "4  Pressure-cascade diagram",
        diagram_of("Pressure cascade", cascade_svg(plan)),
        available=available,
        caption=(
            "Nodes are the grades present, coloured as the floor plan colours them; each "
            "arrow is one boundary of the cascade, pointing from the higher pressure to the "
            "lower."
        ),
    )


def _fresh_air(plan: PlanningModel, doc: Document, ahus: tuple[Ahu, ...]) -> None:
    heading(doc, "5  Fresh air, recirculation and recovery")
    once_through = [ahu.ahu_id for ahu in ahus if ahu.dedicated]
    paragraph(
        doc,
        f"Recirculating units serve every grouped zone; the {len(once_through)} dedicated "
        f"unit(s) are once-through and are not recirculated at all, which is what makes them "
        f"dedicated. Fresh-air quantity is set by occupancy, exhaust make-up and pressurisation "
        f"and is confirmed by the design team against the room-by-room schedule above.",
    )
    built = table(doc, ("Grade", "Recovery after intervention"))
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
    note(
        doc,
        f"Exhaust is modelled at {plan.tables.exhaust_fraction} of each room's supply volume "
        f"and appears, per room, in the Utility Requirement & Load Matrix.",
    )


def _round(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))
