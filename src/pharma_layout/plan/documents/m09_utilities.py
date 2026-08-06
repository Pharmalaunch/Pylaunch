"""Module 9 -- the Utility Requirement & Load Matrix (Step 6 §17).

Four worksheets: one row per equipment record, then roll-ups per room, per
functional zone and to a facility total under the fixed diversity factor. The
arithmetic is :mod:`pharma_layout.plan.loads`'s; this module chooses the sheets
and states, on every one of them, that the figures are indicative.

**A blank is not a zero.** The three room-derived columns are blank on an
equipment row because the machine does not draw them -- the room does. Writing
zero there would say the opposite, and a reader summing the column would get the
right total for the wrong reason.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Final

from pharma_layout.naming import artifact_name
from pharma_layout.plan.loads import LoadModel, build_loads
from pharma_layout.plan.model import PlanningModel
from pharma_layout.plan.writers import write_planning_workbook
from pharma_layout.report.xlsx import Sheet

__all__ = ["build"]

TITLE = "Utility Requirement & Load Matrix"

_2DP: Final = Decimal("0.01")
_INDICATIVE: Final = (
    "Indicative concept-level figures from fixed per-category load factors. Every load must "
    "be confirmed against the vendor datasheet for the selected model before procurement."
)


def build(plan: PlanningModel, out_dir: Path) -> Path:
    loads = build_loads(plan)
    enriched = plan.with_notes(loads.notes)
    sheets = (
        _equipment_sheet(enriched, loads),
        _room_sheet(enriched, loads),
        _zone_sheet(loads),
        _total_sheet(loads),
        _basis_sheet(enriched, loads),
    )
    return write_planning_workbook(
        enriched, sheets, out_dir / artifact_name(plan.config, "plan09", ".xlsx")
    )


def _headings(loads: LoadModel) -> tuple[str, ...]:
    return tuple(column.heading for column in loads.columns)


def _equipment_sheet(plan: PlanningModel, loads: LoadModel) -> Sheet:
    rows: list[list[object]] = []
    for entry in loads.rows:
        values: list[object] = [
            entry.room_id,
            entry.equipment,
            entry.category,
            entry.qty,
            plan.tables.utility_label(entry.utility_class),
            entry.band.label,
        ]
        values.extend(_cell(entry.load(column.id)) for column in loads.columns)
        rows.append(values)
    return Sheet(
        "Per equipment",
        ("Room_ID", "Equipment", "Category", "Qty", "Load class", "Capacity band",
         *_headings(loads)),
        rows,
    )


def _room_sheet(plan: PlanningModel, loads: LoadModel) -> Sheet:
    rows: list[list[object]] = []
    for room in loads.rooms:
        values: list[object] = [
            room.room_id,
            plan.plan_for(room.room_id).room.name,
            room.zone,
            room.zone_class.label,
            _round(room.area),
            _round(room.supply_volume),
        ]
        values.extend(_round(room.load(column.id)) for column in loads.columns)
        rows.append(values)
    return Sheet(
        "Per room",
        ("Room_ID", "Room Name", "Zone", "Grade", "Area (m2)", "Supply air (m3/h)",
         *_headings(loads)),
        rows,
    )


def _zone_sheet(loads: LoadModel) -> Sheet:
    rows: list[list[object]] = []
    for zone, totals in loads.by_zone():
        values: list[object] = [zone]
        values.extend(_round(value) for _, value in totals)
        rows.append(values)
    return Sheet("Per zone", ("Functional zone", *_headings(loads)), rows)


def _total_sheet(loads: LoadModel) -> Sheet:
    """The facility total, shown before and after the diversity factor.

    Both, deliberately. The undiversified sum is what the rooms add up to and
    is the figure §22 checks; the diversified one is what a services engineer
    sizes plant against. Printing only the second would make the check
    unreproducible from the document.
    """
    diversified = dict(loads.facility_total)
    rows = [
        [
            column.label,
            column.unit,
            _round(value),
            str(loads.diversity),
            _round(diversified[column_id]),
        ]
        for column, (column_id, value) in zip(loads.columns, loads.undiversified, strict=True)
    ]
    return Sheet(
        "Facility total",
        ("Utility", "Unit", "Sum of rooms", "Diversity", "Facility total"),
        rows,
    )


def _basis_sheet(plan: PlanningModel, loads: LoadModel) -> Sheet:
    """Where every number came from, so the matrix can be audited without the code."""
    rows: list[list[object]] = [
        ["Scope", _INDICATIVE],
        [
            "Machine-driven utilities",
            "per-category factor x quantity x capacity band: "
            + ", ".join(loads.machine_columns),
        ],
        [
            "Room-derived utilities",
            f"from the room's area and its grade's air changes, not from any machine: "
            f"{', '.join(loads.room_columns)}",
        ],
        [
            "Room volume",
            f"floor area x {plan.tables.room_height} m concept clear height; a Grade A room "
            f"takes the {plan.tables.grade_a_velocity} m/s unidirectional flow instead, "
            f"because its grade is rated by velocity and not by air changes",
        ],
        ["HVAC cooling", f"{plan.tables.cooling_per_sqm} kW per m2 of conditioned floor"],
        [
            "Chilled water",
            f"{plan.tables.chilled_per_cooling} kW per kW of room cooling",
        ],
        ["Exhaust", f"{plan.tables.exhaust_fraction} of the room's supply air volume"],
        ["Diversity", f"{loads.diversity}, applied once at the facility total"],
    ]
    rows.extend(_bands(loads))
    return Sheet("Basis", ("Item", "Basis"), rows)


def _bands(loads: LoadModel) -> list[list[object]]:
    counted: dict[str, int] = {}
    for entry in loads.rows:
        counted[entry.band.label] = counted.get(entry.band.label, 0) + 1
    return [
        [f"Capacity band: {label}", f"{count} equipment row(s)"]
        for label, count in sorted(counted.items())
    ]


def _cell(value: Decimal | None) -> object:
    """A machine load, or blank where the room owns the utility rather than the machine."""
    return None if value is None else _round(value)


def _round(value: Decimal) -> str:
    return str(value.quantize(_2DP))
