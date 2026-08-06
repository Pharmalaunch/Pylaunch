"""Step 6 §17 and §21g -- the indicative utility demand model.

Nine utilities, and two quite different ways of arriving at a number.

**Six come from the machine.** §21g tabulates electrical, compressed air,
purified water, WFI, clean steam and nitrogen per equipment-category class. A
row's load is the factor times its quantity, scaled by the capacity band the
Vendor List's rated throughput puts it in -- read from the rate and unit columns
the lookup recorded, never recovered from the prose of the capacity display,
which three separate readings got wrong in three different ways.

One row per *machine*, not per Equipment Register row. The register lists a
shared machine once per drug, and powering it twice would put a filling line's
demand into the facility total two ways for one line.

**Three come from the room.** §21g says so explicitly: chilled water, HVAC
cooling and exhaust are derived from the HVAC concept per room, not from a
category factor. They are therefore blank on an equipment row -- not zero, which
would read as a machine that draws none -- and computed once per room from its
area and the air changes its grade demands.

That split is the reason the roll-up is worth gating. A per-room figure has to
equal the sum of its equipment rows *plus* its own three, and the facility total
has to equal the sum of the rooms under the fixed 0.8 diversity factor. Both are
checkable arithmetic rather than a stated number, and §22 checks them.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.model.enums import ZoneClass
from pharma_layout.model.throughput import is_comparable
from pharma_layout.plan.constants import Band, UtilityColumn
from pharma_layout.plan.model import (
    GAP,
    Machine,
    Note,
    PlanningModel,
    RoomPlan,
    parse_quantity,
)

__all__ = [
    "EquipmentLoad",
    "LoadModel",
    "RoomLoad",
    "build_loads",
]

#: Seconds in an hour, for turning a unidirectional airflow velocity into the
#: volume it moves. Named rather than written into the expression, because a
#: bare 3600 beside a square-metre area reads as a coincidence.
_SECONDS_PER_HOUR: Final = Decimal(3600)
_PERCENT: Final = Decimal(100)


@dataclass(frozen=True, slots=True)
class EquipmentLoad:
    """One equipment record's indicative demand, before any roll-up."""

    room_id: str
    zone: str
    equipment: str
    category: str
    qty: int
    utility_class: str
    band: Band
    #: One entry per machine-driven column, in the §17 column order. The three
    #: room-derived columns are absent here by design.
    loads: tuple[tuple[str, Decimal], ...]

    def load(self, column_id: str) -> Decimal | None:
        """This row's demand for one utility, or ``None`` where the room owns it."""
        return next((value for name, value in self.loads if name == column_id), None)


@dataclass(frozen=True, slots=True)
class RoomLoad:
    """One room's demand: its machines' six, plus the three the room itself draws."""

    room_id: str
    zone: str
    zone_class: ZoneClass
    area: Decimal
    supply_volume: Decimal
    loads: tuple[tuple[str, Decimal], ...]

    def load(self, column_id: str) -> Decimal:
        return next((value for name, value in self.loads if name == column_id), Decimal(0))


@dataclass(frozen=True, slots=True)
class LoadModel:
    """§17 -- every row, every roll-up, and the diversity applied once."""

    columns: tuple[UtilityColumn, ...]
    machine_columns: tuple[str, ...]
    room_columns: tuple[str, ...]
    rows: tuple[EquipmentLoad, ...]
    rooms: tuple[RoomLoad, ...]
    diversity: Decimal
    notes: tuple[Note, ...]

    @property
    def undiversified(self) -> tuple[tuple[str, Decimal], ...]:
        """The straight sum over every room, before the diversity factor."""
        return tuple(
            (column.id, sum((room.load(column.id) for room in self.rooms), Decimal(0)))
            for column in self.columns
        )

    @property
    def facility_total(self) -> tuple[tuple[str, Decimal], ...]:
        """§21g -- the same sums with the fixed facility diversity applied."""
        return tuple((name, value * self.diversity) for name, value in self.undiversified)

    def by_zone(self) -> tuple[tuple[str, tuple[tuple[str, Decimal], ...]], ...]:
        """Per functional zone, zones in name order."""
        zones = sorted({room.zone for room in self.rooms})
        return tuple(
            (
                zone,
                tuple(
                    (
                        column.id,
                        sum(
                            (r.load(column.id) for r in self.rooms if r.zone == zone),
                            Decimal(0),
                        ),
                    )
                    for column in self.columns
                ),
            )
            for zone in zones
        )


def build_loads(plan: PlanningModel) -> LoadModel:
    """Apply §21g to every placed equipment item, then roll up."""
    tables = plan.tables
    columns = tables.utility_columns
    machine_columns = _machine_columns(plan, columns)
    room_columns = tuple(c.id for c in columns if c.id not in machine_columns)

    notes: list[Note] = []
    by_room = {room.room_id: room for room in plan.rooms}

    rows = tuple(
        _equipment_load(
            machine,
            by_room[machine.room_id],
            plan=plan,
            machine_columns=machine_columns,
            notes=notes,
        )
        for machine in plan.machines
        if machine.room_id in by_room
    )
    rooms = tuple(
        _room_load(
            room,
            rows,
            plan=plan,
            machine_columns=machine_columns,
            room_columns=room_columns,
        )
        for room in plan.rooms
    )

    return LoadModel(
        columns=columns,
        machine_columns=machine_columns,
        room_columns=room_columns,
        rows=rows,
        rooms=rooms,
        diversity=tables.diversity,
        notes=tuple(sorted(set(notes), key=lambda n: n.sort_key)),
    )


def _machine_columns(plan: PlanningModel, columns: Sequence[UtilityColumn]) -> tuple[str, ...]:
    """Which columns §21g gives a per-category factor for.

    Read off the factor table rather than listed a second time here: a column
    the table has a figure for is machine-driven, and one it does not is a
    column §21g derives from the room. Two lists would be two answers.
    """
    factors = plan.config.mapping("planning.utility_factors")
    stated = {str(key) for row in factors.values() for key in row}
    return tuple(column.id for column in columns if column.id in stated)


def _equipment_load(
    machine: Machine,
    room: RoomPlan,
    *,
    plan: PlanningModel,
    machine_columns: Sequence[str],
    notes: list[Note],
) -> EquipmentLoad:
    tables = plan.tables
    utility_class = tables.utility_class(machine.category, machine.name)
    if utility_class == plan.config.text("planning.utility_default_class"):
        notes.append(
            Note(
                GAP,
                machine.sid,
                f"No §21g equipment-category class matched {machine.category!r}, so the support "
                "row was applied. The load shown is the table's smallest and is likely to "
                "understate this machine.",
            )
        )

    band = tables.capacity_band(_utilisation(machine, plan))
    loads = tuple(
        (
            column,
            tables.utility_factor(utility_class, column) * Decimal(machine.qty) * band.factor,
        )
        for column in machine_columns
    )
    return EquipmentLoad(
        room_id=room.room_id,
        zone=room.room.zone,
        equipment=machine.name,
        category=machine.category,
        qty=machine.qty,
        utility_class=utility_class,
        band=band,
        loads=loads,
    )


def _utilisation(machine: Machine, plan: PlanningModel) -> Decimal | None:
    """How hard this machine is driven, as a percentage of its rating.

    Demand over capacity, both per day, on the same basis Stage 5 sized the
    count from -- the operating day and the OEE the run was given, and the
    demand of *every* drug the machine serves, which is what a shared machine
    actually carries. The rate has to be stated in a unit that counts what the
    demand counts, which is Step 3 §8.5 and is a lookup over the recorded unit
    rather than a reading of the capacity prose. Anything missing returns
    ``None``, which takes §21g's nominal band: a machine with no comparable
    rating is a machine there is no evidence to scale.
    """
    if not is_comparable(machine.detail.throughput_unit, plan.config):
        return None
    rated = parse_quantity(machine.detail.rated_throughput)
    demand = sum(
        (value for record in machine.records
         if (value := parse_quantity(record.detail.daily_production)) is not None),
        Decimal(0),
    )
    if rated is None or rated <= 0 or demand <= 0 or machine.qty <= 0:
        return None
    parameters = plan.parameters
    capacity = (
        rated
        * Decimal(parameters.operating_hours)
        * parameters.oee
        * Decimal(machine.qty)
    )
    if capacity <= 0:
        return None
    return demand / capacity * _PERCENT


def _room_load(
    room: RoomPlan,
    rows: Iterable[EquipmentLoad],
    *,
    plan: PlanningModel,
    machine_columns: Sequence[str],
    room_columns: Sequence[str],
) -> RoomLoad:
    tables = plan.tables
    mine = [row for row in rows if row.room_id == room.room_id]
    supply = _supply_volume(room, plan)

    cooling = room.area * tables.cooling_per_sqm
    derived = {
        "hvac_cooling_kw": cooling,
        "chilled_water_kw": cooling * tables.chilled_per_cooling,
        "exhaust_nm3h": supply * tables.exhaust_fraction,
    }

    loads: list[tuple[str, Decimal]] = [
        (column, sum((row.load(column) or Decimal(0) for row in mine), Decimal(0)))
        for column in machine_columns
    ]
    loads.extend((column, derived.get(column, Decimal(0))) for column in room_columns)

    return RoomLoad(
        room_id=room.room_id,
        zone=room.room.zone,
        zone_class=room.zone_class,
        area=room.area,
        supply_volume=supply,
        loads=tuple(loads),
    )


def _supply_volume(room: RoomPlan, plan: PlanningModel) -> Decimal:
    """The air a room is supplied with, in cubic metres per hour.

    Area times the concept height gives the volume; the grade's design air
    changes give how often it is replaced. Grade A has no air-change figure
    because §21a rates it by velocity instead, so its volume is the 0.45 m/s
    unidirectional flow across the same floor area -- the quantity the velocity
    is a statement about.
    """
    tables = plan.tables
    if room.air.design_ach > 0:
        return room.area * tables.room_height * Decimal(room.air.design_ach)
    return room.area * tables.grade_a_velocity * _SECONDS_PER_HOUR
