"""Which utilities this facility actually needs, resolved from what it says.

§8m: read the resolved utility field of every included record, split it on the
§18 delimiter set, normalise each token against a fixed vocabulary, and make one
Utility Element per resolved class -- carrying the rooms it serves and the
highest classification among them. The Bottom Utility Row is then "one labelled
element per resolved element, no fewer and no more": a resolved element absent
from the row is a blocking drawing failure, and an element drawn without a
resolved source is an invented element and equally blocking.

Before this the row was three names from a config list, printed whatever the
input contained. That is the defect §1d describes -- a value justifiable only by
one project's data -- and it meant a facility needing water for injection and
one needing none drew the same three boxes.

**The vocabulary is keyword-matched, first match wins, and the order is part of
the rule.** It is the same shape §13 uses for pictograms and for the same
reason: a deterministic answer for text nobody normalised on the way in. The
order matters where names overlap -- "WFI" before "purified water" because both
are water, "UPS" before "electrical" because `UPS-backed control power` is a
statement about resilience rather than about volts.

**A token that matches nothing creates no element and is recorded.** Drawing one
would be inventing an element; dropping it silently would lose the evidence that
the vocabulary needs a word it does not have.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.entities import Room
from pharma_layout.model.enums import ZoneClass

__all__ = ["UtilityElement", "UtilityResolution", "resolve_utilities"]


@dataclass(frozen=True, slots=True)
class UtilityElement:
    """One resolved utility class, and what it serves."""

    utility_class: str
    #: The verbatim tokens that resolved to this class, so the row can be
    #: traced back to the cells that produced it.
    tokens: tuple[str, ...]
    rooms: tuple[str, ...]
    #: The most stringent classification among the rooms served. `None` where
    #: every served room is unresolved.
    max_grade: ZoneClass | None

    @property
    def caption(self) -> str:
        """The line under the element in the Bottom Utility Row.

        Two facts, because either alone invites the wrong conclusion: a count
        without a grade says how much without saying how hard, and a grade
        without a count says how hard without saying how much.
        """
        rooms = f"{len(self.rooms)} room{'' if len(self.rooms) == 1 else 's'}"
        if self.max_grade is None:
            return rooms
        return f"{rooms} | max {self.max_grade.label}"


@dataclass(frozen=True, slots=True)
class UtilityResolution:
    """The resolved set, and what could not be placed."""

    elements: tuple[UtilityElement, ...]
    #: Tokens the vocabulary has no word for. Recorded rather than drawn.
    unmatched: tuple[str, ...]


def resolve_utilities(
    rooms: tuple[Room, ...], config: ResolvedConfig
) -> UtilityResolution:
    """One element per utility class the rooms between them require."""
    # The same shape as `icons.category_rules`: an ordered rule list carrying
    # an id, a pattern and the label a reader sees. Reusing it means a reviewer
    # who has read one vocabulary has read this one.
    vocabulary = tuple(
        (str(rule["value"]), re.compile(str(rule["pattern"])))
        for rule in config.rules("site.utility_classes")
    )

    served: dict[str, set[str]] = {}
    sources: dict[str, set[str]] = {}
    grades: dict[str, ZoneClass] = {}
    unmatched: set[str] = set()

    for room in rooms:
        for record in room.records:
            for token in record.utilities:
                name = _classify(token, vocabulary)
                if name is None:
                    unmatched.add(token)
                    continue
                served.setdefault(name, set()).add(room.room_id)
                sources.setdefault(name, set()).add(token)
                if room.zone_class is not ZoneClass.UNRESOLVED:
                    grades[name] = max(
                        grades.get(name, ZoneClass.UNRESOLVED), room.zone_class
                    )

    # Ordered by the vocabulary rather than by what happened to be seen first,
    # so two runs over the same facility draw the row in the same order.
    elements = tuple(
        UtilityElement(
            utility_class=name,
            tokens=tuple(sorted(sources[name])),
            rooms=tuple(sorted(served[name])),
            max_grade=grades.get(name),
        )
        for name, _ in vocabulary
        if name in served
    )
    return UtilityResolution(elements=elements, unmatched=tuple(sorted(unmatched)))


def _classify(token: str, vocabulary: tuple[tuple[str, re.Pattern[str]], ...]) -> str | None:
    """The first class whose pattern the token matches."""
    for name, pattern in vocabulary:
        if pattern.search(token):
            return name
    return None
