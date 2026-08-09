"""The row types §21's tables resolve to.

Small frozen records rather than raw mappings, for one reason: a document that
reached into a dictionary would carry the pack's key spelling into its own code,
and a renamed key would then fail at the point of printing rather than at the
point of reading. Here the failure is a type error before anything is written.

They live apart from :mod:`pharma_layout.plan.tables` so that module stays what
it is -- the readings of §21 -- rather than half data shapes and half lookups.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

__all__ = [
    "Air",
    "Band",
    "ClauseRow",
    "Environment",
    "Filtration",
    "Finishes",
    "HvacItem",
    "HvacOption",
    "Lighting",
    "Phase",
    "Risk",
    "RosterRow",
    "Staffing",
    "UtilityColumn",
]


@dataclass(frozen=True, slots=True)
class Air:
    """§21a: how a room of this grade is ventilated."""

    airflow: str
    design_ach: int
    ach_basis: str
    recovery_minutes: int


@dataclass(frozen=True, slots=True)
class Environment:
    """§21b: the temperature and humidity a room is designed to."""

    stated_temperature: str
    design_temperature_c: Decimal
    stated_humidity: str
    design_humidity_pct: Decimal


@dataclass(frozen=True, slots=True)
class Lighting:
    """§21c: illuminance, as the range published and the figure designed to."""

    design_lux: int
    stated: str


@dataclass(frozen=True, slots=True)
class Finishes:
    """§21d: what the room is built out of."""

    floor: str
    walls: str
    ceiling: str


@dataclass(frozen=True, slots=True)
class Filtration:
    """§21e: what the air passes through on its way in."""

    terminal: str
    prefilter: str


@dataclass(frozen=True, slots=True)
class UtilityColumn:
    """One column of the §17 load matrix."""

    id: str
    label: str
    unit: str

    @property
    def heading(self) -> str:
        return f"{self.label} ({self.unit})"


@dataclass(frozen=True, slots=True)
class Band:
    """§21g: how a utility factor is scaled against a rated throughput."""

    id: str
    label: str
    factor: Decimal


@dataclass(frozen=True, slots=True)
class Phase:
    """§21i: one phase of the concept schedule."""

    name: str
    weeks: int
    start_week: int
    overlap: str

    @property
    def finish_week(self) -> int:
        """The last week the phase occupies, inclusive of its first."""
        return self.start_week + self.weeks - 1


@dataclass(frozen=True, slots=True)
class Risk:
    """§21j: one row of the standard risk register."""

    risk: str
    category: str
    score: str
    mitigation: str
    owner: str


@dataclass(frozen=True, slots=True)
class Staffing:
    """§21m: the Indian working-calendar constants the staffing model reads.

    Held together rather than as loose numbers because the formula
    ``⌈(persons/shift x shifts x working_days) ÷ net_days⌉`` is the only reader,
    and separating them would let a document quote one without the other and
    still print.
    """

    working_days: int
    shifts_per_day: int
    hours_per_shift: int
    days_per_week: int
    public_holidays: int
    earned_leave: int
    casual_leave: int
    sick_leave: int
    absenteeism_pct: Decimal

    @property
    def net_available_days(self) -> int:
        """Working days minus statutory leave minus absenteeism, floored to int."""
        leave = self.public_holidays + self.earned_leave + self.casual_leave + self.sick_leave
        after_leave = Decimal(self.working_days) - Decimal(leave)
        attended = Decimal(1) - self.absenteeism_pct / Decimal(100)
        return int(after_leave * attended)


@dataclass(frozen=True, slots=True)
class RosterRow:
    """§21m: one personnel type in the concept roster."""

    role: str
    qualification: str
    area: str
    shifts: int
    per_shift: int
    total: int
    code: str


@dataclass(frozen=True, slots=True)
class HvacOption:
    """§21n: one ranked vendor option for one HVAC item."""

    rank: int
    model: str
    manufacturer: str
    cost_inr: Decimal
    rating: str


@dataclass(frozen=True, slots=True)
class HvacItem:
    """§21n: one HVAC line item, with its three ranked options."""

    key: str
    required: str
    options: tuple[HvacOption, ...]


@dataclass(frozen=True, slots=True)
class ClauseRow:
    """§21l: one requirement area and the clause each standard anchors it to."""

    area: str
    anchor: str
    schedule_m: str
    cfr_211: str
    eu_gmp: str
    who_pics: str
    ich: str


