"""What changed between two revisions of one instruction script.

A revised specification arrives as a Word document. Read whole it says nothing
about what the code now owes; read as a diff it says exactly that. This module
is the second reading.

**Table shape is reported, not just "changed".** §15 of the Step 3 script grew
from forty-two columns to forty-four on 24 August, inserting two at position
thirteen and moving everything after them. Every `§15 column N` comment in the
code silently changed meaning, and a body-text diff of that section says only
that the section is different. So a changed section additionally reports what
happened to its tables: columns gained, rows gained, headers renamed. That is
the shape of the failure this project has already had.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

__all__ = ["Section", "SectionDiff", "TableShape", "clause_order", "compare", "sections"]

#: `### 1b-1. Input-Local No-Network Readiness Gate` -> level 3, id `1b-1`.
#: The trailing dot is required: it is what separates a numbered clause from a
#: heading that merely opens with a digit.
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_NUMBERED = re.compile(r"^(\d+[A-Za-z]*(?:-\d+[A-Za-z]*)*)\.\s+(.*)$")

#: A `§`-reference inside the prose. `consistency` reads these to find a clause
#: the document cites but does not contain. Deliberately permissive about shape:
#: these documents write `§16e-1`, `§8e-3A` and `§20.20`, and a pattern that
#: admits only one of those silently reports the others as absent.
_REFERENCE = re.compile(r"§\s*([0-9][0-9A-Za-z.\-]*)")

_TABLE_RULE = re.compile(r"^\|[\s\-|]+\|$")


def clause_order(ref: str) -> tuple[int, str]:
    """Document order for a clause number, so §9 sorts before §10 and §4 before §19.

    Plain string ordering reads as carelessness in a report somebody is using to
    decide what to fix first.
    """
    head = re.match(r"\d+", ref)
    return (int(head.group(0)) if head else 0, ref)


@dataclass(frozen=True, slots=True)
class TableShape:
    """One table's dimensions and header, which is what renumbering changes."""

    columns: int
    rows: int
    header: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Section:
    """One clause of a specification, addressable the way the code cites it."""

    section_id: str | None
    title: str
    level: int
    #: Content digest of the body, so an unchanged clause compares in one step.
    digest: str
    tables: tuple[TableShape, ...] = ()
    #: Every `§x` the body cites. `consistency` reads these.
    references: tuple[str, ...] = ()

    @property
    def key(self) -> str:
        """How a reader names it: the number where there is one, else the title."""
        return self.section_id or self.title


def _tables(body: Sequence[str]) -> tuple[TableShape, ...]:
    found: list[TableShape] = []
    header: tuple[str, ...] | None = None
    rows = 0
    for line in [*body, ""]:
        if _TABLE_RULE.match(line.strip()):
            continue
        if line.startswith("|") and line.rstrip().endswith("|"):
            cells = tuple(c.strip() for c in line.strip().strip("|").split("|"))
            if header is None:
                header = cells
            else:
                rows += 1
            continue
        if header is not None:
            found.append(TableShape(columns=len(header), rows=rows, header=header))
            header, rows = None, 0
    return tuple(found)


def sections(markdown: str) -> tuple[Section, ...]:
    """The document's clauses, in document order.

    One implementation serves all six scripts because one extractor produces
    all six. A heading with no clause number -- a title, a running head -- is
    kept and keyed on its text: dropping it would make the section following it
    look like a child of the wrong parent.
    """
    lines = markdown.splitlines()
    heads: list[tuple[int, int, str]] = []  # line index, level, text
    for index, line in enumerate(lines):
        match = _HEADING.match(line)
        if match:
            heads.append((index, len(match.group(1)), match.group(2).strip()))

    out: list[Section] = []
    for position, (index, level, text) in enumerate(heads):
        end = heads[position + 1][0] if position + 1 < len(heads) else len(lines)
        body = lines[index + 1 : end]
        numbered = _NUMBERED.match(text)
        section_id = numbered.group(1) if numbered else None
        title = numbered.group(2).strip() if numbered else text
        joined = "\n".join(body).strip()
        out.append(
            Section(
                section_id=section_id,
                title=title,
                level=level,
                digest=hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16],
                tables=_tables(body),
                references=tuple(
                    dict.fromkeys(r.rstrip(".-") for r in _REFERENCE.findall(joined))
                ),
            )
        )
    return tuple(out)


@dataclass(frozen=True, slots=True)
class SectionDiff:
    """What one revision did to the one before it."""

    added: tuple[Section, ...] = ()
    removed: tuple[Section, ...] = ()
    retitled: tuple[tuple[Section, Section], ...] = ()
    changed: tuple[tuple[Section, Section], ...] = ()
    unchanged: tuple[Section, ...] = ()
    #: Sections whose tables changed shape, with a sentence per table saying how.
    reshaped: dict[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        return not (self.added or self.removed or self.retitled or self.changed)

    def summary(self) -> str:
        if self.is_empty:
            return "No section changed."
        parts = [
            f"{len(self.added)} added",
            f"{len(self.removed)} removed",
            f"{len(self.retitled)} retitled",
            f"{len(self.changed)} changed",
        ]
        if self.reshaped:
            parts.append(f"{len(self.reshaped)} with a changed table shape")
        return ", ".join(parts) + f" ({len(self.unchanged)} unchanged)."


def _reshape_notes(before: Section, after: Section) -> tuple[str, ...]:
    """How this section's tables changed, stated so a reader can act on it."""
    notes: list[str] = []
    for index, (old, new) in enumerate(zip(before.tables, after.tables, strict=False), start=1):
        if old.columns != new.columns:
            gained = [c for c in new.header if c not in old.header]
            note = f"table {index}: {old.columns} columns -> {new.columns}"
            if gained:
                note += f", new: {', '.join(gained)}"
            # The trap: a column inserted anywhere but the end moves every
            # column after it, so a `column N` citation changes meaning.
            if gained and new.header[-len(gained) :] != tuple(gained):
                note += " (inserted, not appended -- later column numbers shift)"
            notes.append(note)
        elif old.header != new.header:
            notes.append(f"table {index}: same width, headers renamed")
        if old.rows != new.rows:
            notes.append(f"table {index}: {old.rows} rows -> {new.rows}")
    if len(before.tables) != len(after.tables):
        was, now = len(before.tables), len(after.tables)
        notes.append(
            f"{was} table{'' if was == 1 else 's'} -> {now} table{'' if now == 1 else 's'}"
        )
    return tuple(notes)


def compare(before: str, after: str) -> SectionDiff:
    """Section-level difference between two extractions of one script."""
    old = {s.key: s for s in sections(before)}
    new = {s.key: s for s in sections(after)}

    added = tuple(new[k] for k in new if k not in old)
    removed = tuple(old[k] for k in old if k not in new)
    retitled: list[tuple[Section, Section]] = []
    changed: list[tuple[Section, Section]] = []
    unchanged: list[Section] = []
    reshaped: dict[str, tuple[str, ...]] = {}

    for key, now in new.items():
        if key not in old:
            continue
        was = old[key]
        if was.title != now.title:
            retitled.append((was, now))
        if was.digest != now.digest:
            changed.append((was, now))
            notes = _reshape_notes(was, now)
            if notes:
                reshaped[key] = notes
        elif was.title == now.title:
            unchanged.append(now)

    return SectionDiff(
        added=added,
        removed=removed,
        retitled=tuple(retitled),
        changed=tuple(changed),
        unchanged=tuple(unchanged),
        reshaped=reshaped,
    )
