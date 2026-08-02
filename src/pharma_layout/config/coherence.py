"""Settings that are each valid and cannot both hold, and the way out of each.

The schema checks one key at a time. Some pairs are only wrong together: a
four-field card and a zone label placed *on* the card are each a legitimate
choice, and choosing both states the process zone nowhere on the drawing.

**Declared once, read twice.** The loader turns a match into a refusal, because
a config file or a ``--set`` on the command line has nobody to ask. The settings
page reads the same table to do something better: it knows which control the
reviewer just touched, so it can move the *other* one and say so. Two copies of
this table would be two answers to "what is incompatible with what", and the one
that lost would be the one enforcing it.

``resolutions`` is what makes the second reading possible. It names, per key,
the value that key takes *if it is the one that gives way* -- so the rule can be
resolved from either side without anything inferring an answer from prose. A
reviewer who picks the zone placement keeps it and the card detail moves; a
reviewer who picks the card detail keeps that and the placement moves.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

__all__ = ["RULES", "Coherence", "violated"]


@dataclass(frozen=True, slots=True)
class Coherence:
    """One combination that cannot stand, and how to leave it from either side."""

    code: str
    #: The exact combination that is refused. Every key must match for it to bite.
    forbidden: Mapping[str, str]
    #: Per key, the value it takes when it is the one that gives way.
    resolutions: Mapping[str, str]
    message: str
    remediation: str
    #: One clause, for a page that has already said what changed and needs only
    #: to say why. Reads after "because ...".
    because: str


RULES: Final[tuple[Coherence, ...]] = (
    Coherence(
        code="E-CFG-031",
        forbidden={
            "card.detail_level": "spec",
            "conformance.C8_zone_label_placement": "card",
        },
        resolutions={
            "card.detail_level": "rich",
            "conformance.C8_zone_label_placement": "run_header",
        },
        message="`card.detail_level` is `spec` and `conformance.C8_zone_label_placement` is "
        "`card`, but the four-field spec card carries the Zone Class (cleanliness grade), not "
        "the process zone -- so under it the process zone would be stated nowhere on the "
        "drawing.",
        remediation="Leave `conformance.C8_zone_label_placement` at `run_header` (the default: "
        "the zone is named once over each run of same-zone rooms), or set `card.detail_level` "
        "to `rich`, whose larger card carries the process zone on every room.",
        because="the four-field card has no slot for the process zone",
    ),
)


def violated(read: Any) -> Sequence[Coherence]:
    """Every rule the current values break.

    ``read`` is called with a dotted key and returns its value, so this works
    against a merged config tree, a resolved config, or the page's own view of
    what the reviewer has changed.
    """
    return tuple(
        rule
        for rule in RULES
        if all(str(read(key)) == value for key, value in rule.forbidden.items())
    )
