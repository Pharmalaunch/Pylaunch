"""Step 3 §1A -- the permission-safe capability map.

§1A asks a run to classify its tools at start-up "without invoking any external
action", and to skip anything whose permission behaviour is unknown. This
package has one external action: the transport that answers a cache fill. So the
map is a fact about *that fill*, recorded in the entry it produced, rather than
something the run reading the cache can probe -- that run is over, and its
capabilities are not the reader's.

CONDITIONAL and PROHIBITED_INTERACTIVE are empty by construction rather than by
oversight. §1A lists direct URL fetch, browser control, external connectors,
networked code and installs; `filler` does none of them, and everything
downstream of the cache reaches no network at all. §16's A20 asserts they are
empty rather than assuming it, which is the difference between a control and a
claim.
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
    """§1A's four buckets, for one fill."""

    safe_local: tuple[str, ...]
    safe_research: tuple[str, ...]
    conditional: tuple[str, ...]
    prohibited: tuple[str, ...]


def capability_of(transport_name: str) -> Capability:
    """The map for a fill answered by ``transport_name``.

    An empty name is an offline fill -- no transport was passed, nothing was
    researched, and claiming a research capability would let A18 pass over
    answers nobody looked up.
    """
    named = transport_name.strip()
    return Capability(
        safe_local=_LOCAL,
        safe_research=(named,) if named else (),
        conditional=(),
        prohibited=(),
    )


def as_json(capability: Capability) -> dict[str, list[str]]:
    """The map as the cache stores it."""
    return {
        "SAFE_LOCAL": list(capability.safe_local),
        "SAFE_RESEARCH": list(capability.safe_research),
        "CONDITIONAL": list(capability.conditional),
        "PROHIBITED_INTERACTIVE": list(capability.prohibited),
    }


def from_json(raw: object) -> Capability:
    """A stored map, or an empty one where the entry predates this stage.

    Empty rather than a default that claims safety: every entry written before
    this stage has no map, and reading absence as "fully permission-safe" would
    be the assertion grading its own absence.
    """
    if not isinstance(raw, dict):
        return Capability((), (), (), ())
    return Capability(
        safe_local=tuple(raw.get("SAFE_LOCAL", ())),
        safe_research=tuple(raw.get("SAFE_RESEARCH", ())),
        conditional=tuple(raw.get("CONDITIONAL", ())),
        prohibited=tuple(raw.get("PROHIBITED_INTERACTIVE", ())),
    )
