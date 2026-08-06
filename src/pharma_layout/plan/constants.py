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
    "Lighting",
    "Phase",
    "Risk",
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
class ClauseRow:
    """§21l: one requirement area and the clause each standard anchors it to."""

    area: str
    anchor: str
    schedule_m: str
    cfr_211: str
    eu_gmp: str
    who_pics: str
    ich: str


