"""Module 8b -- the HVAC Equipment-Selection Matrix (Step 6 §16a).

The companion workbook to Module 8. The prose document sizes the air (grouping,
per-room airflow, cascade, recovery); this one names the equipment those numbers
buy. Three ranked options per line item per room, in one flat sheet, so a reader
comparing two rooms is comparing rows and not tabs.

**The item list per room comes from its HVAC spec, not its grade alone.** A
gowning airlock at Grade C reads at the AHU level as an airlock rather than a
Grade C room, and the equipment it needs -- chiller yes, HEPA yes,
dehumidifier no -- is different from the room next door. §21n keys the item
list to the HVAC spec, and the spec is a function of both the grade and the
room's role. That is the only branch this module carries.

**The options come from §21n's fixed catalog.** A concept package should not
change its bytes on which vendor answered a phone: the three ranks for each
HVAC item are declared once in the lookup pack and every room presents the
same three, so a Grade A cleanroom's AHU choice looks the same in Bengaluru as
in Bristol. The drug-vendor cache is deliberately not read here -- that cache
covers process equipment, not building services, and the two live in one
sheet only in the reader's memory.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from pharma_layout.naming import artifact_name
from pharma_layout.plan.model import PlanningModel
from pharma_layout.plan.writers import write_planning_workbook
from pharma_layout.report.xlsx import Sheet

__all__ = ["HvacOptionRow", "build", "option_rows"]

TITLE = "HVAC Equipment-Selection Matrix"

_SHEET = "HVAC Options"
_COLUMNS: tuple[str, ...] = (
    "Room number",
    "Required HVAC specification",
    "Equipment required",
    "Option number",
    "Model number",
    "Manufacturer",
    "Cost (INR)",
    "Rating",
)


@dataclass(frozen=True, slots=True)
class HvacOptionRow:
    """One row of the 8-column HVAC options matrix.

    Held as a record rather than a raw tuple so the writer, the tests and any
    future reader all see the field names -- a spec column re-ordered would
    otherwise be caught only by the eye.
    """

    room_id: str
    specification: str
    equipment: str
    rank: int
    model: str
    manufacturer: str
    cost_inr: Decimal
    rating: str


def build(plan: PlanningModel, out_dir: Path) -> Path:
    """Write the HVAC options workbook and return its path."""
    rows = tuple(_flatten(option_rows(plan)))
    sheet = Sheet(title=_SHEET, columns=_COLUMNS, rows=rows)
    return write_planning_workbook(
        plan, (sheet,), out_dir / artifact_name(plan.config, "plan08b", ".xlsx")
    )


def option_rows(plan: PlanningModel) -> tuple[HvacOptionRow, ...]:
    """Every (room, item, rank) permutation the HVAC catalog demands.

    Ordered by room first, then by the item order the pack declares, then by
    rank -- the same order the tests read, so two runs against the same model
    produce the same rows in the same positions.
    """
    result: list[HvacOptionRow] = []
    tables = plan.tables
    for room in plan.rooms:
        key, spec = tables.hvac_spec_for(room.zone_class, room.room.name)
        for item in tables.hvac_items_for(key):
            result.extend(
                HvacOptionRow(
                    room_id=room.room_id,
                    specification=spec,
                    equipment=item.required,
                    rank=option.rank,
                    model=option.model,
                    manufacturer=option.manufacturer,
                    cost_inr=option.cost_inr,
                    rating=option.rating,
                )
                for option in item.options
            )
    return tuple(result)


def _flatten(rows: Iterable[HvacOptionRow]) -> Iterable[list[object]]:
    for entry in rows:
        yield [
            entry.room_id,
            entry.specification,
            entry.equipment,
            entry.rank,
            entry.model,
            entry.manufacturer,
            int(entry.cost_inr),
            entry.rating,
        ]
