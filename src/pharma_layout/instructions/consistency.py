"""The document read against itself, before anything is read against the code.

§23a of the Step 5 script requires this and names the failure mode: before
Module 0 begins, parse the specification "as a closed instruction set" and
verify that every referenced internal section exists. An internal contradiction
terminates with an Instruction Consistency Diagnostic "rather than selecting one
interpretation".

That is worth having for its own sake. Coverage compares a document against the
code and needs both; this compares a document against itself and needs only the
document -- so it is the one check that can run on a revision the moment it is
uploaded, before anybody has decided what it means.

**It is also the §15 trap caught a revision earlier.** When §15 grew from
forty-two columns to forty-four, the citations that changed meaning were in the
code. But a document that renumbers its own clauses and forgets to re-point its
own cross-references says so here, in the revision that introduced it, rather
than in the code review three weeks later.

This module reports. Wiring the report to *terminate a run*, which is what §23a
actually asks for, belongs with the preflight that owns the run.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from pharma_layout.instructions.diff import Section, sections

__all__ = ["Consistency", "Dangling", "check"]

#: How many references to name in a one-line summary before eliding.
_SHOWN = 6

#: The leading number of a clause, which is what decides whether a reference
#: belongs to this document at all.
_LEAD = re.compile(r"^(\d+)")


@dataclass(frozen=True, slots=True)
class Dangling:
    """A clause the document cites and does not contain."""

    #: The clause doing the citing, so a reader can go and read it.
    cited_in: str
    ref: str


@dataclass(frozen=True, slots=True)
class Consistency:
    """What one document says about itself."""

    clauses: int
    dangling: tuple[Dangling, ...] = ()
    duplicated: tuple[str, ...] = ()
    level_jumps: tuple[str, ...] = ()
    unnumbered: tuple[str, ...] = ()
    #: References to something outside this document -- `§211.42` is 21 CFR,
    #: not a clause Step 6 forgot to write. Reported apart from the dangling
    #: list because the two need opposite responses: one is an error in the
    #: document, the other is the document doing its job.
    external: tuple[str, ...] = ()

    @property
    def is_clean(self) -> bool:
        """No internal contradiction. Unnumbered headings are not one."""
        return not (self.dangling or self.duplicated or self.level_jumps)

    def summary(self) -> str:
        if not self.clauses:
            return "Nothing to check: the document has no numbered clause."
        if self.is_clean:
            return f"{self.clauses} clauses, internally consistent."
        parts = []
        if self.dangling:
            refs = sorted({d.ref for d in self.dangling})
            shown = ", ".join(refs[:_SHOWN]) + ("..." if len(refs) > _SHOWN else "")
            parts.append(f"{len(self.dangling)} references to absent clauses ({shown})")
        if self.duplicated:
            parts.append(f"{len(self.duplicated)} duplicated clause numbers")
        if self.level_jumps:
            parts.append(f"{len(self.level_jumps)} headings that skip a level")
        return f"{self.clauses} clauses; " + "; ".join(parts) + "."


def _level_jumps(found: tuple[Section, ...]) -> tuple[str, ...]:
    """Headings that descend more than one level from the one above them.

    A `##` followed by a `####` leaves a hole in the outline, which is how a
    clause acquires the wrong parent -- and the outline is what every reader,
    human or otherwise, uses to work out what governs what.
    """
    jumps: list[str] = []
    previous: int | None = None
    for section in found:
        if previous is not None and section.level > previous + 1:
            jumps.append(section.key)
        previous = section.level
    return tuple(jumps)


def _is_range(ref: str, present: set[str | None]) -> bool:
    """`§§8p-8t` is a range over existing clauses, not a reference to a missing one.

    These documents write a span with a doubled section sign and a hyphen, which
    is indistinguishable by shape from a genuine hyphenated id like `16e-1`. So
    the shape does not decide it: a reference resolves as a range only when both
    of its endpoints are clauses the document actually has.
    """
    head, _, tail = ref.partition("-")
    return bool(tail) and head in present and tail in present


def _is_external(ref: str, ceiling: int) -> bool:
    """A reference to another body of rules, which these documents also make.

    Step 6 cites `§211.42` -- 21 CFR Part 211, Subpart C -- with the same
    section sign it uses for its own clauses. Nothing in the notation separates
    them, but the numbering does: a leading number above every top-level clause
    the document has cannot be one of its own.
    """
    lead = _LEAD.match(ref)
    return lead is not None and int(lead.group(1)) > ceiling


def check(markdown: str) -> Consistency:
    """Read one document against itself."""
    found = sections(markdown)
    numbered = [s for s in found if s.section_id]
    present: set[str | None] = {s.section_id for s in numbered}
    tops = [int(m.group(1)) for s in numbered if (m := _LEAD.match(s.section_id or ""))]
    ceiling = max(tops, default=0)

    dangling: list[Dangling] = []
    external: list[str] = []
    for section in found:
        for ref in section.references:
            if ref in present or _is_range(ref, present):
                continue
            if _is_external(ref, ceiling):
                external.append(ref)
            else:
                dangling.append(Dangling(cited_in=section.key, ref=ref))

    counted = Counter(s.section_id for s in numbered)
    return Consistency(
        clauses=len(numbered),
        dangling=tuple(dangling),
        duplicated=tuple(sorted(k for k, n in counted.items() if k and n > 1)),
        level_jumps=_level_jumps(found),
        unnumbered=tuple(s.title for s in found if not s.section_id),
        external=tuple(sorted(set(external))),
    )
