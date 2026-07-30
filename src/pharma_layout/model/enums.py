"""Closed vocabularies.

Only genuinely fixed sets live here.  The spec forbids hardcoding room names,
zones or dosage forms, so **Zone is deliberately not an enum** -- the zone
sequence is a configuration table and a project may legitimately change it.  It
is a validated string instead.

What *is* fixed: the five cleanliness classes and their ordering, the five
pressure regimes, the four provenance tags, and a handful of structural
discriminators.  Those are defined by the spec rather than by a project, and
making them enums buys exhaustiveness checking from mypy.
"""

from __future__ import annotations

from enum import IntEnum, StrEnum, unique

__all__ = [
    "Confidence",
    "Edge",
    "FlowKind",
    "GateStatus",
    "PressureRegime",
    "RoomKind",
    "RouteKind",
    "Severity",
    "SiteSlot",
    "Zone",
    "ZoneClass",
]

# A functional zone name. Not an enum: the zone sequence is a config table, and
# the spec forbids hardcoding it. Validated against `zones.sequence` on entry.
Zone = str


@unique
class ZoneClass(IntEnum):
    """Cleanroom classification, ordered by cleanliness.

    ``IntEnum`` because the ordering is load-bearing, not decorative: change
    rooms are inserted wherever consecutive rooms differ in this value, the
    personnel flow walks it ascending then descending, and the sharing policy
    tests it against a threshold.  Comparison must be the natural one.

    ``UNRESOLVED`` is not a grade.  It marks a cell that named another area
    instead of stating a classification, so the room can be reported rather than
    silently defaulted to a guessed class.  It sorts below CNC so it can never
    be mistaken for a classified space.
    """

    UNRESOLVED = -1
    UNCLASSIFIED_CNC = 0
    GRADE_D = 1
    GRADE_C = 2
    GRADE_B = 3
    GRADE_A = 4

    @property
    def label(self) -> str:
        """Reader-facing text, as it appears on a card badge and in a register."""
        return {
            ZoneClass.UNRESOLVED: "Unresolved",
            ZoneClass.UNCLASSIFIED_CNC: "Unclassified / CNC",
            ZoneClass.GRADE_D: "Grade D",
            ZoneClass.GRADE_C: "Grade C",
            ZoneClass.GRADE_B: "Grade B",
            ZoneClass.GRADE_A: "Grade A",
        }[self]

    @property
    def is_classified(self) -> bool:
        """Grade D or better. The sharing policy's dedication threshold."""
        return self >= ZoneClass.GRADE_D


@unique
class PressureRegime(StrEnum):
    """The five differential-pressure categories.

    Sourced exclusively from the HVAC register text and never inferred from the
    zone class.  A room with no sourced value carries ``None`` rather than a
    member of this enum -- absence is a reportable state, not a sixth category.
    """

    STRONG_POSITIVE = "STRONG_POSITIVE"
    POSITIVE = "POSITIVE"
    NEUTRAL = "NEUTRAL"
    NEGATIVE = "NEGATIVE"
    AMBIENT_NA = "AMBIENT_NA"


@unique
class Confidence(StrEnum):
    """Provenance of a derived value.

    ``CONFLICT`` is the interesting one: two input records disagree and cannot
    both be honoured.  It quarantines only the affected room rather than halting
    the package, and is never resolved by silently picking a source.
    """

    ASSUMED = "ASSUMED"
    DERIVED = "DERIVED"
    CONFIRMED = "CONFIRMED"
    CONFLICT = "CONFLICT"


@unique
class RoomKind(StrEnum):
    """Where a room came from.

    The sharing policy keys on this: only ``MATRIX`` rooms are candidates for
    per-product dedication, which is why a change room carrying Grade B is
    still generated once rather than split per drug.
    """

    MATRIX = "MATRIX"
    CHANGE = "CHANGE"
    DISPATCH = "DISPATCH"
    QC_SUPPORT = "QC_SUPPORT"
    UTILITY_SUPPORT = "UTILITY_SUPPORT"


@unique
class Edge(StrEnum):
    """Which side of a card an opening sits on.

    The door rule derives this from row position -- first row of a pair doors
    upward, second downward -- and the coverage gate re-derives it independently.
    A fixed default here would reintroduce the exact defect the rule exists to
    prevent: doors opening onto a wall on every second row.
    """

    TOP = "TOP"
    BOTTOM = "BOTTOM"
    LEFT = "LEFT"
    RIGHT = "RIGHT"

    @property
    def opposite(self) -> Edge:
        return {
            Edge.TOP: Edge.BOTTOM,
            Edge.BOTTOM: Edge.TOP,
            Edge.LEFT: Edge.RIGHT,
            Edge.RIGHT: Edge.LEFT,
        }[self]

    @property
    def is_vertical(self) -> bool:
        return self in (Edge.TOP, Edge.BOTTOM)


@unique
class FlowKind(StrEnum):
    MATERIAL = "MATERIAL"
    PERSONNEL = "PERSONNEL"


@unique
class RouteKind(StrEnum):
    INBOUND = "INBOUND"
    OUTBOUND = "OUTBOUND"


@unique
class SiteSlot(StrEnum):
    CONTEXT_STRIP = "CONTEXT_STRIP"
    UTILITY_ROW = "UTILITY_ROW"


@unique
class GateStatus(StrEnum):
    """Outcome of one quality gate.

    ``BLOCKED`` is distinct from ``FAIL``: it means a gate this one depends on
    failed, so its own result is unknown rather than negative.  Collapsing the
    two would overstate the number of real defects.
    """

    PASS = "PASS"
    FAIL = "FAIL"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    BLOCKED = "BLOCKED"


@unique
class Severity(StrEnum):
    BLOCKING = "blocking"
    ADVISORY = "advisory"
