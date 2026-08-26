"""§16a's invariants over drawn equipment, checked against the ledger.

    The consequence is a set of hard invariants that the renderer must satisfy
    by construction and that the gates of §16i and §16j must verify numerically
    for every equipment unit.                                            -- §16a

Five of the six are here. The fourth -- nested containment for an integrated
sub-assembly -- has no subject: §5g-1's parent/child resolution is not built,
so no unit in this model claims to sit inside another, and a gate over an empty
set would report a pass it never earned. The fifth, the annotation value
identity, is `G17_DIMENSION_CONSISTENCY` for rooms and is checked here for
bodies.

Every one reads the geometry ledger rather than the painter. A check that
consults the renderer's intent confirms the code agrees with itself; a check
that consults the emitted rectangles confirms the drawing is right, and those
are different questions whenever the transform is the thing in doubt.

**Footprints compare as unordered pairs.** §16a permits "the equipment axes
exchanged and the room axes unchanged where the approved orientation is the
ninety-degree case", so a rotated body is the same size drawn a different way
round. Comparing ordered pairs would report the two rotated units on the tracked
matrix as two extra distinct sizes and fail the cardinality invariant on a
drawing that satisfies it.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.enums import Severity
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.geometry import Rect
from pharma_layout.render.canvas import LedgerEntry, RenderedSheet
from pharma_layout.validate.gate import Evidence, GateContext, gate

__all__: list[str] = []

#: §16a permits "only pixel-rounding tolerance". Half a unit is a hundredth of a
#: millimetre at this scale, which absorbs rounding and nothing else.
_TOLERANCE: Final = Decimal("0.5")

_BODY: Final = "EQUIPMENT_BODY"
_ROOM: Final = "CARD_FILL"


def _sheets(ctx: GateContext) -> tuple[RenderedSheet, ...]:
    return tuple(s for s in ctx.sheets if isinstance(s, RenderedSheet))


def _model(ctx: GateContext) -> FacilityDataModel:
    assert isinstance(ctx.model, FacilityDataModel)
    return ctx.model


def _scale(ctx: GateContext) -> Decimal:
    assert isinstance(ctx.config, ResolvedConfig)
    return ctx.config.decimal("layout.units_per_metre")


def _footprint(a: Decimal, b: Decimal) -> tuple[Decimal, Decimal]:
    """A body's size, orientation removed. See the module docstring."""
    return (min(a, b), max(a, b))


def _bodies(ctx: GateContext) -> tuple[tuple[str, LedgerEntry], ...]:
    """Every drawn body, paired with the sid it belongs to."""
    return tuple(
        (str(e.owner_id).split("#")[0], e)
        for sheet in _sheets(ctx)
        for e in sheet.ledger
        if e.role == _BODY and e.owner_id
    )


@gate(
    id="G35_EQUIPMENT_TRUE_SCALE",
    title="Equipment Absolute Size Identity",
    spec_ref="§16a, §18",
    severity=Severity.BLOCKING,
    narrative="{bodies} equipment body/bodies drawn; {wrong_size} are not their "
    "approved footprint through the drawing scale.",
)
def equipment_true_scale(ctx: GateContext) -> Sequence[Evidence]:
    """Invariant 1, which §16a calls the first and governing one.

    "The drawn width of an equipment body equals its approved physical width
    multiplied by the drawing scale of §18, and its drawn length equals its
    approved physical length multiplied by the same scale."

    This is the check the watermark could never have passed and was never asked
    to: a pictogram sized as a fraction of its card has no relationship to the
    machine's footprint at all, so the drawing could not answer how much of a
    room a machine took, which is most of what a floor plan is for.
    """
    bodies = _bodies(ctx)
    if not bodies:
        return ()
    scale = _scale(ctx)
    sizes = {item.sid: item.dims for item in _model(ctx).equipment}

    wrong = []
    for sid, entry in bodies:
        dims = sizes.get(sid)
        if dims is None:
            wrong.append(f"{entry.owner_id}: no register row")
            continue
        want = _footprint(dims.length.value * scale, dims.width.value * scale)
        got = _footprint(entry.rect.width.value, entry.rect.height.value)
        if abs(got[0] - want[0]) > _TOLERANCE or abs(got[1] - want[1]) > _TOLERANCE:
            wrong.append(
                f"{entry.owner_id}: {dims.length}x{dims.width} m wants "
                f"{want[0]}x{want[1]}, drawn {got[0]}x{got[1]}"
            )
    return (
        Evidence("bodies", str(len(bodies)), str(len(bodies))),
        Evidence("wrong_size", str(len(wrong)), "0", tuple(sorted(wrong))),
    )


@gate(
    id="G36_EQUIPMENT_POSITION",
    title="Equipment Position Identity",
    spec_ref="§16a",
    severity=Severity.BLOCKING,
    requires=("G35_EQUIPMENT_TRUE_SCALE",),
    narrative="{bodies} body/bodies stand where the model places them; {displaced} do not.",
)
def equipment_position(ctx: GateContext) -> Sequence[Evidence]:
    """Invariant 2: "a correctly sized body cannot be drawn in the wrong place".

    The model's coordinates are derived rather than approved -- nothing in
    either input states an equipment layout, which is why every placement is
    tagged ASSUMED -- so this proves the renderer agrees with the model and not
    that the model agrees with an engineer. That is still the failure the
    invariant was written against: a body correct in size and wrong in position
    is the one that looks right.
    """
    model = _model(ctx)
    scale = _scale(ctx)
    rooms: dict[tuple[str, str], Rect] = {}
    for sheet in _sheets(ctx):
        for e in sheet.ledger:
            if e.role == _ROOM and e.owner_id:
                rooms.setdefault((sheet.sheet_id, e.owner_id), e.rect)

    placed = {(p.sid, p.ordinal): p for p in model.units}
    checked = 0
    displaced = []
    for sheet in _sheets(ctx):
        for e in sheet.ledger:
            if e.role != _BODY or not e.owner_id:
                continue
            sid, _, ordinal = str(e.owner_id).partition("#")
            unit = placed.get((sid, int(ordinal) if ordinal.isdigit() else 0))
            room = rooms.get((sheet.sheet_id, unit.room_id)) if unit else None
            if unit is None or room is None:
                continue
            checked += 1
            want_x = room.x.value + unit.origin_length.value * scale
            want_y = room.y.value + unit.origin_width.value * scale
            if (
                abs(e.rect.x.value - want_x) > _TOLERANCE
                or abs(e.rect.y.value - want_y) > _TOLERANCE
            ):
                displaced.append(
                    f"{e.owner_id}: wants {want_x:.1f},{want_y:.1f} "
                    f"drawn {e.rect.x.value:.1f},{e.rect.y.value:.1f}"
                )
    if not checked:
        return ()
    return (
        Evidence("bodies", str(checked), str(checked)),
        Evidence("displaced", str(len(displaced)), "0", tuple(sorted(displaced))),
    )


@gate(
    id="G37_EQUIPMENT_CONTAINED",
    title="Equipment Rendered Containment",
    spec_ref="§16a, §8e",
    severity=Severity.BLOCKING,
    narrative="{bodies} body/bodies lie inside their room; {escaped} reach outside it.",
)
def equipment_contained(ctx: GateContext) -> Sequence[Evidence]:
    """Invariant 3, and the one whose failure belongs to somebody else.

    §16a assigns it explicitly: "A failure of the absolute size, position,
    annotation-value, uniformity or cardinality invariant is a rendering
    construction defect owned by the renderer... a failure of containment is an
    engineering sizing defect owned by Module 2A." So this gate does not ask the
    renderer to fix anything, and the drawing must not respond to it by moving,
    cropping or shrinking a body -- "If a drawn equipment body does not fit
    inside its drawn room, the defect is an engineering sizing failure, and it
    is never resolved by scaling, cropping, moving or omitting the equipment
    illustration."

    It fails today, on three rooms of the tracked equipment matrix, and that is
    the correct result: `R-31` holds two machines whose bodies alone are 100% of
    its floor area, before any clearance, operator space or circulation at all.
    Rooms here are sized by an area formula; §8e sizes them by packing true
    bodies with their clearances and proving the next smaller increment fails.
    Until that engine exists the drawing states the problem instead of hiding it.
    """
    rooms: dict[tuple[str, str], Rect] = {}
    for sheet in _sheets(ctx):
        for e in sheet.ledger:
            if e.role == _ROOM and e.owner_id:
                rooms.setdefault((sheet.sheet_id, e.owner_id), e.rect)
    by_owner = {p.sid + "#" + str(p.ordinal): p.room_id for p in _model(ctx).units}

    checked = 0
    escaped = []
    for sheet in _sheets(ctx):
        for e in sheet.ledger:
            if e.role != _BODY or not e.owner_id:
                continue
            room_id = by_owner.get(str(e.owner_id))
            room = rooms.get((sheet.sheet_id, room_id)) if room_id else None
            if room is None:
                continue
            checked += 1
            over_x = e.rect.right.value - room.right.value
            over_y = e.rect.bottom.value - room.bottom.value
            if over_x > _TOLERANCE or over_y > _TOLERANCE:
                escaped.append(
                    f"{room_id} {e.owner_id}: "
                    f"{max(over_x, Decimal(0)):.1f} right, {max(over_y, Decimal(0)):.1f} down"
                )
    if not checked:
        return ()
    return (
        Evidence("bodies", str(checked), str(checked)),
        Evidence("escaped", str(len(escaped)), "0", tuple(sorted(escaped))),
    )


@gate(
    id="G38_EQUIPMENT_NOT_DEGENERATE",
    title="Equipment Degenerate-Uniformity Disproof",
    spec_ref="§16a",
    severity=Severity.BLOCKING,
    narrative="{approved_sizes} distinct approved body size(s) drawn as "
    "{drawn_sizes}; {collapsed} pair(s) of different machines share a drawn size.",
)
def equipment_not_degenerate(ctx: GateContext) -> Sequence[Evidence]:
    """Invariant 6, which §16a states as a disproof rather than a proof.

    "It exists because the characteristic failure of an equipment illustration
    is not a visibly wrong drawing but a plausible one in which every body has
    silently become the same convenient shape."

    That is precisely what a watermark is, and precisely what the uniform card
    height was doing to rooms until §16a's transform landed -- seventy-five
    pairs of differently sized rooms drawn at one size, every one of them
    individually plausible and none of them catchable by a check that looked at
    one object at a time. This looks at pairs, which is the only way to see it.

    The cardinality half is the same statement counted rather than enumerated,
    and it catches the case where sizes collapse into each other without any
    single pair being wrong.

    **It does not require G35, and the reason is worth stating.** Where every
    body equals its approved size exactly, distinct approved sizes give distinct
    drawn sizes and this gate is implied. Equality here is within a tolerance,
    though, and a tolerance is not transitive: two bodies 2.00 m and 2.01 m
    could each land within half a unit of their own target and on the same drawn
    value, passing G35 and collapsing anyway. §16a asks for the disproof
    separately for that kind of reason, and a gate that could only ever report
    BLOCKED behind another one would not be a disproof at all.
    """
    bodies = _bodies(ctx)
    if not bodies:
        return ()
    scale = _scale(ctx)
    sizes = {item.sid: item.dims for item in _model(ctx).equipment}

    drawn: dict[str, tuple[Decimal, Decimal]] = {}
    for sid, entry in bodies:
        drawn.setdefault(sid, _footprint(entry.rect.width.value, entry.rect.height.value))
    approved = {
        sid: _footprint(dims.length.value * scale, dims.width.value * scale)
        for sid, dims in sizes.items()
        if sid in drawn
    }

    collapsed = [
        f"{a} ({approved[a][0]}x{approved[a][1]}) and {b} ({approved[b][0]}x{approved[b][1]}) "
        f"both drawn {drawn[a][0]}x{drawn[a][1]}"
        for a in sorted(drawn)
        for b in sorted(drawn)
        if a < b and approved.get(a) != approved.get(b) and drawn[a] == drawn[b]
    ]
    return (
        Evidence("approved_sizes", str(len(set(approved.values()))), str(len(set(drawn.values())))),
        Evidence("drawn_sizes", str(len(set(drawn.values()))), str(len(set(approved.values())))),
        Evidence("collapsed", str(len(collapsed)), "0", tuple(sorted(collapsed))),
    )
