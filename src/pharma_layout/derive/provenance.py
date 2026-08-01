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
from typing import Final

from pharma_layout.derive.sharing import Criterion, presumption_notes
from pharma_layout.model.entities import Equipment, ProvenanceNote, Room, SharingDecision
from pharma_layout.model.enums import Confidence, RoomKind
from pharma_layout.model.sortkeys import PROVENANCE_ORDER
from pharma_layout.normalize.resolver import VocabularyReport

__all__ = ["assumption_notes", "open_item_notes"]

#: Room ids listed inline before the note switches to a count. Long enough to be
#: actionable in a printed appendix, short enough not to swamp the reason.
_MAX_SUBJECTS = 40

#: The rule id :meth:`DimensionResolver.footprint_for` writes when no key in the
#: resolution chain matched. Named here rather than repeated as a literal,
#: because this string is the whole reason the note below exists: it was written
#: on every register row since the resolver was built and read by nothing.
_FOOTPRINT_FALLBACK: Final = "footprint.fallback"

#: Written where a row *did* state a footprint that could not be parsed. Kept
#: distinct from silence: a blank cell is a workbook that never carried the
#: column, and a cell reading ``"approx 2m"`` is somebody's intent that the
#: reader could not honour.
_FOOTPRINT_UNREADABLE: Final = "footprint.unreadable"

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


def _footprint_notes(equipment: Sequence[Equipment]) -> list[ProvenanceNote]:
    """Where a footprint did not come from the machine actually specified.

    Two causes, and they are different questions. A row that states a footprint
    the reader could not parse is somebody's intent gone astray -- one note, fix
    the cells. A category the table does not know is a gap in this generator's
    own estimates -- one note per category.

    One note per category rather than per item: the reviewer's task is to supply
    a footprint for a category, so twelve categories is twelve decisions where
    fifty-four items would be fifty-four lines saying the same thing.

    This is the note the schema has always promised -- *"every use is reported,
    because a silent fallback here would give a whole facility the same room
    size"* -- and never delivered. ``footprint_rule_id`` was written on every
    row and read by nothing, so a workbook whose category names the table does
    not know was sized entirely from one guessed footprint without the run
    saying a word. One supplied matrix has exactly that property, for all 114 of
    its rows.

    The fallback is named by its config key rather than by its value. A second
    place that renders a dimension is a second place that can disagree with
    `DimFormatter`, and the key is what a reviewer has to edit anyway.
    """
    unreadable = [item for item in equipment if item.footprint_rule_id == _FOOTPRINT_UNREADABLE]
    guessed = [item for item in equipment if item.footprint_rule_id == _FOOTPRINT_FALLBACK]

    notes: list[ProvenanceNote] = []
    if unreadable:
        notes.append(
            ProvenanceNote(
                tag=Confidence.ASSUMED,
                spec_ref="13c",
                text=f"{len(unreadable)} row(s) state a footprint the reader could not "
                "interpret, so those items fell back to the estimate by category. The column "
                "takes exactly two positive numbers -- `2.0 x 1.5 m` -- and refuses a third "
                "rather than guessing which two of length, width and height sit on the floor.",
                subjects=tuple(sorted({item.room_id for item in unreadable}))[:_MAX_SUBJECTS],
            )
        )

    if not guessed:
        return notes

    by_category: dict[str, list[str]] = {}
    for item in guessed:
        by_category.setdefault(item.category.strip() or "(blank)", []).append(item.room_id)

    notes += [
        ProvenanceNote(
            tag=Confidence.ASSUMED,
            spec_ref="13c",
            text=f"No footprint entry for equipment category {category!r}; {len(hits)} item(s) "
            "fell back to `dimensions.equipment_footprint_fallback`. Add the category to "
            "`dimensions.equipment_footprint` with its real footprint, or confirm the fallback "
            "is right for it.",
            subjects=tuple(sorted(set(hits)))[:_MAX_SUBJECTS],
        )
        for category, hits in sorted(by_category.items())
    ]

    if len(guessed) == len(equipment):
        # Nine near-identical complaints are a worse answer than one diagnosis.
        # A run where *nothing* matched is not a table with gaps in it; it is a
        # column holding something other than equipment types, and no addition
        # to the table will help until that is understood.
        notes.append(
            ProvenanceNote(
                tag=Confidence.ASSUMED,
                spec_ref="13c",
                text=f"All {len(equipment)} equipment item(s) took the fallback footprint: no "
                f"value in the Equipment Category column matched the footprint table, so every "
                f"room in this run was sized from the same guess. The column may hold process "
                f"groupings rather than equipment types -- {len(by_category)} distinct value(s) "
                f"were tried.",
            )
        )
    return notes


def open_item_notes(
    rooms: Sequence[Room],
    report: VocabularyReport,
    criteria: Sequence[Criterion],
    *,
    equipment: Sequence[Equipment],
) -> tuple[ProvenanceNote, ...]:
    """Appendix B: everything awaiting a reviewer decision.

    ``equipment`` is keyword-only and has no default. A default of ``()`` would
    make a caller that forgot it produce a silent, empty result -- which is the
    exact failure this parameter was added to end.
    """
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

    notes.extend(_footprint_notes(equipment))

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
