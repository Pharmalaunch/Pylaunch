"""What the run assumed, and what it wants a reviewer to look at.

Two lists, and the distinction between them is the whole point.

**Assumptions** are values this run produced that no input row states -- a
generated change room, a room sized from its zone's assumed range because it has
no equipment. They are disclosed because Appendix A must not understate what was
invented, but nobody has to act on them.

**Open items** are places where a reviewer's judgement is actually required: a
grade string the vocabulary could not read, two columns that disagree, a sharing
criterion presumed rather than decided, a room with no sourced pressure regime.
Appendix B is a work list.

Notes are grouped by *cause* and list their subjects, not the other way round. A
reviewer confirming cleaning-validation feasibility wants one entry naming the
eleven rooms it was presumed for, not eleven entries each naming one criterion.
The count of open items is then a count of decisions to make, which is a number
worth reading; per-room notes would make it a count of rooms, which is not.
"""

from __future__ import annotations

from collections.abc import Sequence

from pharma_layout.derive.sharing import Criterion, presumption_notes
from pharma_layout.model.entities import ProvenanceNote, Room, SharingDecision
from pharma_layout.model.enums import Confidence, RoomKind
from pharma_layout.model.sortkeys import PROVENANCE_ORDER
from pharma_layout.normalize.resolver import VocabularyReport

__all__ = ["assumption_notes", "open_item_notes"]

#: Room ids listed inline before the note switches to a count. Long enough to be
#: actionable in a printed appendix, short enough not to swamp the reason.
_MAX_SUBJECTS = 40

_GENERATED = {
    RoomKind.CHANGE: (
        "11",
        "change room(s) generated at cleanliness-scale boundaries in the ordered room "
        "sequence. One per distinct boundary, referenced by every room that crosses it.",
    ),
    RoomKind.QC_SUPPORT: (
        "16a",
        "fixed QC support room(s) generated once at facility level. They carry no "
        "Equipment Matrix linkage and are tagged ASSUMED.",
    ),
    RoomKind.UTILITY_SUPPORT: (
        "17a",
        "utility support room(s) generated at facility level, the conditional ones only "
        "because a row's Utility Requirements text referenced them.",
    ),
    RoomKind.DISPATCH: (
        "10",
        "Internal Dispatch room generated because no matrix row names one, and the spec "
        "requires it as a Room_ID distinct from Finished Goods Storage.",
    ),
}


def _subjects(rooms: Sequence[Room]) -> tuple[str, ...]:
    ids = tuple(sorted(room.room_id for room in rooms))
    return ids[:_MAX_SUBJECTS]


def assumption_notes(rooms: Sequence[Room]) -> tuple[ProvenanceNote, ...]:
    """Appendix A's run-specific half: what this run generated or defaulted."""
    notes: list[ProvenanceNote] = []

    for kind, (spec_ref, text) in _GENERATED.items():
        matching = [room for room in rooms if room.kind is kind]
        if matching:
            notes.append(
                ProvenanceNote(
                    tag=Confidence.ASSUMED,
                    spec_ref=spec_ref,
                    text=f"{len(matching)} {text}",
                    subjects=_subjects(matching),
                )
            )

    unsized = [
        room
        for room in rooms
        if room.dims_confidence is Confidence.ASSUMED and room.kind is RoomKind.MATRIX
    ]
    if unsized:
        notes.append(
            ProvenanceNote(
                tag=Confidence.ASSUMED,
                spec_ref="13c",
                text=f"{len(unsized)} matrix-derived room(s) have no equipment linkage, so their "
                "dimensions came from their zone's assumed range rather than from the "
                "three-component area formula.",
                subjects=_subjects(unsized),
            )
        )

    return tuple(sorted(notes, key=PROVENANCE_ORDER))


def open_item_notes(
    rooms: Sequence[Room],
    report: VocabularyReport,
    criteria: Sequence[Criterion],
) -> tuple[ProvenanceNote, ...]:
    """Appendix B: everything awaiting a reviewer decision."""
    notes: list[ProvenanceNote] = [
        ProvenanceNote(
            tag=Confidence.CONFLICT if entry.severity == "conflict" else Confidence.ASSUMED,
            spec_ref="21",
            text=f"{entry.field}: {entry.raw!r} resolved to "
            f"{entry.resolved_to or '(nothing)'} by rule {entry.rule_id}, "
            f"{entry.occurrences} occurrence(s). {entry.note}".strip(),
            subjects=entry.subjects[:_MAX_SUBJECTS],
        )
        for entry in report.open_items()
    ]

    decisions: list[tuple[str, SharingDecision]] = [
        (room.room_id, room.sharing) for room in rooms if room.sharing is not None
    ]
    notes.extend(
        ProvenanceNote(
            tag=Confidence.ASSUMED,
            spec_ref=criterion.spec_ref,
            text=f"Sharing criterion {criterion.id} ({criterion.title}) was presumed rather than "
            f"decided from the input for {len(subjects)} room(s). {criterion.note}",
            subjects=subjects[:_MAX_SUBJECTS],
        )
        for criterion, subjects in presumption_notes(decisions, criteria)
    )

    unsourced = [room for room in rooms if not room.pressure.is_sourced]
    if unsourced:
        notes.append(
            ProvenanceNote(
                tag=Confidence.ASSUMED,
                spec_ref="13a, 20, 21",
                text=f"{len(unsourced)} room(s) carry no sourced differential-pressure "
                "requirement. Flagged rather than defaulted to Ambient, which is a positive "
                "engineering statement and not a placeholder for silence.",
                subjects=_subjects(unsourced),
            )
        )

    quarantined = [room for room in rooms if room.is_quarantined]
    if quarantined:
        notes.append(
            ProvenanceNote(
                tag=Confidence.CONFLICT,
                spec_ref="21",
                text=f"{len(quarantined)} room(s) are quarantined: two input sources disagree "
                "and cannot both be honoured. The rest of the package is unaffected.",
                subjects=_subjects(quarantined),
            )
        )

    return tuple(sorted(notes, key=PROVENANCE_ORDER))
