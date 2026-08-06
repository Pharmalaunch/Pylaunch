"""Step 6 §8 -- the canonical Planning Data Model.

One fixed input yields one fixed model yields twelve consistent documents. That
sentence is the whole design: every cross-document number -- a room count, an
area, a grade, a pressure, a cost line -- is read from here, so two documents
cannot disagree about the building, and the §22 consistency gate has one place to
check them against.

**The registers are not re-read; the model they were written from is.** §5a names
the four Step-5 outputs as inputs, and §3 says the downstream modules re-apply
§21's constants to the persisted fields rather than re-deriving the plant. This
build satisfies both by holding the model those registers are a projection of.
The Room Register *is* ``model.rooms`` serialised; re-deriving it from the same
workbook produces the same bytes, which the determinism sweep checks on every
commit. Parsing a spreadsheet the run just wrote would add a lossy round trip and
one more place for the two to drift.

**Nothing here is a document's own arithmetic.** The area programme is
:mod:`pharma_layout.programme`'s, the geometry is layout's, the vendor figures
are the Vendor List's. This module joins them and resolves §21 per room; the
twelve modules choose tables and words. A document that computed its own figures
would be a second answer to a question already answered, and the one that lost
would be the one in front of the reader.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.engineering import EngineeringDetail
from pharma_layout.model.entities import Equipment, Room, SourceRecord
from pharma_layout.model.enums import PressureRegime, ZoneClass
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.sortkeys import ROOM_ORDER
from pharma_layout.model.units import Scale
from pharma_layout.plan.constants import (
    Air,
    Environment,
    Filtration,
    Finishes,
    Lighting,
)
from pharma_layout.plan.machines import Machine, collapse_to_machines
from pharma_layout.plan.tables import PlanningTables
from pharma_layout.programme import Programme, build_programme

__all__ = [
    "GAP",
    "Machine",
    "Note",
    "PlanningModel",
    "ProductPlan",
    "RoomPlan",
    "RunParameters",
    "build_planning_model",
    "parse_quantity",
]

#: The two kinds of §23 entry. A value taken from §21 because the input was
#: silent is an assumption; a field the input never stated and nothing can
#: replace is a gap. They are separated because a reviewer acts on them
#: differently -- one is confirmed, the other is chased.
ASSUMPTION: Final = "Assumption"
GAP: Final = "Gap"

#: A quantity as a spreadsheet writes it: thousands separators, a trailing
#: ".0" from a float round trip, a unit the column heading already gave.
_NUMBER: Final = re.compile(r"-?\d[\d,]*(?:\.\d+)?(?:[eE][+-]?\d+)?")
_2DP: Final = Decimal("0.01")


def parse_quantity(text: str | None) -> Decimal | None:
    """The leading number in a cell, or ``None`` when there is not one.

    Tolerant on purpose. ``Annual Production`` reaches here as ``33000000``,
    ``33,000,000``, ``3.3e7`` or ``33000000.0`` depending on which of three
    sources wrote it, and every one of those is the same number. What it will
    not do is guess: a cell with no digits returns ``None`` and the caller
    records a gap, rather than a zero that would sum silently into a total.
    """
    if text is None:
        return None
    match = _NUMBER.search(text)
    if match is None:
        return None
    try:
        return Decimal(match.group().replace(",", ""))
    except InvalidOperation:  # pragma: no cover - the pattern admits only numerals
        return None


@dataclass(frozen=True, slots=True)
class RunParameters:
    """§5b -- what this run was told, beside the two workbooks.

    Carried into the Project Requirements Document and the Design Basis Report
    so the capacity figures can be re-derived by a reader who has only the
    package. §9 requires exactly that: the OEE, the working calendar and the
    operating day are stated, not assumed by whoever reads the number.
    """

    option: str | None
    vendor_choice: str | None
    oee: Decimal
    working_days: int
    operating_hours: int

    @property
    def effective_hours_per_year(self) -> Decimal:
        """Productive hours a line has in a year, after the OEE."""
        return Decimal(self.working_days) * Decimal(self.operating_hours) * self.oee


@dataclass(frozen=True, slots=True)
class Note:
    """§23 -- one assumed value or one gap, against the thing it applies to.

    ``subject`` is a Room_ID, a Source_Record_ID or a requirement area, never a
    category of problem: an entry that points at nothing cannot be actioned, and
    §23 requires the register be cross-referenced.
    """

    kind: str
    subject: str
    text: str

    @property
    def sort_key(self) -> tuple[str, str, str]:
        return (self.kind, self.subject, self.text)


@dataclass(frozen=True, slots=True)
class ProductPlan:
    """One drug, and what the plant has to make of it.

    Assembled from the drug's own records rather than from a products table,
    because there is no products table -- the Equipment Matrix states the
    production figures on every row of a drug, identically, and the first row
    that states one is as good as any other.
    """

    name: str
    ingredient: str
    strength: str
    dosage_form: str
    option: str
    annual: Decimal | None
    monthly: Decimal | None
    daily: Decimal | None
    batch_size: Decimal | None
    records: tuple[SourceRecord, ...]

    @property
    def operations(self) -> tuple[SourceRecord, ...]:
        """The drug's operations in process order, one entry per step.

        Sorted by Process Sequence Number, then by the record id, so two steps
        sharing a sequence number keep the workbook's own order rather than an
        arbitrary one.
        """
        return tuple(sorted(self.records, key=lambda r: (r.process_seq, r.sid)))


@dataclass(frozen=True, slots=True)
class RoomPlan:
    """One room with §21 resolved against it -- the unit of the §8 model."""

    room: Room
    equipment: tuple[Equipment, ...]
    air: Air
    environment: Environment
    lighting: Lighting
    finishes: Finishes
    filtration: Filtration
    occupancy: int
    #: Signed, in pascals: the differential this room is designed to hold
    #: against the space one grade below it. Negative under containment.
    target_dp: Decimal
    containment: bool
    #: How many grade boundaries up from unclassified this room sits. The
    #: cascade is built from it, and the adjacency matrix compares it.
    cascade_step: int

    @property
    def room_id(self) -> str:
        return self.room.room_id

    @property
    def zone_class(self) -> ZoneClass:
        return self.room.zone_class

    @property
    def area(self) -> Decimal:
        """Floor area in square metres, as the Room Register states it."""
        return self.room.dims.area.value

    @property
    def utilities(self) -> tuple[str, ...]:
        """Every distinct utility the room's own records name."""
        return tuple(sorted({str(u) for r in self.room.records for u in r.utilities}))

    @property
    def monitoring(self) -> tuple[str, ...]:
        return _distinct(r.detail.environmental_monitoring for r in self.room.records)

    @property
    def materials_of_construction(self) -> tuple[str, ...]:
        return _distinct(r.detail.material_of_construction for r in self.room.records)

    @property
    def cleaning_methods(self) -> tuple[str, ...]:
        return _distinct(r.detail.cleaning_method for r in self.room.records)

    @property
    def is_qualifiable(self) -> bool:
        """§19 -- whether this room takes the full qualification set.

        Equipment-bearing rooms and classified areas do; a support room with
        neither is reduced. Stated as a property of the room rather than
        recomputed in the VMP, so the qualification matrix and the room data
        sheets cannot disagree about which rooms are in scope.
        """
        return bool(self.equipment) or self.zone_class.is_classified


@dataclass(frozen=True, slots=True)
class PlanningModel:
    """§8 -- the single source all twelve documents read."""

    facility: FacilityDataModel
    programme: Programme
    tables: PlanningTables
    config: ResolvedConfig
    formatter: DimFormatter
    scale: Scale
    parameters: RunParameters
    rooms: tuple[RoomPlan, ...]
    products: tuple[ProductPlan, ...]
    notes: tuple[Note, ...] = ()
    _by_room: dict[str, RoomPlan] = field(
        default_factory=dict, compare=False, repr=False, hash=False
    )
    _machines: list[Machine] = field(
        default_factory=list, compare=False, repr=False, hash=False
    )

    # ------------------------------------------------------------------ access

    def plan_for(self, room_id: str) -> RoomPlan:
        if not self._by_room:
            self._by_room.update({r.room_id: r for r in self.rooms})
        return self._by_room[room_id]

    @property
    def zone_classes(self) -> tuple[ZoneClass, ...]:
        """Every grade present, cleanest first."""
        return tuple(sorted({r.zone_class for r in self.rooms}, reverse=True))

    @property
    def highest_grade(self) -> ZoneClass:
        """§10.4 -- the rule that the highest grade named governs the design."""
        return max((r.zone_class for r in self.rooms), default=ZoneClass.UNCLASSIFIED_CNC)

    @property
    def containment_required(self) -> bool:
        """Whether any room carries a containment signal.

        §18 selects the dedicated-facility narrative from this and the
        shared-facility narrative from its negation -- by rule, never per run.
        """
        return any(r.containment for r in self.rooms)

    @property
    def regulatory_references(self) -> tuple[str, ...]:
        """Every clause the input's own rows cite, deduplicated and sorted."""
        return _distinct(
            record.detail.regulatory_references for record in self.facility.records
        )

    @property
    def machines(self) -> tuple[Machine, ...]:
        """Every physical machine the plant buys, once each.

        The Equipment Register has one row per source record, so a machine
        shared between two drugs appears twice -- correctly, because the
        register answers "what does this record become". Cost, utility load and
        qualification scope all answer a different question: *how many machines
        are there*. Answering it from the register's row count buys the shared
        machine twice, powers it twice and qualifies it twice.

        A machine is one room, one category and one model. Room sizing already
        collapses on the same basis, which is why the room holds one footprint
        where the register holds two rows.
        """
        if not self._machines:
            self._machines.extend(collapse_to_machines(self.facility))
        return tuple(self._machines)

    @property
    def equipment_cost_total(self) -> Decimal:
        """§20.1 -- the Vendor List sum, over the machines actually placed.

        Price times quantity per machine, so a room holding three of one costs
        three of them and a machine two drugs share costs once. A machine with
        no price contributes nothing and raises a gap; it is never estimated.
        """
        total = Decimal(0)
        for machine in self.machines:
            price = parse_quantity(machine.detail.equipment_cost)
            if price is not None:
                total += price * Decimal(machine.qty)
        return total

    @property
    def unpriced_records(self) -> tuple[Machine, ...]:
        return tuple(
            machine
            for machine in self.machines
            if parse_quantity(machine.detail.equipment_cost) is None
        )

    def with_notes(self, extra: Iterable[Note]) -> PlanningModel:
        """A copy carrying more §23 entries, sorted and deduplicated.

        Sorted because §1.2 requires it and because a register that reordered
        between runs would fail the determinism gate; deduplicated because the
        same assumption reached from two documents is one assumption.
        """
        merged = sorted({*self.notes, *extra}, key=lambda n: n.sort_key)
        return PlanningModel(
            facility=self.facility,
            programme=self.programme,
            tables=self.tables,
            config=self.config,
            formatter=self.formatter,
            scale=self.scale,
            parameters=self.parameters,
            rooms=self.rooms,
            products=self.products,
            notes=tuple(merged),
        )


# --------------------------------------------------------------------- builder


def build_planning_model(
    facility: FacilityDataModel,
    config: ResolvedConfig,
    formatter: DimFormatter,
    scale: Scale,
    parameters: RunParameters,
) -> PlanningModel:
    """Resolve §21 against a placed facility, once, for all twelve modules."""
    tables = PlanningTables(config)
    programme = build_programme(facility, config, scale)
    notes: list[Note] = []

    rooms = tuple(
        _room_plan(room, facility, tables, notes) for room in sorted(facility.rooms, key=ROOM_ORDER)
    )
    products = tuple(_product_plan(name, facility, notes) for name in sorted(facility.drugs))

    return PlanningModel(
        facility=facility,
        programme=programme,
        tables=tables,
        config=config,
        formatter=formatter,
        scale=scale,
        parameters=parameters,
        rooms=rooms,
        products=products,
        notes=tuple(sorted(set(notes), key=lambda n: n.sort_key)),
    )


def _room_plan(
    room: Room, facility: FacilityDataModel, tables: PlanningTables, notes: list[Note]
) -> RoomPlan:
    containment = room.containment or room.pressure.regime is PressureRegime.NEGATIVE
    step = _cascade_step(room.zone_class)
    environment_key = tables.environment_class(room.name, room.zone_class)

    if not room.pressure.is_sourced:
        notes.append(
            Note(
                GAP,
                room.room_id,
                "The input stated no differential-pressure requirement for this room, so the "
                "target differential shown is the §21f cascade applied to its grade.",
            )
        )
    notes.append(
        Note(
            ASSUMPTION,
            room.room_id,
            f"Air changes, temperature, humidity, lighting, finishes and filtration are the "
            f"§21 concept defaults for {room.zone_class.label}; the input states none of them.",
        )
    )

    return RoomPlan(
        room=room,
        equipment=facility.equipment_for(room.room_id),
        air=tables.air(room.zone_class),
        environment=tables.environment(environment_key),
        lighting=tables.lighting(room.name),
        finishes=tables.finishes(room.zone_class),
        filtration=tables.filtration(room.zone_class),
        occupancy=tables.occupancy(room.kind.value),
        target_dp=tables.cascade_pa(containment=containment) * step if step else Decimal(0),
        containment=containment,
        cascade_step=step,
    )


def _cascade_step(zone_class: ZoneClass) -> int:
    """How many grade boundaries this room sits above unclassified.

    §21f puts the highest pressure at the highest grade and steps the design
    differential across each boundary, so the room's own target is the step
    count times the differential. Unclassified is the reference and holds zero;
    an unresolved classification holds zero too, and its gap is already recorded
    against the room by the grade resolution.
    """
    return max(int(zone_class) - int(ZoneClass.UNCLASSIFIED_CNC), 0)


def _product_plan(name: str, facility: FacilityDataModel, notes: list[Note]) -> ProductPlan:
    records = tuple(r for r in facility.records if r.drug == name)
    detail = _first_stated(records)

    annual = parse_quantity(detail.annual_production)
    if annual is None and records:
        notes.append(
            Note(
                GAP,
                records[0].sid,
                f"{name}: the input states no annual production volume, so the Design Basis "
                "reports no throughput reconciliation for this product.",
            )
        )

    return ProductPlan(
        name=name,
        ingredient=_first(r.ingredient for r in records),
        strength=_first(r.detail.strength for r in records),
        dosage_form=_first(r.detail.dosage_form for r in records),
        option=_first(r.option for r in records),
        annual=annual,
        monthly=parse_quantity(detail.monthly_production),
        daily=parse_quantity(detail.daily_production),
        batch_size=parse_quantity(detail.batch_size),
        records=records,
    )


def _first_stated(records: Sequence[SourceRecord]) -> EngineeringDetail:
    """The first record of a drug that states a production volume.

    Every row of one drug carries the same figures, so any row answers -- but
    not every row necessarily carries them, and a run whose first row happens to
    be the one with a blank column would report the whole product as unstated.
    """
    for record in records:
        if record.detail.annual_production:
            return record.detail
    return records[0].detail if records else EngineeringDetail()


def _first(values: Iterable[str | None]) -> str:
    return next((value.strip() for value in values if value and value.strip()), "")


def _distinct(values: Iterable[str | None]) -> tuple[str, ...]:
    """Every distinct non-blank value, sorted.

    Filtered rather than ``str(x or "")``: that idiom renders a pandas NaN as
    the literal "nan", which reads downstream as a value somebody supplied.
    """
    return tuple(sorted({value.strip() for value in values if value and value.strip()}))
