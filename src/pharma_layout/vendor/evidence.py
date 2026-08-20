"""Step 3 §7 -- the evidence ladder, as data.

§7's five levels are not a grading of confidence. Each is a statement about what
kind of source supported a fact, and each carries a different permission: E1 may
state an exact model fact and E4 may not state one at all. §7 is explicit that
the boundary is one-way -- "Never elevate E2-E5 evidence to E1" -- so the check
below is a membership test rather than a comparison, and an unrecognised value
fails closed.

The definitions are §7's own words, kept verbatim rather than summarised: a
reader auditing a row compares the two, and a paraphrase that drifts is worse
than a pointer to the section.
"""

from __future__ import annotations

from typing import Final

__all__ = [
    "EXACT_MODEL_LEVELS",
    "LEVELS",
    "STATUSES",
    "UNSTATED",
    "describe",
    "may_state_exact_model",
]

#: §7's five, in §7's order.
LEVELS: Final[tuple[str, ...]] = ("E1", "E2", "E3", "E4", "E5")

#: What a record says when it was never asked. The 94 entries of the tracked
#: cache predate the field, and giving them a level they never claimed would let
#: them pass an assertion the answer never earned.
UNSTATED: Final = "UNSTATED"

#: §7's permitted use of E1: "Exact model facts and final verification only when
#: the retrieved official content itself supports the fact." Nothing else may.
EXACT_MODEL_LEVELS: Final[tuple[str, ...]] = ("E1",)

#: §1A's three skip statuses, plus the one that says a fetch actually worked. A
#: status field whose only values are failures cannot record a success.
STATUSES: Final[tuple[str, ...]] = (
    "OK",
    "INTERACTIVE_ACCESS_SKIPPED",
    "TOOL_ACTION_SKIPPED",
    "SOURCE_BLOCKED",
)

_DEFINITIONS: Final[dict[str, str]] = {
    "E1": (
        "Exact manufacturer/OEM model evidence substantively retrievable without "
        "interaction, from an official model page, datasheet, manual or equivalent "
        "official technical document/content. A search result that only names or "
        "links the source is not E1."
    ),
    "E2": "Manufacturer product-family catalogue/brochure",
    "E3": "Authorized distributor/integrator literature traceable to manufacturer",
    "E4": "Comparable model in same manufacturer/product family",
    "E5": "Conservative professional engineering estimate/bound",
}


def describe(level: str) -> str:
    """§7's own definition of one level, or a sentence saying it has none."""
    return _DEFINITIONS.get(
        level,
        f"{level!r} is not one of §7's evidence levels; no fact may rest on it.",
    )


def may_state_exact_model(level: str) -> bool:
    """Whether a fact at this level may be presented as an exact model fact.

    Exact rather than tolerant of whitespace or case: this decides whether a
    manufacturer's own figure or a guess reaches a purchase decision, and a
    cache a person edits by hand is exactly where `"e1 "` shows up. Failing
    closed costs a row its exact-fact permission; failing open costs the
    permission its meaning.
    """
    return level in EXACT_MODEL_LEVELS
