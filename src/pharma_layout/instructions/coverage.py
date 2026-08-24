"""Which clauses of a script the code cites, and which it does not.

The codebase already states its specification in two machine-readable places:
the `spec_ref` on every registered gate, and the 238 entries of the assumption
ledger. Nothing has ever read them *against* the document they point into. This
module is that reading, and it answers three questions a revised script raises:

- **covered** -- the clause is cited by at least one gate or ledger entry;
- **uncited** -- the document has a clause nothing in the code names, which is
  the work list a revision creates;
- **stale** -- the code names a clause the document no longer has, which is the
  §15 trap: a citation that has silently changed meaning.

**The citations are read from source, never imported.** `instructions` sits
before every stage in the import order precisely so nothing here can reach into
one, and reading `spec_ref=` out of the text keeps that true. It also means a
module that cannot be imported -- mid-refactor, mid-migration -- still has its
citations counted.

**A citation that does not name its script is placed, not guessed.** `§7` exists
in five of the six documents. An explicit prefix wins; otherwise the owning
module decides; and a citation neither can place is reported unattributed rather
than filed under a document it may have nothing to do with.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from pharma_layout.instructions.diff import sections
from pharma_layout.instructions.registry import SLOTS, slot_for_module

__all__ = ["Citation", "Coverage", "citations", "coverage"]

#: `spec_ref="§20.20, §7f"` in a gate definition.
_SPEC_REF = re.compile(r'spec_ref\s*=\s*"([^"]*)"')

#: A `§`-reference in prose -- a docstring or a comment. These outnumber the
#: registered `spec_ref` fields four to one, and they are where Steps 1, 2 and 3
#: state what they implement: `matrix/build.py` opens by citing "Step 1 §3, §6,
#: §10". Reading only the gate fields would report those three scripts as almost
#: entirely uncited, which would be a fact about the harvest and not about the
#: code.
_PROSE_REF = re.compile(r"(?:\b[Ss]tep[\s\-]?[1-6]\s+)?§\s*[0-9][0-9A-Za-z.\-]*")

#: This package cites the specification descriptively, in prose about the
#: specification. It implements no stage, so counting its own sentences as
#: coverage would be the report marking its own homework.
_NOT_A_CITER = "instructions"

#: One clause number, in any of the shapes these documents use: `24`, `13a`,
#: `20.20`, `8e-3A`, `16e-1`, `1.3`.
_CLAUSE = re.compile(r"[0-9][0-9A-Za-z.\-]*")

#: `Step 6 §21g` and `step-6 §21g` both name their document. Seven entries in
#: the ledger already do this, so the convention is adopted rather than invented.
_EXPLICIT = re.compile(r"\bstep[\s\-]?([1-6])\b\s*§?\s*", re.IGNORECASE)

#: Where a ledger entry belongs when nothing names its document. Coarse on
#: purpose: the ledger keys on a config path, not on a module, and only two
#: sections of the pack belong to a script other than the facility generator.
_LEDGER_SECTIONS = {"planning": "step-6", "sop": "step-4"}
_LEDGER_DEFAULT = "step-5"


@dataclass(frozen=True, slots=True)
class Citation:
    """One `§`-reference the code carries, and where it came from."""

    ref: str
    slot_id: str | None
    origin: str
    #: True when the citation named its own document rather than being placed.
    explicit: bool
    #: `gate` for a registered `spec_ref`, `prose` for a docstring or comment,
    #: `ledger` for an assumption entry. A reader deciding what to re-point
    #: first cares about the difference: a gate citation is load-bearing.
    kind: str = "gate"


def _clauses(text: str) -> Iterator[tuple[str, str | None]]:
    """Every clause number in a `spec_ref` string, with any document it names.

    A prefix governs the clauses that follow it, so `"Step 6 §21g, §22"` files
    both under Step 6 -- which is how the seven entries already written this way
    read to a person.
    """
    current: str | None = None
    position = 0
    for match in _EXPLICIT.finditer(text):
        for clause in _CLAUSE.finditer(text[position : match.start()]):
            yield clause.group(0).rstrip(".-"), current
        current = f"step-{match.group(1)}"
        position = match.end()
    for clause in _CLAUSE.finditer(text[position:]):
        yield clause.group(0).rstrip(".-"), current


def _module_of(path: Path, src: Path) -> str:
    return ".".join(path.relative_to(src).with_suffix("").parts)


def _from_sources(src: Path) -> Iterator[Citation]:
    for path in sorted(src.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        if path.relative_to(src).parts[0] == _NOT_A_CITER:
            continue
        text = path.read_text(encoding="utf-8")
        if "spec_ref" not in text and "§" not in text:
            continue
        module = _module_of(path, src)
        inferred = slot_for_module(module)
        for match in _SPEC_REF.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            origin = f"{path.relative_to(src)}:{line}"
            for ref, named in _clauses(match.group(1)):
                yield Citation(
                    ref=ref,
                    slot_id=named or inferred,
                    origin=origin,
                    explicit=named is not None,
                    kind="gate",
                )
        for match in _PROSE_REF.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            origin = f"{path.relative_to(src)}:{line}"
            for ref, named in _clauses(match.group(0)):
                yield Citation(
                    ref=ref,
                    slot_id=named or inferred,
                    origin=origin,
                    explicit=named is not None,
                    kind="prose",
                )


def _from_ledger(ledger: Path) -> Iterator[Citation]:
    if not ledger.is_file():
        return
    entries = json.loads(ledger.read_text(encoding="utf-8")).get("assumptions", [])
    for entry in entries:
        raw = entry.get("spec_ref")
        if not isinstance(raw, str) or not raw.strip():
            continue
        key = entry.get("key")
        section = key.split(".")[0] if isinstance(key, str) else ""
        inferred = _LEDGER_SECTIONS.get(section, _LEDGER_DEFAULT)
        origin = f"assumptions.json:{entry.get('id', '?')}"
        for ref, named in _clauses(raw):
            yield Citation(
                ref=ref,
                slot_id=named or inferred,
                origin=origin,
                explicit=named is not None,
                kind="ledger",
            )


def citations(src: Path) -> tuple[Citation, ...]:
    """Every `§`-reference the code carries, from both places that hold one."""
    ledger = src / "config" / "packs" / "assumptions.json"
    return tuple([*_from_sources(src), *_from_ledger(ledger)])


@dataclass(frozen=True, slots=True)
class Coverage:
    """What one script's clauses and the code's citations say about each other."""

    slot_id: str
    revision: str
    covered: tuple[str, ...]
    uncited: tuple[str, ...]
    stale: tuple[Citation, ...]
    unattributed: tuple[Citation, ...]

    @property
    def clauses(self) -> int:
        return len(self.covered) + len(self.uncited)

    def summary(self) -> str:
        if not self.clauses:
            return f"{self.slot_id}: nothing bound to measure against."
        share = 100 * len(self.covered) // self.clauses
        return (
            f"{self.slot_id}: {len(self.covered)} of {self.clauses} clauses cited ({share}%), "
            f"{len(self.uncited)} uncited, {len(self.stale)} stale citations."
        )


def coverage(
    slot_id: str,
    markdown: str,
    *,
    revision: str = "",
    found: Iterable[Citation] | None = None,
    src: Path | None = None,
) -> Coverage:
    """Cross-reference one bound script against the citations the code carries.

    A large stale list on first contact with a new revision is the expected
    answer, not a defect: the citations written against an earlier document use
    its numbering, and every one of them is a clause somebody now has to
    re-point. That list *is* the migration surface.
    """
    if found is None:
        if src is None:
            raise ValueError("coverage needs either citations or a source root to read them from")
        found = citations(src)

    mine = [c for c in found if c.slot_id == slot_id]
    clauses = {s.section_id for s in sections(markdown) if s.section_id}
    cited = {c.ref for c in mine}

    return Coverage(
        slot_id=slot_id,
        revision=revision,
        covered=tuple(sorted(clauses & cited, key=_clause_order)),
        uncited=tuple(sorted(clauses - cited, key=_clause_order)),
        stale=tuple(c for c in mine if c.ref not in clauses),
        unattributed=tuple(c for c in found if c.slot_id is None),
    )


def _clause_order(ref: str) -> tuple[int, str]:
    """Document order, so `9` sorts before `10` rather than after it."""
    head = re.match(r"\d+", ref)
    return (int(head.group(0)) if head else 0, ref)


def every_slot(markdowns: dict[str, str], src: Path) -> tuple[Coverage, ...]:
    """Coverage for each of the six slots against whatever is bound to it."""
    found = citations(src)
    return tuple(
        coverage(record.slot_id, markdowns.get(record.slot_id, ""), found=found)
        for record in SLOTS
    )
