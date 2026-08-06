"""Step 6 §20 and §21h/§21i -- the concept CAPEX build-up and the schedule envelope.

An order-of-magnitude business case, and the arithmetic behind it stated line by
line. §22 gates two things about this module and both are equalities rather than
opinions: the line items must sum exactly to the Total Installed Cost, and the
phase start/finish envelope must yield the overall duration the report states.
Neither can be satisfied by a number typed into a document.

**Where the building rate is applied.** §21h prices cleanroom building and
fit-out per square metre by grade. A room's own area takes its own grade's rate.
The rest of the programmed area -- corridors, the partition allowance, the
technical-space allowance -- has no grade, so it takes the unclassified rate:
those categories are the circulation and plant that serve the rooms, and pricing
them at a cleanroom rate would charge Grade B money for a plant room.

**Site development sits outside the percentage bases.** §21h prices it per square
metre of external area, and §20.1's percentages are stated against specific bases
-- "of building & fit-out", "of (building+equipment+HVAC+utilities+electrical)" --
that do not name it. So it is its own line, added before contingency and excluded
from the bases the section defines. Reading it into those bases would inflate five
line items on the strength of a yard.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.model.enums import ZoneClass
from pharma_layout.plan.constants import Phase
from pharma_layout.plan.model import PlanningModel
from pharma_layout.plan.tables import PlanningTables

__all__ = ["CostLine", "CostModel", "ScheduleModel", "build_costs", "build_schedule"]

_ZERO: Final = Decimal(0)


@dataclass(frozen=True, slots=True)
class CostLine:
    """One line of the build-up, and the basis that produced it."""

    name: str
    amount: Decimal
    basis: str


@dataclass(frozen=True, slots=True)
class CostModel:
    """§20.1 -- the concept CAPEX, every line traceable to a §21h rate."""

    lines: tuple[CostLine, ...]
    total: Decimal
    currency: str
    #: Building and fit-out broken out by grade, for the reader who wants to see
    #: which classification is carrying the cost.
    by_grade: tuple[tuple[ZoneClass, Decimal, Decimal], ...]
    unpriced: int

    @property
    def sums(self) -> bool:
        """§22 -- whether the lines add to the stated total, exactly."""
        return sum((line.amount for line in self.lines), _ZERO) == self.total


@dataclass(frozen=True, slots=True)
class ScheduleModel:
    """§21i -- the phased template, and the envelope it closes to."""

    phases: tuple[Phase, ...]
    first_week: int
    last_week: int

    @property
    def duration_weeks(self) -> int:
        """§22 -- the overall duration, computed from the envelope, never stated."""
        return self.last_week - self.first_week + 1

    @property
    def critical_path(self) -> tuple[Phase, ...]:
        """The phases that touch the last week, in start order."""
        return tuple(p for p in self.phases if p.finish_week == self.last_week)


def build_schedule(plan: PlanningModel) -> ScheduleModel:
    phases = plan.tables.schedule
    return ScheduleModel(
        phases=phases,
        first_week=min(p.start_week for p in phases),
        last_week=max(p.finish_week for p in phases),
    )


def build_costs(plan: PlanningModel) -> CostModel:
    """§20.1 -- the build-up, in the order the section lists it."""
    tables = plan.tables
    equipment = plan.equipment_cost_total
    by_grade = _building_by_grade(plan)
    graded = sum((amount for _, _, amount in by_grade), _ZERO)
    ungraded_area = _ungraded_area(plan)
    ungraded_rate = tables.building_rate(ZoneClass.UNCLASSIFIED_CNC)
    building = graded + ungraded_area * ungraded_rate

    hvac = building * tables.cost_fraction("hvac_fraction_of_building")
    utilities = building * tables.cost_fraction("process_utilities_fraction_of_building")
    electrical = building * tables.cost_fraction("electrical_bms_fraction_of_building")

    base = equipment + building + hvac + utilities + electrical
    engineering = base * tables.cost_fraction("engineering_pm_fraction")
    validation = (base + engineering) * tables.cost_fraction("commissioning_validation_fraction")

    site_area = plan.programme.site_development.value
    site = site_area * tables.site_development_rate

    before_contingency = base + engineering + validation + site
    contingency = before_contingency * tables.cost_fraction("contingency_fraction")

    lines = (
        CostLine("Process equipment", equipment, "Vendor List, price x quantity per placed item"),
        CostLine(
            "Cleanroom building & fit-out",
            building,
            f"each room's area at its own grade rate; {_area(ungraded_area)} m2 of corridor, "
            f"partition and technical allowance at the unclassified rate",
        ),
        CostLine("HVAC systems", hvac, _pct(tables, "hvac_fraction_of_building", "building")),
        CostLine(
            "Process utilities (WFI/PW/steam/CA/N2)",
            utilities,
            _pct(tables, "process_utilities_fraction_of_building", "building"),
        ),
        CostLine(
            "Electrical, BMS/EMS & automation",
            electrical,
            _pct(tables, "electrical_bms_fraction_of_building", "building"),
        ),
        CostLine(
            "Engineering, procurement & project management",
            engineering,
            _pct(tables, "engineering_pm_fraction", "equipment + building + HVAC + utilities "
                 "+ electrical"),
        ),
        CostLine(
            "Commissioning, qualification & validation",
            validation,
            _pct(tables, "commissioning_validation_fraction", "that subtotal plus engineering"),
        ),
        CostLine(
            "Site development (external area)",
            site,
            f"{_area(site_area)} m2 of site development area at the fixed external rate",
        ),
        CostLine(
            "Contingency",
            contingency,
            _pct(tables, "contingency_fraction", "the total before contingency"),
        ),
    )
    return CostModel(
        lines=lines,
        total=sum((line.amount for line in lines), _ZERO),
        currency=tables.currency,
        by_grade=by_grade,
        unpriced=len(plan.unpriced_records),
    )


def _building_by_grade(plan: PlanningModel) -> tuple[tuple[ZoneClass, Decimal, Decimal], ...]:
    """Room area and its cost, per grade, cleanest first."""
    areas: dict[ZoneClass, Decimal] = {}
    for room in plan.rooms:
        areas[room.zone_class] = areas.get(room.zone_class, _ZERO) + room.area
    return tuple(
        (zone_class, areas[zone_class], areas[zone_class] * plan.tables.building_rate(zone_class))
        for zone_class in sorted(areas, reverse=True)
    )


def _ungraded_area(plan: PlanningModel) -> Decimal:
    """Programmed area that is not a room, and therefore has no grade.

    The Building Gross Area less the rooms: circulation, the partition
    allowance and the technical-space allowance. Taken as a difference rather
    than re-summed from the programme's own categories, so a category added to
    §17a later is priced rather than silently dropped.
    """
    rooms = sum((room.area for room in plan.rooms), _ZERO)
    return max(plan.programme.building_gross.value - rooms, _ZERO)


def _pct(tables: PlanningTables, key: str, base: str) -> str:
    return f"{tables.cost_fraction(key) * 100}% of {base}"


def _area(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))
