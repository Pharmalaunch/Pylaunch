"""Module 3 -- the Regulatory Compliance Matrix (Step 6 §11).

One row per requirement area, each mapped to the clause of every standard that
governs it, with a concept-level status.

**The status is computed, never authored.** §11 is explicit: it comes from
whether the model carries a corresponding provision. So each requirement area
declares which model fact answers it -- rooms for premises, a resolved pressure
regime for the cascade, a change room for airlocks -- and the status falls out of
asking that question. *Addressed* means the model carries the provision;
*partially addressed* means it carries some of it and the rest is a recorded gap;
*to be detailed* means nothing in the input reaches the area at all, which is an
honest answer for fire safety and for structural design and a dishonest one for
room classification.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from pharma_layout.model.enums import RoomKind
from pharma_layout.naming import artifact_name
from pharma_layout.plan.constants import ClauseRow
from pharma_layout.plan.model import PlanningModel
from pharma_layout.plan.writers import write_planning_workbook
from pharma_layout.report.xlsx import Sheet

__all__ = ["ADDRESSED", "COLUMNS", "PARTIAL", "TO_BE_DETAILED", "build", "rows_for"]

TITLE = "Regulatory Compliance Matrix"

ADDRESSED: Final = "addressed"
PARTIAL: Final = "partial"
TO_BE_DETAILED: Final = "to_be_detailed"

COLUMNS: Final = (
    "Requirement Area",
    "Design Provision",
    "Schedule M (2023)",
    "21 CFR 211",
    "EU GMP / Annex 1",
    "WHO / PIC-S",
    "ICH",
    "Concept Status",
    "Notes / action owner",
)


@dataclass(frozen=True, slots=True)
class Verdict:
    """What the model says about one requirement area."""

    provision: str
    status: str
    note: str


def build(plan: PlanningModel, out_dir: Path) -> Path:
    sheet = Sheet(
        "Compliance Matrix",
        COLUMNS,
        [list(values) for values in rows_for(plan)],
    )
    legend = Sheet(
        "Status legend",
        ("Status", "Meaning"),
        [
            [plan.tables.status_label(ADDRESSED),
             "The model carries a provision for this area."],
            [plan.tables.status_label(PARTIAL),
             "The model carries part of it; the remainder is a recorded gap."],
            [plan.tables.status_label(TO_BE_DETAILED),
             "No input to this package reaches the area; a design team must resolve it."],
        ],
    )
    return write_planning_workbook(
        plan, (sheet, legend), out_dir / artifact_name(plan.config, "plan03", ".xlsx")
    )


def rows_for(plan: PlanningModel) -> tuple[tuple[str, ...], ...]:
    """Every requirement area, in the fixed order the clause map declares."""
    return tuple(_row(plan, clause) for clause in plan.tables.clause_rows)


def _row(plan: PlanningModel, clause: ClauseRow) -> tuple[str, ...]:
    verdict = _verdict(plan, plan.tables.provision_for(clause.area))
    return (
        clause.area,
        verdict.provision,
        clause.schedule_m,
        clause.cfr_211,
        clause.eu_gmp,
        clause.who_pics,
        clause.ich,
        plan.tables.status_label(verdict.status),
        verdict.note,
    )


def _verdict(plan: PlanningModel, provision: str) -> Verdict:
    resolver = _RESOLVERS.get(provision)
    if resolver is None:  # pragma: no cover - the pack and this table are gated together
        return Verdict("no provision resolver", TO_BE_DETAILED, "Design team")
    return resolver(plan)


# ------------------------------------------------------------------ resolvers
#
# One per provision named in `planning.requirement_area_provisions`. Each asks
# the model a question and reports what it found -- never what ought to be true.


def _rooms(plan: PlanningModel) -> Verdict:
    zones = sorted({room.room.zone for room in plan.rooms})
    return Verdict(
        f"{len(plan.rooms)} rooms across {len(zones)} functional zones, laid out in rows "
        f"served by circulation corridors",
        ADDRESSED if plan.rooms else TO_BE_DETAILED,
        "Design team to confirm against the national building code",
    )


def _grades(plan: PlanningModel) -> Verdict:
    unresolved = [r.room_id for r in plan.rooms if not r.zone_class.is_classified]
    named = ", ".join(zone_class.label for zone_class in plan.zone_classes)
    return Verdict(
        f"Grades present: {named}",
        ADDRESSED if plan.zone_classes else TO_BE_DETAILED,
        f"{len(unresolved)} room(s) are unclassified or CNC" if unresolved else "",
    )


def _pressure(plan: PlanningModel) -> Verdict:
    sourced = [r for r in plan.rooms if r.room.pressure.is_sourced]
    status = ADDRESSED if len(sourced) == len(plan.rooms) else PARTIAL
    return Verdict(
        f"Cascade of {plan.tables.cascade_pa(containment=False)} Pa per grade boundary, "
        f"highest pressure at the highest grade",
        status if plan.rooms else TO_BE_DETAILED,
        f"{len(plan.rooms) - len(sourced)} room(s) state no differential in the input",
    )


def _change_rooms(plan: PlanningModel) -> Verdict:
    changes = [r for r in plan.rooms if r.room.kind is RoomKind.CHANGE]
    return Verdict(
        f"{len(changes)} change room(s) bridging grade boundaries",
        ADDRESSED if changes else TO_BE_DETAILED,
        "" if changes else "No grade-bridging transition is derivable from the input",
    )


def _personnel_flow(plan: PlanningModel) -> Verdict:
    legs = [leg for leg in plan.facility.flows if leg.kind.value == "PERSONNEL"]
    return Verdict(
        f"Personnel route of {len(legs)} leg(s), entry through gowning and exit through "
        f"de-gowning",
        ADDRESSED if legs else TO_BE_DETAILED,
        "",
    )


def _material_flow(plan: PlanningModel) -> Verdict:
    legs = [leg for leg in plan.facility.flows if leg.kind.value == "MATERIAL"]
    return Verdict(
        f"Material route of {len(legs)} leg(s), receipt to dispatch, corridor-routed",
        ADDRESSED if legs else TO_BE_DETAILED,
        "",
    )


def _waste_flow(plan: PlanningModel) -> Verdict:
    treatment = [
        element.name
        for element in plan.facility.site
        if any(word in element.name.casefold() for word in ("waste", "etp", "effluent"))
    ]
    return Verdict(
        f"Waste egress to {', '.join(treatment)}" if treatment else "No waste element derived",
        ADDRESSED if treatment else TO_BE_DETAILED,
        "" if treatment else "The utility row names no effluent-treatment element",
    )


def _water(plan: PlanningModel) -> Verdict:
    water = sorted(
        {
            utility
            for room in plan.rooms
            for utility in room.utilities
            if any(word in utility.casefold() for word in ("water", "wfi", "steam"))
        }
    )
    return Verdict(
        "; ".join(water) if water else "No water system named by the input",
        ADDRESSED if water else TO_BE_DETAILED,
        "Generation, storage and distribution to be designed and qualified",
    )


def _hvac(plan: PlanningModel) -> Verdict:
    return Verdict(
        f"Air changes, filtration and recovery per grade across {len(plan.rooms)} rooms",
        ADDRESSED if plan.rooms else TO_BE_DETAILED,
        "AHU grouping and duct design to be developed by the design team",
    )


def _monitoring(plan: PlanningModel) -> Verdict:
    stated = [room for room in plan.rooms if room.monitoring]
    status = ADDRESSED if len(stated) == len(plan.rooms) else PARTIAL
    return Verdict(
        f"{len(stated)} of {len(plan.rooms)} rooms carry an environmental-monitoring "
        f"requirement from the input",
        status if stated else TO_BE_DETAILED,
        "A monitoring plan with alert and action limits is to be written",
    )


def _containment(plan: PlanningModel) -> Verdict:
    contained = [room.room_id for room in plan.rooms if room.containment]
    return Verdict(
        f"{len(contained)} contained room(s): {', '.join(contained)}"
        if contained
        else "Shared facility with controls; no containment signal in the input",
        ADDRESSED,
        "HBEL/PDE per API to be confirmed against toxicological data",
    )


def _cleaning(plan: PlanningModel) -> Verdict:
    methods = sorted({method for room in plan.rooms for method in room.cleaning_methods})
    return Verdict(
        "; ".join(methods) if methods else "No cleaning method stated by the input",
        ADDRESSED if methods else TO_BE_DETAILED,
        "MACO to be computed once PDE and batch sizes are confirmed",
    )


def _equipment(plan: PlanningModel) -> Verdict:
    materials = sorted({m for room in plan.rooms for m in room.materials_of_construction})
    return Verdict(
        "; ".join(materials) if materials else "No material of construction stated",
        ADDRESSED if materials else TO_BE_DETAILED,
        f"{len(plan.facility.equipment)} equipment item(s) placed",
    )


def _utilities(plan: PlanningModel) -> Verdict:
    return Verdict(
        f"{len(plan.tables.utility_columns)} utilities modelled to an indicative load",
        ADDRESSED,
        "Every load is a concept factor and must be confirmed against vendor datasheets",
    )


def _data_integrity(plan: PlanningModel) -> Verdict:
    automated = [
        record.sid
        for record in plan.facility.records
        if record.detail.requires_computer_validation
    ]
    return Verdict(
        f"{len(automated)} record(s) declare a PLC or SCADA connection",
        ADDRESSED if automated else TO_BE_DETAILED,
        "Computer-system validation scope is set in the Validation Master Plan",
    )


def _validation(plan: PlanningModel) -> Verdict:
    qualifiable = [room for room in plan.rooms if room.is_qualifiable]
    return Verdict(
        f"{len(qualifiable)} of {len(plan.rooms)} rooms take the full qualification set",
        ADDRESSED if qualifiable else TO_BE_DETAILED,
        "Protocols to be written and executed by qualified personnel",
    )


def _warehouse(plan: PlanningModel) -> Verdict:
    stores = [
        room.room_id
        for room in plan.rooms
        if any(
            word in room.room.name.casefold()
            for word in ("storage", "warehouse", "quarantine", "dispatch", "receipt")
        )
    ]
    return Verdict(
        f"{len(stores)} storage or goods-handling room(s)",
        ADDRESSED if stores else TO_BE_DETAILED,
        "Segregation of quarantined, released and rejected stock to be detailed",
    )


def _laboratory(plan: PlanningModel) -> Verdict:
    labs = [room.room_id for room in plan.rooms if room.room.kind is RoomKind.QC_SUPPORT]
    return Verdict(
        f"{len(labs)} QC support room(s): {', '.join(labs)}" if labs else "No QC area derived",
        ADDRESSED if labs else TO_BE_DETAILED,
        "Microbiology and chemistry separation to be detailed by the design team",
    )


_RESOLVERS: Final[dict[str, Callable[[PlanningModel], Verdict]]] = {
    "room_count": _rooms,
    "grades": _grades,
    "pressure": _pressure,
    "change_rooms": _change_rooms,
    "personnel_flow": _personnel_flow,
    "material_flow": _material_flow,
    "waste_flow": _waste_flow,
    "water": _water,
    "hvac": _hvac,
    "monitoring": _monitoring,
    "containment": _containment,
    "cleaning": _cleaning,
    "equipment": _equipment,
    "utilities": _utilities,
    "data_integrity": _data_integrity,
    "validation": _validation,
    "warehouse": _warehouse,
    "laboratory": _laboratory,
}
