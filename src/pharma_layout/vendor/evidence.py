"""Step 3 §7 -- the evidence ladder, as data.

§7's five levels are not a grading of confidence. Each is a statement about what
kind of source supported a fact, and each carries a different permission: E1 may
state an exact model fact and E4 may not state one at all. §7 is explicit that
the boundary is one-way -- "Never present inferred, scaled, estimated or
family-level data as an exact manufacturer specification" -- so the check below
is a membership test rather than a comparison, and an unrecognised value fails
closed.

The 19 Aug script said the same thing as "Never elevate E2-E5 evidence to E1",
which the 24 Aug revision dropped in favour of the sentence above. Neither the
levels nor the boundary moved; only the wording did.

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
    "UNAVAILABLE",
    "UNSTATED",
    "confidence",
    "describe",
    "dimension_level",
    "may_state_exact_model",
    "technical_of",
]

#: §7's five, in §7's order.
LEVELS: Final[tuple[str, ...]] = ("E1", "E2", "E3", "E4", "E5")

#: What a record says when it was never asked. The 94 entries of the tracked
#: cache predate the field, and giving them a level they never claimed would let
#: them pass an assertion the answer never earned.
UNSTATED: Final = "UNSTATED"

#: §7's permitted use of E1: "Exact model facts when the retrieved content itself
#: supports the fact." Nothing else may.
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
        "Exact manufacturer/OEM model evidence substantively visible in attached, "
        "cached, or indexed public content without opening the vendor site."
    ),
    "E2": (
        "Manufacturer/OEM product-family evidence visible in attached, cached, or "
        "indexed content"
    ),
    "E3": "Authorized distributor/integrator indexed evidence traceable to manufacturer",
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


#: What a dimension basis says when the lookup found no footprint at all. Not
#: an evidence level: §7's five each describe a *source*, and "nobody publishes
#: this" describes the absence of one.
UNAVAILABLE: Final = "UNAVAILABLE"

#: `VendorModel.dimension_source` -> §7's ladder.
#:
#: The lookup answers this field in prose, from the four-value vocabulary
#: `filler.PROMPT` states, and three of the four *are* §7's own definitions in
#: other words: a manufacturer datasheet is E1's "official model page,
#: datasheet, manual or equivalent", a comparable model is E4 verbatim, and a
#: professional estimate is E5 verbatim. So this is a translation rather than a
#: judgement, which is why it can live in a table.
_DIMENSION_LEVELS: Final[dict[str, str]] = {
    "manufacturer datasheet": "E1",
    "comparable model": "E4",
    "professional estimate": "E5",
    "unavailable": UNAVAILABLE,
}


def dimension_level(source: str) -> str:
    """§7's level for a dimension basis, or the marker saying it has none.

    An unrecognised basis answers `UNSTATED` rather than guessing at a level:
    §7's boundary is one-way and a cache a person edited by hand is exactly
    where an unrecognised value shows up.
    """
    return _DIMENSION_LEVELS.get(" ".join(source.split()).casefold(), UNSTATED)


def confidence(*, technical: str, dimensions: str, rung: str, status: str) -> str:
    """§15 column 39 -- three evidence facts about one row, in one cell.

    §7A requires that "Evidence strength, confidence, Facility Use Status and
    price status must reflect the actual rung used", and a single `E1` cannot:
    a row can rest on an exact manufacturer datasheet for its capacity, an
    engineering bound for its footprint, and somebody's arithmetic for its
    price, and those are three different things to trust. Before the 24 Aug
    revision the cell stated only the first, and a reader sizing a room off it
    was reading a confidence about something else.

    The order is the order the facts are used in: what the machine *is*, then
    how big it is, then what it costs.
    """
    return f"Technical {technical} / Dimensions {dimensions} / Price {rung} ({status})"


def technical_of(cell: str) -> str:
    """The technical level back out of a :func:`confidence` cell.

    §16's A4, A5 and A20 each judge the *technical* evidence and were written
    when the cell held nothing else. Parsing here rather than in three places
    keeps the format one module's business: a fourth fact added to the cell
    changes this function and nothing that calls it.

    A cell that is not in the composite form is returned unchanged, which is
    what `UNRESOLVED` on an unresearched row needs.
    """
    if not cell.startswith("Technical "):
        return cell
    return cell.removeprefix("Technical ").split(" / ", 1)[0].strip()
