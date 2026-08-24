"""One wording for what a bound script is and what it costs, rendered twice.

The terminal and the page must not disagree about a specification. So neither
owns the sentences: this module returns them, `cli.py` prints them and `app.py`
serialises them -- the arrangement `run_summary` already uses, and for the same
reason. The library stays embeddable, and the two front ends stay in step by
construction rather than by review.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from pharma_layout.instructions.consistency import Consistency, check
from pharma_layout.instructions.coverage import Citation, Coverage, citations, coverage
from pharma_layout.instructions.diff import SectionDiff, clause_order, compare
from pharma_layout.instructions.registry import SLOTS, slot
from pharma_layout.instructions.store import InstructionStore, Revision

__all__ = ["SlotReport", "report_lines", "report_payload", "slot_lines", "slot_rows"]

#: How many entries to name before summarising. A migration produces hundreds of
#: stale citations, and a wall of them is not a report.
_NAMED = 12


@dataclass(frozen=True, slots=True)
class SlotReport:
    """Everything known about one slot's bound revision."""

    slot_id: str
    title: str
    bound: Revision
    coverage: Coverage
    consistency: Consistency
    previous: str = ""
    difference: SectionDiff | None = None
    #: Stale citations grouped by the file holding them, densest first: the
    #: order somebody actually works through them in.
    stale_by_file: tuple[tuple[str, int], ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, object]:
        """The shape the page renders."""
        payload: dict[str, object] = {
            "slot": self.slot_id,
            "title": self.title,
            "bound": self.bound.summary(),
            "coverage": {
                "summary": self.coverage.summary(),
                "covered": list(self.coverage.covered),
                "uncited": list(self.coverage.uncited),
                "stale_total": len(self.coverage.stale),
                "stale_by_file": [
                    {"file": name, "count": count} for name, count in self.stale_by_file
                ],
                "unattributed_total": len(self.coverage.unattributed),
            },
            "consistency": {
                "summary": self.consistency.summary(),
                "clean": self.consistency.is_clean,
                "dangling": [
                    {"ref": d.ref, "cited_in": d.cited_in} for d in self.consistency.dangling
                ],
                "duplicated": list(self.consistency.duplicated),
                "level_jumps": list(self.consistency.level_jumps),
                "external": list(self.consistency.external),
            },
        }
        if self.difference is not None:
            payload["diff"] = {
                "against": self.previous,
                "summary": self.difference.summary(),
                "added": [s.key for s in self.difference.added],
                "removed": [s.key for s in self.difference.removed],
                "changed": [s.key for s, _ in self.difference.changed],
                "reshaped": {k: list(v) for k, v in self.difference.reshaped.items()},
            }
        return payload


def slot_rows(store: InstructionStore) -> tuple[dict[str, object], ...]:
    """One record per slot: what governs it, and where that came from."""
    rows: list[dict[str, object]] = []
    for record in SLOTS:
        bound = store.bound(record.slot_id)
        rows.append(
            {
                **bound.summary(),
                "title": record.title,
                "governs": ", ".join(record.stages),
                "group": record.group or "",
                "held": len(store.revisions(record.slot_id)),
            }
        )
    return tuple(rows)


def slot_lines(store: InstructionStore) -> tuple[str, ...]:
    """The `instructions list` view."""
    where = {
        "bound": "bound here",
        "packaged": "committed ",
        "unbound": "not bound ",
    }
    lines = ["The six governing scripts, and what is bound to each:", ""]
    for row in slot_rows(store):
        source = str(row["source"])
        lines.append(
            f"  {row['slot']!s:8}  {row['title']!s:38}  "
            f"{where[source]}  {row['revision']}"
        )
        detail: list[str] = []
        if row["sections"]:
            detail.append(f"{row['sections']} sections")
        if row["bound_at"]:
            detail.append(f"bound {str(row['bound_at'])[:16]}")
        held = int(str(row["held"]))
        if held > 1:
            detail.append(f"{held} revisions held")
        if row["misfiled"]:
            detail.append(f"WARNING: reads like {row['looks_like']}")
        if detail:
            lines.append(f"  {'':8}  {'':38}  {' | '.join(detail)}")
    lines.extend(
        [
            "",
            "`committed` is the extraction shipped with this build. A bind is local to this",
            "machine until `pharmalayout instructions export` puts it in the repository.",
        ]
    )
    return tuple(lines)


def _previous(store: InstructionStore, slot_id: str, bound: Revision) -> Revision | None:
    """The revision this one replaced, where there is one to compare against."""
    held = [r for r in store.revisions(slot_id) if r.revision != bound.revision]
    return held[-1] if held else None


def _by_file(stale: tuple[Citation, ...]) -> tuple[tuple[str, int], ...]:
    counts: dict[str, int] = {}
    for citation in stale:
        name = citation.origin.split(":")[0]
        counts[name] = counts.get(name, 0) + 1
    return tuple(sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])))


def report_payload(
    store: InstructionStore,
    slot_id: str,
    src: Path,
    *,
    found: tuple[Citation, ...] | None = None,
) -> SlotReport:
    """Read one bound revision against itself, against the code, and against the last."""
    record = slot(slot_id)
    bound = store.bound(slot_id)
    harvest = citations(src) if found is None else found
    previous = _previous(store, slot_id, bound)
    return SlotReport(
        slot_id=slot_id,
        title=record.title,
        bound=bound,
        coverage=coverage(slot_id, bound.markdown, revision=bound.revision, found=harvest),
        consistency=check(bound.markdown),
        previous=previous.revision if previous else "",
        difference=compare(previous.markdown, bound.markdown) if previous else None,
        stale_by_file=_by_file(
            coverage(slot_id, bound.markdown, found=harvest).stale
        ),
    )


def report_lines(
    store: InstructionStore,
    slot_id: str,
    src: Path,
    *,
    found: tuple[Citation, ...] | None = None,
) -> tuple[str, ...]:
    """The `instructions report` view: what changed, what it covers, what it broke."""
    report = report_payload(store, slot_id, src, found=found)
    bound, cov, con = report.bound, report.coverage, report.consistency

    lines = [
        f"{report.title}  ({report.slot_id})",
        f"  revision {bound.revision or '-'}  from {bound.source}"
        + (f"  {bound.filename}" if bound.filename else ""),
        "",
    ]

    if bound.misfiled:
        lines.extend(
            [
                f"  WARNING  this document reads like {bound.looks_like}, not {report.slot_id}.",
                "           Bound anyway: an author may retitle their own script.",
                "",
            ]
        )

    if report.difference is not None:
        lines.append(f"Against revision {report.previous}: {report.difference.summary()}")
        for key, notes in sorted(
            report.difference.reshaped.items(), key=lambda pair: clause_order(pair[0])
        ):
            lines.extend(f"  §{key}  {note}" for note in notes)
        lines.append("")

    lines.append(f"Self-check (§23a): {con.summary()}")
    lines.extend(
        f"  §{d.ref} is cited in §{d.cited_in} and does not exist" for d in con.dangling[:_NAMED]
    )
    if con.external:
        lines.append(f"  outside this document (not defects): {', '.join(con.external)}")
    lines.append("")

    lines.append(f"Coverage: {cov.summary()}")
    if cov.uncited:
        shown = ", ".join(f"§{c}" for c in cov.uncited[:_NAMED])
        more = f" and {len(cov.uncited) - _NAMED} more" if len(cov.uncited) > _NAMED else ""
        lines.append(f"  nothing cites: {shown}{more}")
    if cov.stale:
        lines.append(f"  {len(cov.stale)} citations point at clauses this revision lacks:")
        lines.extend(f"  {count:>5}  {name}" for name, count in report.stale_by_file[:_NAMED])
    if cov.unattributed:
        lines.append(
            f"  {len(cov.unattributed)} citations name no script and no module could place them"
        )
    return tuple(lines)
