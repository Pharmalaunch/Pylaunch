"""Module 5 -- the Material, Personnel & Waste Flow Diagrams (Step 6 §13).

Three drawings on one reconstructed plan skeleton: how materials move, how
people move, and how waste leaves. One flow per page, because the whole reason
they are three drawings and not one is that a reader can follow a single
movement without another crossing it.

**The geometry is reconstructed, not re-derived.** §13 is explicit: the placements
the Room Register persists are re-used, and the plant is never recomputed from
the Equipment Matrix. Every rectangle here is the rectangle the floor plan drew.

**Waste is derived; the other two are read.** The model traces material and
personnel already. Waste is the third convention §13 asks for and no stage
before this one produced it, so each equipment-bearing room's egress to the
effluent element of the utility row is derived here -- and where the utility row
names no such element, no leg is drawn and the gap is recorded rather than a
destination invented.

**Staffing and the end-to-end personnel-flow matrix live on this module by §13.**
§21m fixes the working calendar (330 days, 3 shifts, 273 net) and the nine
personnel types the roster prints; the flow matrix walks each drug's operations
in process-sequence order and joins the room every step was collapsed into. The
codes staffing each destination room are resolved from :attr:`PlanningTables.personnel_role_rules`
-- a keyword table on operation text, first match wins, with the operator code
switched by the destination grade. Where consecutive operations cross a grade
boundary the Room-From cell says so as ``prev_room -> gown_room``, using the
change room the Room Register itself names between the two grades.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from docx.document import Document
from docx.shared import Length

from pharma_layout.model.enums import ZoneClass
from pharma_layout.naming import artifact_name
from pharma_layout.plan.diagrams import MATERIAL, PERSONNEL, WASTE, flow_svg
from pharma_layout.plan.model import GAP, Note, PlanningModel, RoomPlan
from pharma_layout.plan.writers import (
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

__all__ = ["FlowRow", "build", "personnel_flow_rows"]

TITLE = "Material, Personnel & Waste Flow Diagrams"
_SUBTITLE = (
    "The three movement conventions drawn separately over the concept layout, each "
    "corridor-routed and offset where they would otherwise coincide."
)

_CAPTIONS = {
    MATERIAL: (
        "Receipt to dispensing to processing to filling and packing to dispatch. Legs are "
        "corridor-routed and never cross a room card."
    ),
    PERSONNEL: (
        "Entry through gowning, into classified areas, out through de-gowning. The change "
        "rooms are walked in sequence, ascending on entry and descending on exit."
    ),
    WASTE: (
        "Room egress routed to the effluent-treatment element of the utility row, kept "
        "segregated from both the material and the personnel routes."
    ),
}


def build(plan: PlanningModel, out_dir: Path) -> Path:
    enriched = plan.with_notes(_waste_notes(plan))
    doc, available = new_document(enriched, TITLE, _SUBTITLE)
    _legend(doc)

    for kind in (MATERIAL, PERSONNEL, WASTE):
        _flow(enriched, doc, kind, available=available)

    _staffing(enriched, doc)
    _roster(enriched, doc)
    _personnel_matrix(enriched, doc)

    gaps_section(doc, enriched)
    return write_document(
        doc, plan.config, out_dir / artifact_name(plan.config, "plan05", ".docx")
    )


@dataclass(frozen=True, slots=True)
class FlowRow:
    """One row of the End-to-End Personnel-Flow Matrix.

    Held together as a record rather than a raw tuple so the printer, the tests
    and any future reader all see the same field names -- and a column added to
    §13 is added here rather than counted into a position index.
    """

    seq: int
    drug: str
    component: str
    process: str
    room_from: str
    room_to: str
    people_codes: tuple[str, ...]


def _legend(doc: Document) -> None:
    heading(doc, "Legend", level=1)
    note(
        doc,
        "Room boxes are coloured by cleanroom grade and labelled with the Room_ID the Room "
        "Register uses. Corridors are the pale bands between the room rows; the dashed boxes "
        "along the top and bottom are the site context strip and the utility row. Routing is "
        "orthogonal, and where two conventions would run along one corridor centre they are "
        "drawn half a metre apart.",
    )
    built = table(doc, ("Flow", "What it shows"))
    for kind in (MATERIAL, PERSONNEL, WASTE):
        row(built, (kind, _CAPTIONS[kind]))


def _flow(
    plan: PlanningModel, doc: Document, kind: str, *, available: tuple[Length, Length]
) -> None:
    diagram = diagram_of(f"{kind} flow", flow_svg(plan, kind))
    place_diagram(
        doc,
        plan,
        f"{kind} flow",
        diagram,
        available=available,
        caption=_CAPTIONS[kind],
    )


def _waste_notes(plan: PlanningModel) -> tuple[Note, ...]:
    """§23 -- the waste route is derived, and says so; or it is absent, and says that.

    Recorded against the facility rather than a room, because it is a statement
    about the layout as a whole: either the utility row carries a treatment
    element every room can reach, or it carries none and no room can.
    """
    treatment = [
        element.name
        for element in plan.facility.site
        if any(word in element.name.casefold() for word in ("waste", "etp", "effluent"))
    ]
    if treatment:
        return (
            Note(
                GAP,
                "Waste flow",
                f"No input to this package states a waste route. Each equipment-bearing room's "
                f"egress is derived to {treatment[0]} in the utility row, as the shortest "
                f"orthogonal path out of the room and across to that element.",
            ),
        )
    return (
        Note(
            GAP,
            "Waste flow",
            "The utility row names no effluent-treatment or waste element, so no waste route "
            "is drawn. A destination is not invented; the design team must site one.",
        ),
    )


# ---------------------------------------------------------------- §21m / §13d


def _staffing(plan: PlanningModel, doc: Document) -> None:
    """§21m -- the working-calendar constants and the sizing formula in one place."""
    heading(doc, "Personnel staffing & skill-requirement model")
    staffing = plan.tables.staffing
    paragraph(
        doc,
        "The workforce is sized to operate the facility for the required shifts across the "
        "plant working calendar, net of Indian holidays and leave, reusing the capacity-basis "
        "operating calendar so headcount reconciles with throughput.",
    )
    paragraph(
        doc,
        f"Method: persons = ceil((persons/shift x shifts x {staffing.working_days} working days) "
        f"/ {staffing.net_available_days} net available days), floored at enough live staff to "
        "man all shifts simultaneously. Each type carries a Personnel Code.",
    )
    built = table(doc, ("Parameter", "Value", "Basis"))
    leave = (
        staffing.public_holidays + staffing.earned_leave
        + staffing.casual_leave + staffing.sick_leave
    )
    leave_line = f"{staffing.casual_leave} d / {staffing.sick_leave} d"
    net_basis = (
        f"{staffing.working_days} - {leave} leave - {staffing.absenteeism_pct}% absentee"
    )
    rows = (
        ("Plant working days / year", str(staffing.working_days), "Shared operating calendar"),
        ("Shifts / day (aseptic & utility)", str(staffing.shifts_per_day), "24x7 process areas"),
        ("Operating hours / shift", str(staffing.hours_per_shift), "Shared calendar"),
        ("Days / week", str(staffing.days_per_week), "Shared calendar"),
        ("India public holidays / year", str(staffing.public_holidays), "Indian concept set"),
        ("Earned/privilege leave", f"{staffing.earned_leave} d", "Indian statutory norm"),
        ("Casual leave / Sick leave", leave_line, "Indian concept norm"),
        ("Absenteeism allowance", f"{staffing.absenteeism_pct}%", "Concept planning allowance"),
        ("Net available days / employee", f"~ {staffing.net_available_days} d", net_basis),
        ("Relief / coverage factor", "position-days / net available", "Computed per role"),
    )
    for entry in rows:
        row(built, entry)


def _roster(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "Concept personnel roster")
    built = table(
        doc,
        (
            "Personnel Type", "Skill Set / Qualification", "Area/Grade",
            "Shifts", "Per Shift", "Total", "Code",
        ),
    )
    total = 0
    for entry in plan.tables.roster:
        row(
            built,
            (
                entry.role,
                entry.qualification,
                entry.area,
                str(entry.shifts),
                str(entry.per_shift),
                str(entry.total),
                entry.code,
            ),
        )
        total += entry.total
    note(
        doc,
        f"Concept total facility headcount ~ {total} persons across all roles and shifts "
        "(indicative; confirm with the design/operations team).",
    )


def _personnel_matrix(plan: PlanningModel, doc: Document) -> None:
    heading(doc, "End-to-End Personnel-Flow Matrix")
    paragraph(
        doc,
        "Every person-movement step in process sequence, from room to room, with the "
        "personnel codes staffing the destination room. Room-From is the preceding operation "
        "room or, at a grade boundary, the intervening change room.",
    )
    built = table(
        doc,
        (
            "Seq", "Drug", "Component", "Manufacturing Process",
            "Room From", "Room To", "People Codes",
        ),
    )
    for entry in personnel_flow_rows(plan):
        row(
            built,
            (
                str(entry.seq),
                entry.drug,
                entry.component,
                entry.process,
                entry.room_from,
                entry.room_to,
                ", ".join(entry.people_codes),
            ),
        )


def personnel_flow_rows(plan: PlanningModel) -> tuple[FlowRow, ...]:
    """Walk every drug's operations in process-sequence order, one row per step.

    Room-From is the previous op's room (or a gowning-room intermediate on a
    grade boundary); Room-To is the current op's room. People Codes come from
    :attr:`PlanningTables.personnel_role_rules` -- the operation text is
    matched against the keyword list, first hit wins, and the sentinel
    ``operator_by_grade`` is expanded to the grade-appropriate operator. Common
    supports (material handler, supervisor, housekeeping) are added last.
    """
    room_by_sid = _rooms_by_sid(plan)
    plan_by_id = {room.room_id: room for room in plan.rooms}
    gown_by_border = _gown_by_border(plan)
    entry_label = plan.tables.personnel_entry_label

    result: list[FlowRow] = []
    for product in plan.products:
        previous: RoomPlan | None = None
        for seq, record in enumerate(product.operations, start=1):
            placement = room_by_sid.get(record.sid)
            if placement is None:
                continue
            current = plan_by_id[placement]
            if previous is None:
                room_from = entry_label
            elif previous.zone_class is not current.zone_class:
                gown = gown_by_border.get(
                    (previous.zone_class, current.zone_class)
                ) or gown_by_border.get(
                    (current.zone_class, previous.zone_class)
                )
                room_from = f"{previous.room_id} -> {gown}" if gown else previous.room_id
            else:
                room_from = previous.room_id
            result.append(
                FlowRow(
                    seq=seq,
                    drug=product.name,
                    component=product.ingredient or product.name,
                    process=record.operation,
                    room_from=room_from,
                    room_to=current.room_id,
                    people_codes=_people_codes(plan, record.operation, current.zone_class),
                )
            )
            previous = current
    return tuple(result)


def _rooms_by_sid(plan: PlanningModel) -> dict[str, str]:
    return {
        record.sid: room.room_id
        for room in plan.rooms
        for record in room.room.records
    }


def _gown_by_border(plan: PlanningModel) -> dict[tuple[ZoneClass, ZoneClass], str]:
    """Which change-room the Room Register names between each pair of grades.

    A gowning room's grade is the higher of the two it opens onto -- Grade C
    gowning is Grade C -- and its name announces the fact. The lookup is keyed
    by the *ordered* border because the same physical room bridges both
    directions, and both flow-matrix directions want to find it.
    """
    gown_rooms = [
        room for room in plan.rooms
        if any(w in room.room.name.casefold() for w in ("gown", "airlock", "change"))
    ]
    from itertools import pairwise  # noqa: PLC0415

    result: dict[tuple[ZoneClass, ZoneClass], str] = {}
    grades = sorted({room.zone_class for room in plan.rooms}, key=int)
    for lower, higher in pairwise(grades):
        for gown in gown_rooms:
            if gown.zone_class is higher:
                result.setdefault((lower, higher), gown.room_id)
                result.setdefault((higher, lower), gown.room_id)
                break
    return result


def _people_codes(
    plan: PlanningModel, operation: str, zone_class: ZoneClass
) -> tuple[str, ...]:
    """The personnel codes staffing the destination room for this operation."""
    folded = operation.casefold()
    codes: list[str] = []
    for keywords, template in plan.tables.personnel_role_rules:
        if any(word in folded for word in keywords):
            for code in template:
                if code == "operator_by_grade":
                    codes.append(_operator_for(zone_class))
                else:
                    codes.append(code)
            break
    if not codes:
        codes.append(_operator_for(zone_class))
    for common in plan.tables.personnel_common_codes:
        if common not in codes:
            codes.append(common)
    return tuple(codes)


def _operator_for(zone_class: ZoneClass) -> str:
    """§21m -- Grade A/B rooms take the aseptic operator; everything else Grade C/D."""
    return "P-OPR-A" if zone_class >= ZoneClass.GRADE_B else "P-OPR-C"
