"""Step 3 §1A -- the permission-safe capability map.

§1A asks a run to classify its tools at start-up "without invoking any external
action", and to skip anything whose permission behaviour is unknown. This
package has one external action: the transport that answers a cache fill. So the
map is a fact about *that fill*, recorded in the entry it produced, rather than
something the run reading the cache can probe -- that run is over, and its
capabilities are not the reader's.

PROHIBITED_DIRECT_SITE is empty by construction rather than by oversight. §1A
lists direct URL fetch, browser control, vendor-site navigation, connectors,
networked code, external scripts and installs; `filler` does none of them, and
everything downstream of the cache reaches no network at all. §16's A20 asserts
it is empty rather than assuming it, which is the difference between a control
and a claim.

**The 24 Aug revision collapsed four buckets into three.** SAFE_RESEARCH became
SAFE_INDEXED_SEARCH -- narrower, and named for what it may do: "built-in public
search/indexed-result retrieval that is known not to require user approval **and
does not open the underlying site**". CONDITIONAL is gone. It held actions "whose
permission state may vary", which the 19 Aug script allowed "only when the
current session already demonstrates that the exact action is persistently
authorized"; §1A now says outright that "[t]here is no 'try once' or 'already
authorized' exception in this instruction", so those actions are simply
prohibited and the bucket has nothing left to hold.

`from_json` still reads the old keys, because the tracked cache was written under
them and a map read as empty would let A20 pass over a fill whose capabilities
were recorded.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

__all__ = ["Capability", "as_json", "capability_of", "from_json"]

#: §1A's SAFE_LOCAL: what this package does without asking anybody.
_LOCAL: Final[tuple[str, ...]] = (
    "attached-file reading",
    "deterministic calculation",
    "workbook writing",
)


@dataclass(frozen=True, slots=True)
class Capability:
    """§1A's three buckets, for one fill."""

    safe_local: tuple[str, ...]
    safe_indexed_search: tuple[str, ...]
    prohibited_direct_site: tuple[str, ...]


def capability_of(transport_name: str) -> Capability:
    """The map for a fill answered by ``transport_name``.

    An empty name is an offline fill -- no transport was passed, nothing was
    researched, and claiming a research capability would let A18 pass over
    answers nobody looked up.
    """
    named = transport_name.strip()
    return Capability(
        safe_local=_LOCAL,
        safe_indexed_search=(named,) if named else (),
        prohibited_direct_site=(),
    )


def as_json(capability: Capability) -> dict[str, list[str]]:
    """The map as the cache stores it."""
    return {
        "SAFE_LOCAL": list(capability.safe_local),
        "SAFE_INDEXED_SEARCH": list(capability.safe_indexed_search),
        "PROHIBITED_DIRECT_SITE": list(capability.prohibited_direct_site),
    }


def from_json(raw: object) -> Capability:
    """A stored map, or an empty one where the entry predates this stage.

    Empty rather than a default that claims safety: every entry written before
    this stage has no map, and reading absence as "fully permission-safe" would
    be the assertion grading its own absence.
    """
    if not isinstance(raw, dict):
        return Capability((), (), ())
    # Both spellings, newest first. §1A renamed the research bucket and merged
    # CONDITIONAL into the prohibited one on 24 Aug; an entry written before then
    # spells them the old way, and reading it as empty would let A20 pass over a
    # fill whose capabilities *were* recorded.
    return Capability(
        safe_local=tuple(raw.get("SAFE_LOCAL", ())),
        safe_indexed_search=tuple(
            raw.get("SAFE_INDEXED_SEARCH") or raw.get("SAFE_RESEARCH") or ()
        ),
        prohibited_direct_site=tuple(
            raw.get("PROHIBITED_DIRECT_SITE")
            or (*raw.get("CONDITIONAL", ()), *raw.get("PROHIBITED_INTERACTIVE", ()))
        ),
    )
