"""Gates over the model: overlap, traceability, dimension consistency.

Each returns evidence rather than a verdict. The framework decides PASS or FAIL
from whether every measurement holds, which is why a gate cannot assert its own
success.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import combinations

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.enums import RoomKind, Severity
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.render.canvas import RenderedSheet
from pharma_layout.validate.gate import Evidence, GateContext, gate

__all__: list[str] = []

#: Rooms generated at facility level have no matrix linkage by design, so the
#: traceability rule exempts them -- but only if they are also tagged, which is
#: what stops "untraceable and unlabelled" from passing.
_SUPPORT_KINDS = frozenset(
    {RoomKind.QC_SUPPORT, RoomKind.UTILITY_SUPPORT, RoomKind.CHANGE, RoomKind.DISPATCH}
)


def _model(ctx: GateContext) -> FacilityDataModel:
    assert isinstance(ctx.model, FacilityDataModel)
    return ctx.model


@gate(
    id="G01_ROOM_LAYOUT",
    title="Room Layout (zero overlap)",
    spec_ref="§19, §20.1, §25b",
    severity=Severity.BLOCKING,
    narrative="Spatial test over {rooms_tested} room rectangles returned "
    "{overlapping_pairs} intersections.",
)
def room_layout(ctx: GateContext) -> Sequence[Evidence]:
    """No two room cards may share interior area.

    Pairwise here because M0 places at most a few dozen rooms. P3 replaces the
    comparison with a spatial index to honour the spec's complexity bound, and
    keeps this brute-force version as the oracle the index is tested against --
    which is the right use for it, rather than shipping it.
    """
    model = _model(ctx)
    placements = model.placements()
    if not placements:
        return ()

    clashes = [
        f"{a.room_id}/{b.room_id}"
        for a, b in combinations(placements, 2)
        if a.rect.overlaps(b.rect)
    ]
    return (
        Evidence("rooms_tested", str(len(placements)), str(len(placements))),
        Evidence("overlapping_pairs", str(len(clashes)), "0", tuple(sorted(clashes))),
    )


@gate(
    id="G11_TRACEABILITY",
    title="Traceability",
    spec_ref="§20.11, §22",
    severity=Severity.BLOCKING,
    narrative="{traced_rooms} rooms carry a source record; {untraceable_rooms} are "
    "untraceable and unlabelled.",
)
def traceability(ctx: GateContext) -> Sequence[Evidence]:
    """Every room is either linked to a source record or tagged as support.

    The spec's phrasing is the useful part: no room may be untraceable *and*
    unlabelled at the same time. A utility room with no matrix rows is fine; an
    unexplained room with none is not.
    """
    model = _model(ctx)
    if not model.rooms:
        return ()

    orphans = [r.room_id for r in model.rooms if not r.records and r.kind not in _SUPPORT_KINDS]
    traced = sum(1 for r in model.rooms if r.records)
    return (
        Evidence("traced_rooms", str(traced), str(traced)),
        Evidence("untraceable_rooms", str(len(orphans)), "0", tuple(sorted(orphans))),
    )


@gate(
    id="G17_DIMENSION_CONSISTENCY",
    title="Room / Equipment Dimension Consistency",
    spec_ref="§20.17, §13a, §13c",
    severity=Severity.BLOCKING,
    narrative="{dimensions_compared} dimension strings on the drawing match the register "
    "character for character; {mismatches} differ.",
)
def dimension_consistency(ctx: GateContext) -> Sequence[Evidence]:
    """A dimension on a card must equal its register entry exactly.

    Structurally this passes today, because the card and the register call the
    same formatter on the same value. That is the point: the gate is the
    regression detector for the day somebody adds a round() in the renderer, or
    a second formatting path appears.
    """
    model = _model(ctx)
    formatter = ctx.formatter
    if not ctx.sheets or not model.rooms or formatter is None:
        return ()

    # Re-render each register value independently and compare it to the text
    # the card actually emitted. Reading the ledger rather than the renderer's
    # intent is what makes this a check and not a restatement.
    assert isinstance(formatter, DimFormatter)
    expected = {r.room_id: formatter.render(r.dims) for r in model.rooms}

    compared = 0
    mismatched: list[str] = []
    for sheet in (s for s in ctx.sheets if isinstance(s, RenderedSheet)):
        for entry in sheet.ledger:
            if entry.role != "ROOM_DIM":
                continue
            want = expected.get(entry.owner_id)
            if want is None:
                mismatched.append(f"{entry.owner_id or '(unowned)'}: no register entry")
                continue
            compared += 1
            if entry.text != want:
                mismatched.append(f"{entry.owner_id}: card {entry.text!r} != register {want!r}")

    tagged = {
        entry.owner_id
        for sheet in ctx.sheets
        if isinstance(sheet, RenderedSheet)
        for entry in sheet.ledger
        if entry.role == "ROOM_DIM"
    }
    missing = sorted(set(expected) - tagged)
    return (
        Evidence("dimensions_compared", str(compared), str(len(expected))),
        Evidence("mismatches", str(len(mismatched)), "0", tuple(sorted(mismatched))),
        Evidence("rooms_without_a_dimension_tag", str(len(missing)), "0", tuple(missing)),
    )


@gate(
    id="G13_SCALE_PERFORMANCE",
    title="Scale / performance",
    spec_ref="§20.13, §25b",
    severity=Severity.ADVISORY,
    narrative="{source_rows} source rows -> {rooms} rooms, {buildings} building(s), "
    "{sheets} sheet(s).",
)
def scale_performance(ctx: GateContext) -> Sequence[Evidence]:
    """Report what the run processed and confirm the declared ceilings hold."""
    model = _model(ctx)
    counts = model.counts
    config = ctx.config
    assert isinstance(config, ResolvedConfig)
    max_rooms = config.integer("limits.max_rooms")
    max_sheets = config.integer("limits.max_sheets")

    return (
        Evidence("source_rows", str(counts.source_rows), str(counts.source_rows)),
        Evidence("rooms", str(counts.rooms), str(counts.rooms)),
        Evidence("buildings", str(counts.buildings), str(counts.buildings)),
        Evidence("sheets", str(counts.sheets), str(counts.sheets)),
        Evidence("rooms_within_limit", str(counts.rooms <= max_rooms), "True"),
        Evidence("sheets_within_limit", str(counts.sheets <= max_sheets), "True"),
    )
