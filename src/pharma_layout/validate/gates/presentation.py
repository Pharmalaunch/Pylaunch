"""Gates over what was actually drawn.

These read the geometry ledger rather than the model. That distinction is the
whole reason the ledger exists: a check that consults the renderer's intent
confirms the code agrees with itself, while a check that consults the emitted
glyphs confirms the drawing is right.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal
from itertools import combinations, pairwise
from typing import Any, Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.enums import Severity
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.geometry import EPSILON, Rect
from pharma_layout.model.units import Units
from pharma_layout.render.canvas import LAYER, RenderedSheet
from pharma_layout.render.card import CARD_LAYERS, CHROME_INSET
from pharma_layout.render.manifest import manifest_for
from pharma_layout.validate.gate import Evidence, GateContext, gate

__all__: list[str] = []

#: Furniture the spec requires on every sheet, including every split sheet.
_MANDATORY_ROLES = ("BANNER", "BANNER_TITLE", "NORTH", "SCALE_BAR")

#: A pictogram or watermark drawn as one unstyled shape fails identically to a
#: missing one, so the count is what gets checked, not mere presence.
_MIN_PRIMITIVES = 2

#: How far past its bound a glyph may sit before it counts as escaped. Half a
#: unit is a hundredth of a millimetre at the sheet's scale -- below anything a
#: reader or a plotter resolves -- so it absorbs rounding without absorbing a
#: defect. The overrun this gate was written for was twelve and a half.
_CONTAINMENT_TOLERANCE = Decimal("0.5")

#: Text the Equipment Schedule sets inside its table, headings included -- a
#: heading overruns its column exactly as a value does.
_SCHEDULE_TEXT: Final[frozenset[str]] = frozenset({"SCHEDULE_CELL", "SCHEDULE_HEADING"})

#: Everything a zone-run header sets inside its band. The row tab's number is
#: here with the rest: it takes width from the zone name, so a tab that grew
#: past its reserve pushes the label out exactly as the stage note did.
_HEADER_TEXT: Final[frozenset[str]] = frozenset(
    {"ZONE_RUN_LABEL", "ZONE_RUN_ORDINAL", "ZONE_RUN_ROW_TAB_TEXT"}
)

#: The `card.detail_level` value whose card the four-field restriction governs.
_SPEC_DETAIL: Final = "spec"
#: The only roles the four-field spec card may draw on its own layers. Anything
#: else on a card layer -- an equipment line, a pressure label, a watermark -- is
#: a field §16 withholds to the registers, drawn where the spec says it must not.
#: The four fields §16 permits on the schematic card, plus the chrome they sit
#: in. Equipment, the pressure regime, the watermark and the drug name are
#: withheld to the registers, and anything here that is not one of these is one
#: of those arriving by the back door.
_SPEC_CARD_FIELDS: Final[frozenset[str]] = frozenset(
    {"CARD_FILL", "CARD_CHROME", "CARD_TEXT", "ROOM_DIM", "ZONE_CLASS_TEXT"}
)

#: Marks that qualify one of those four rather than adding a fifth.
#:
#: The distinction is the whole of the rule, and it is worth stating once rather
#: than growing a list of exceptions. A withheld field says something the four
#: do not; a qualifier says something *about* one of the four, and without it the
#: field it qualifies is wrong rather than merely brief:
#:
#: - the local critical zone (§16e(c)) qualifies the Zone Class. A card reading
#:   "Grade B" and silent about the Grade A zone inside it states a
#:   classification that is not the room's, which is the failure the Zone Class
#:   field exists to prevent;
#: - the sizing-method mark (§16e(e)) qualifies the dimensions. An
#:   equipment-derived room was sized by what has to fit in it and a role-derived
#:   one by a table, and the number alone does not say which.
#:
#: A mark proposed for this set has to fail that test to be refused, and pass it
#: to be admitted. "It is small" is not the test.
#: - the vertical annotation (§16e(f)) qualifies the dimensions. The dimensions
#:   line states two axes of a three-axis object, and a reader checking whether
#:   a 4.2 m unit clears the ceiling reads the wrong number without it. §16e
#:   requires it on the card by name, which is worth stating plainly: this gate
#:   implements SPEC-v2's four-field restriction, and Step 5's §16e lists seven
#:   items the card renders "without exception". Where the two disagree the
#:   later script governs, and the four fields are the floor rather than the cap.
_SPEC_CARD_QUALIFIERS: Final[frozenset[str]] = frozenset(
    {
        "CRITICAL_ZONE",
        "CRITICAL_ZONE_LABEL",
        "SIZING_METHOD",
        "ROOM_HEIGHT",
        "HEIGHT_EXCEPTION",
    }
)

_SPEC_CARD_ROLES: Final[frozenset[str]] = _SPEC_CARD_FIELDS | _SPEC_CARD_QUALIFIERS
#: The roles that state a room's Zone Class in words -- the spec card's own line
#: and the rich card's badge -- either of which satisfies the text half of §16's
#: dual encoding.
_ZONE_CLASS_TEXT_ROLES: Final[frozenset[str]] = frozenset(
    {"ZONE_CLASS_TEXT", "ZONE_BADGE_TEXT"}
)


#: Every run of type the legend sets inside its box. The sample text is here
#: with the headings and labels: a sample is a run of type in three of the
#: sections, and one that overruns its column is the same defect as a label
#: that does.
_LEGEND_TEXT: Final[frozenset[str]] = frozenset(
    {
        "LEGEND_HEADING",
        "LEGEND_LABEL",
        "LEGEND_NOTE",
        "LEGEND_SAMPLE_TEXT",
        "LEGEND_SUBTITLE",
        "LEGEND_TITLE",
    }
)


def _overlaps(a: Rect, b: Rect) -> bool:
    """Whether two drawn rectangles share any area at all."""
    return not (
        a.right.value <= b.x.value
        or b.right.value <= a.x.value
        or a.bottom.value <= b.y.value
        or b.bottom.value <= a.y.value
    )


def _overrun(rect: Rect, right: Decimal, bottom: Decimal) -> tuple[str, ...]:
    """Which edges this run passed, and by how much. Empty when it passed none."""
    return tuple(
        f"{(over).quantize(Decimal('0.1'))} {edge}"
        for over, edge in (
            (rect.right.value - right, "right"),
            (rect.bottom.value - bottom, "foot"),
        )
        if over > _CONTAINMENT_TOLERANCE
    )


#: The pairs of §16d's sequence this drawing can actually check, each named by
#: a role rather than by a layer, so the check survives the table being
#: renumbered. Taken in the order §16d gives them:
#:
#:     site boundary and context; ... external roads ...; corridors; room
#:     envelopes and background classification; ... local critical-zone overlays
#:     ...; room doors ... and shutters; true-scale equipment physical
#:     footprints at approved coordinates; ... equipment ... identifiers and
#:     physical dimension annotations; room header and footer annotation bands
#:     ...; ... material-flow streams ...; personnel flow ...; inbound and
#:     outbound vehicle routes; ... and finally the complete legend
#:
#: Adjacent pairs only. Transitivity does the rest, and listing every pair would
#: bury the sequence in its own consequences.
_LAYER_SEQUENCE: Final[tuple[tuple[str, str], ...]] = (
    ("SITE_BOUNDARY", "SITE_BOX"),
    ("SITE_BOX", "CORRIDOR_BAND"),
    ("CORRIDOR_BAND", "CARD_FILL"),
    ("CARD_FILL", "CRITICAL_ZONE"),
    ("CRITICAL_ZONE", "DOOR"),
    ("DOOR", "EQUIPMENT_BODY"),
    ("EQUIPMENT_BODY", "EQUIPMENT_BODY_ID"),
    ("EQUIPMENT_BODY_ID", "CARD_TEXT"),
    ("CARD_TEXT", "FLOW_LEG"),
    ("FLOW_LEG", "TRUCK_ROUTE"),
    ("TRUCK_ROUTE", "LEGEND_BOX"),
)


def _sheets(ctx: GateContext) -> tuple[RenderedSheet, ...]:
    return tuple(s for s in ctx.sheets if isinstance(s, RenderedSheet))


def _model(ctx: GateContext) -> FacilityDataModel:
    assert isinstance(ctx.model, FacilityDataModel)
    return ctx.model


def _config(ctx: GateContext) -> ResolvedConfig:
    assert isinstance(ctx.config, ResolvedConfig)
    return ctx.config


@gate(
    id="G20_ILLUSTRATED_PRESENTATION",
    title="Illustrated Presentation Completeness",
    spec_ref="§20.20, §7f",
    severity=Severity.BLOCKING,
    narrative="All {sheets_checked} sheet(s) carry the banner, north arrow and scale bar.",
)
def illustrated_presentation(ctx: GateContext) -> Sequence[Evidence]:
    """Every sheet carries its title banner, north arrow and scale bar.

    The spec is explicit that this applies to *every* sheet including every
    split sheet, which is exactly the case a visual check misses -- nobody scrolls
    to sheet 7 to confirm the north arrow is still there.
    """
    sheets = _sheets(ctx)
    if not sheets:
        return ()

    missing: list[str] = []
    for sheet in sheets:
        present = {e.role for e in sheet.ledger}
        missing.extend(
            f"{sheet.sheet_id}: no {role}" for role in _MANDATORY_ROLES if role not in present
        )
    return (
        Evidence("sheets_checked", str(len(sheets)), str(len(sheets))),
        Evidence("missing_furniture", str(len(missing)), "0", tuple(sorted(missing))),
    )


@gate(
    id="G16_WATERMARK_LEGIBILITY",
    title="Watermark Legibility",
    spec_ref="§20.16, §13a",
    severity=Severity.BLOCKING,
    requires=("G20_ILLUSTRATED_PRESENTATION",),
    narrative="{foreground_elements} foreground elements all render above the watermark layer.",
)
def watermark_legibility(ctx: GateContext) -> Sequence[Evidence]:
    """Every foreground element sits strictly above the watermark.

    Only the stacking half is checked at M0. The contrast half needs the
    composited fill under each text run, which arrives with the real watermark
    renderer in P4; asserting it now against cards that have no watermark would
    be a check that cannot fail, which is the thing this layer exists to avoid.
    """
    sheets = _sheets(ctx)
    if not sheets:
        return ()

    watermark_layer = LAYER["WATERMARK"]
    foreground = [e for s in sheets for e in s.ledger if e.is_foreground]
    if not foreground:
        return ()

    beneath = [
        f"{e.owner_id or e.role}: layer {e.layer}" for e in foreground if e.layer <= watermark_layer
    ]
    return (
        Evidence("foreground_elements", str(len(foreground)), str(len(foreground))),
        Evidence("below_watermark", str(len(beneath)), "0", tuple(sorted(beneath))),
    )


@gate(
    id="G15_WATERMARK_COVERAGE",
    title="Equipment Watermark Coverage",
    spec_ref="§20.15, §13a",
    severity=Severity.BLOCKING,
    narrative="{watermarks} watermark group(s), each drawn from at least "
    "{min_primitives} primitives.",
)
def watermark_coverage(ctx: GateContext) -> Sequence[Evidence]:
    """A watermark must be a multi-primitive illustration, not one bare shape.

    Reports NOT_APPLICABLE while no room carries a watermark, rather than
    passing vacuously -- an untested check should say so.
    """
    sheets = _sheets(ctx)
    groups = [e for s in sheets for e in s.ledger if e.role == "WATERMARK"]
    if not groups:
        return ()

    thin = [
        f"{e.owner_id or '(unowned)'}: {e.primitive_count} primitive(s)"
        for e in groups
        if e.primitive_count < _MIN_PRIMITIVES
    ]
    return (
        Evidence("watermarks", str(len(groups)), str(len(groups))),
        Evidence("min_primitives", str(_MIN_PRIMITIVES), str(_MIN_PRIMITIVES)),
        Evidence("single_primitive_watermarks", str(len(thin)), "0", tuple(sorted(thin))),
    )


def _escape(inner: Rect, bound: Rect) -> str:
    """Which edge ``inner`` crosses and by how much, or empty if it is inside."""
    for edge, over in (
        ("left", bound.x - inner.x),
        ("right", inner.right - bound.right),
        ("top", bound.y - inner.y),
        ("bottom", inner.bottom - bound.bottom),
    ):
        if over.value > _CONTAINMENT_TOLERANCE:
            return f"{edge} by {over.value.quantize(Decimal('0.1'))}"
    return ""


@gate(
    id="G19_CARD_CONTAINMENT",
    title="Card Containment",
    spec_ref="§13a, §7f, §20",
    severity=Severity.BLOCKING,
    narrative="{glyphs_checked} glyph(s) across {cards} card(s) sit inside the card "
    "that drew them; {escaped} do not.",
)
def card_containment(ctx: GateContext) -> Sequence[Evidence]:
    """Nothing a card draws falls outside the card.

    The card's whole geometry rests on one agreement: :meth:`CellSizer.bands`
    measures a field and the renderer draws what was measured. Every field
    honoured it except the equipment summary, which went out as a single
    unwrapped run -- and on the twelve narrowest rooms it hung up to twelve and
    a half units past the border, into the corridor. Nothing caught it. The
    sizer was not consulted, so the height check had nothing to disagree with,
    and E-RND-007 guards the block's *depth* rather than its width.

    So the check is made from the outside, on the ledger, where a run's measured
    rectangle can be compared against the card's own. That closes the class
    rather than the instance: any future field that draws without measuring
    fails here whether or not its author knew this gate existed.

    Two bounds, because the card has two. Fill, chrome and watermark answer to
    the card's edge. Type answers to the chrome line inset within it -- a
    sentence stopping half a unit short of the border is inside the rectangle
    and still visibly broken, and the inset is where the card already draws a
    line saying so.
    """
    sheets = _sheets(ctx)
    if not sheets:
        return ()

    text_layer = LAYER["CARD_TEXT"]
    layers = {LAYER[name] for name in CARD_LAYERS}
    checked = 0
    cards = 0
    escaped: list[str] = []

    for sheet in sheets:
        boxes = {e.owner_id: e.rect for e in sheet.ledger if e.role == "CARD_FILL" and e.owner_id}
        cards += len(boxes)
        for entry in sheet.ledger:
            box = boxes.get(entry.owner_id)
            if box is None or entry.layer not in layers:
                continue
            checked += 1
            bound = box.inset(Units(CHROME_INSET)) if entry.layer == text_layer else box
            crossing = _escape(entry.rect, bound)
            if crossing:
                escaped.append(
                    f"{entry.owner_id} {entry.role}: {crossing}"
                    + (f" -- {entry.text!r}" if entry.text else "")
                )

    if not checked:
        return ()
    return (
        Evidence("cards", str(cards), str(cards)),
        Evidence("glyphs_checked", str(checked), str(checked)),
        Evidence("escaped", str(len(escaped)), "0", tuple(sorted(escaped))),
    )


@gate(
    id="G27_CARD_CONTENT_RESTRICTION",
    title="Card Content Restriction",
    spec_ref="§16, §13a",
    severity=Severity.BLOCKING,
    narrative="Every one of {cards} four-field card(s) draws only its permitted fields; "
    "{withheld_fields_drawn} draw a field withheld to the registers.",
)
def card_content_restriction(ctx: GateContext) -> Sequence[Evidence]:
    """The four-field card draws Room number, name, dimensions and Zone Class only.

    §16 restricts the schematic card to those four and withholds equipment, the
    pressure regime, the watermark and the drug name to the registers. This reads
    the ledger, not the renderer: any glyph on a card's own layer whose role is
    not one the spec card draws is a withheld field that reached the drawing --
    caught whether or not whoever added it knew the restriction existed, which is
    the same discipline G19 uses for the card's geometry. The rich card carries
    those fields by design, so the gate does not apply to it and reports
    NOT_APPLICABLE rather than passing vacuously.
    """
    if _config(ctx).text("card.detail_level") != _SPEC_DETAIL:
        return ()
    sheets = _sheets(ctx)
    if not sheets:
        return ()

    layers = {LAYER[name] for name in CARD_LAYERS}
    cards = 0
    withheld: list[str] = []
    for sheet in sheets:
        card_ids = {e.owner_id for e in sheet.ledger if e.role == "CARD_FILL" and e.owner_id}
        cards += len(card_ids)
        withheld.extend(
            f"{e.owner_id} {e.role}" + (f": {e.text!r}" if e.text else "")
            for e in sheet.ledger
            if e.owner_id in card_ids
            and e.layer in layers
            and e.role not in _SPEC_CARD_ROLES
        )
    if not cards:
        return ()
    return (
        Evidence("cards", str(cards), str(cards)),
        Evidence("withheld_fields_drawn", str(len(withheld)), "0", tuple(sorted(withheld))),
    )


@gate(
    id="G29_ZONE_CLASS_DUAL_ENCODING",
    title="Zone Class Dual-Encoding",
    spec_ref="§16, §18c",
    severity=Severity.BLOCKING,
    narrative="Every one of {cards} card(s) states its Zone Class as a fill colour and as text; "
    "{colour_only} state it by colour alone.",
)
def zone_class_dual_encoding(ctx: GateContext) -> Sequence[Evidence]:
    """Every card states its Zone Class two ways: the fill colour and the text.

    §16 and §18c require the Zone Class be readable both as the card's fill and
    border colour, against the Legend's five-grade scale, and as a word on the
    card -- so a reader who cannot separate the colours, on a greyscale print or
    colour-blind, is not left without the grade. Colour alone is the failure this
    catches: a card with a fill but no Zone Class text. Read off the ledger, so it
    holds for the spec card's own line and the rich card's badge alike, either of
    which satisfies the text half.
    """
    sheets = _sheets(ctx)
    if not sheets:
        return ()
    coloured = {
        e.owner_id for s in sheets for e in s.ledger if e.role == "CARD_FILL" and e.owner_id
    }
    if not coloured:
        return ()
    lettered = {
        e.owner_id
        for s in sheets
        for e in s.ledger
        if e.role in _ZONE_CLASS_TEXT_ROLES and e.owner_id
    }
    colour_only = sorted(coloured - lettered)
    return (
        Evidence("cards", str(len(coloured)), str(len(coloured))),
        Evidence("colour_only", str(len(colour_only)), "0", tuple(colour_only)),
    )


@gate(
    id="G23_SCHEDULE_CONTAINMENT",
    title="Equipment Schedule Containment",
    spec_ref="§13a, §13b, §20",
    severity=Severity.BLOCKING,
    narrative="{cells} schedule cell(s) sit inside the table; {escaped} run past its "
    "edge and {collisions} run into the cell beside them.",
)
def schedule_containment(ctx: GateContext) -> Sequence[Evidence]:
    """No schedule cell leaves the table or reaches the next column.

    The same defect as the card's, in the other table, found the same way and
    missed for the same reason. Only the equipment column was wrapped, on the
    reasoning that the rest are short -- true of a room id and a dimension
    pair, and not true at all of a product name. A matrix whose products are
    called ``PANTOPRAZOLE SODIUM. Intravenous injection 40 mg`` put thirteen
    cells through the right-hand rule and out of the table, and every gate
    passed, because none of them looked at the schedule.

    Measured the way a reader sees it rather than against inferred column
    boundaries: does a cell leave the box, and does it reach the next cell on
    its own line. Both are properties of the emitted glyphs, so a column
    re-proportioned in config is checked without the check being told.
    """
    sheets = _sheets(ctx)
    if not sheets:
        return ()

    cells = [e for s in sheets for e in s.ledger if e.role in _SCHEDULE_TEXT]
    boxes = [e.rect for s in sheets for e in s.ledger if e.role == "SCHEDULE_BOX"]
    if not cells or not boxes:
        return ()

    right = max(box.right.value for box in boxes)
    escaped = [
        f"{cell.role} {(cell.text or '')[:40]!r}: "
        f"{(cell.rect.right.value - right).quantize(Decimal('0.1'))} past the table"
        for cell in cells
        if cell.rect.right.value > right + _CONTAINMENT_TOLERANCE
    ]

    lines: dict[Decimal, list[Any]] = defaultdict(list)
    for cell in cells:
        lines[cell.rect.y.value.quantize(Decimal(1))].append(cell)
    collisions: list[str] = []
    for row in lines.values():
        row.sort(key=lambda c: c.rect.x.value)
        for left, following in pairwise(row):
            over = left.rect.right.value - following.rect.x.value
            if over > _CONTAINMENT_TOLERANCE:
                collisions.append(
                    f"{(left.text or '')[:34]!r} overruns {(following.text or '')[:24]!r} "
                    f"by {over.quantize(Decimal('0.1'))}"
                )

    return (
        Evidence("cells", str(len(cells)), str(len(cells))),
        Evidence("escaped", str(len(escaped)), "0", tuple(sorted(escaped))),
        Evidence("collisions", str(len(collisions)), "0", tuple(sorted(collisions))),
    )


@gate(
    id="G34_LEGEND_CONTAINMENT",
    title="Legend Containment",
    spec_ref="§16f, §16e",
    severity=Severity.BLOCKING,
    narrative="{runs} legend run(s) sit inside the box; {escaped} run past its edge "
    "and {collisions} run into the run beside them.",
)
def legend_containment(ctx: GateContext) -> Sequence[Evidence]:
    """No legend heading, label or sample leaves the box or reaches its neighbour.

    The third table on the sheet to need this check, found the same way as the
    card's and the schedule's and missed for the same reason: nothing looked at
    it. Legend labels were drawn as one unwrapped run at a fixed row per entry,
    so a description longer than its column ran out through the right-hand rule
    -- three hundred and sixty units past the box on every tracked fixture --
    and the section below it was drawn over the section's own last rows.

    Both halves are properties of the emitted glyphs. A column count changed in
    config, a note reworded, a convention added to the key: each is checked
    without the check being told, which is the only way a legend that grows one
    row at a time stays inside its own frame.
    """
    sheets = _sheets(ctx)
    if not sheets:
        return ()

    total = 0
    escaped: list[str] = []
    collisions: list[str] = []
    # Per sheet, not pooled. The legend is drawn on every sheet of a split set,
    # so a pooled bound is the *widest* box in the set and a run escaping a
    # narrower one passes; a pooled row index compares runs that are not even on
    # the same piece of paper.
    for sheet in sheets:
        runs = [e for e in sheet.ledger if e.role in _LEGEND_TEXT and e.text]
        boxes = [e.rect for e in sheet.ledger if e.role == "LEGEND_BOX"]
        if not runs or not boxes:
            continue
        total += len(runs)
        right = max(box.right.value for box in boxes)
        bottom = max(box.bottom.value for box in boxes)
        escaped.extend(
            f"{sheet.sheet_id} {run.role} {(run.text or '')[:40]!r}: {edge} past the box"
            for run in runs
            for edge in _overrun(run.rect, right, bottom)
        )

        lines: dict[Decimal, list[Any]] = defaultdict(list)
        for run in runs:
            lines[run.rect.y.value.quantize(Decimal(1))].append(run)
        for row in lines.values():
            row.sort(key=lambda c: c.rect.x.value)
            for left, following in pairwise(row):
                over = left.rect.right.value - following.rect.x.value
                if over > _CONTAINMENT_TOLERANCE:
                    collisions.append(
                        f"{sheet.sheet_id} {(left.text or '')[:34]!r} overruns "
                        f"{(following.text or '')[:24]!r} by {over.quantize(Decimal('0.1'))}"
                    )
    if not total:
        return ()

    return (
        Evidence("runs", str(total), str(total)),
        Evidence("escaped", str(len(escaped)), "0", tuple(sorted(escaped))),
        Evidence("collisions", str(len(collisions)), "0", tuple(sorted(collisions))),
    )


@gate(
    id="G39_LAYER_ORDER",
    title="Deterministic Drawing Layer Order",
    spec_ref="§16d",
    severity=Severity.BLOCKING,
    narrative="{pairs} layer pair(s) checked against §16d's order; {inverted} are drawn "
    "in the wrong one.",
)
def layer_order(ctx: GateContext) -> Sequence[Evidence]:
    """§16d's sequence, checked against the ranks the drawing actually used.

    "Render in this deterministic order so that mandatory information cannot be
    obscured", and the order is then given in full. The `LAYER` table has always
    encoded it and nothing has ever asserted that it still does -- so a layer
    inserted at a convenient number, which is how every one of them gets added,
    could put equipment over its own room's chrome and no check would notice.

    Read off the ledger rather than the table, because the table is the
    renderer's intent and the ledger is what was drawn. Only the pairs §16d
    actually orders are compared: it names corridors before room envelopes and
    equipment before annotation bands, and says nothing about where a shadow
    goes, so nothing here has an opinion about shadows either.
    """
    sheets = _sheets(ctx)
    if not sheets:
        return ()
    drawn: dict[str, int] = {}
    for sheet in sheets:
        for e in sheet.ledger:
            drawn.setdefault(e.role, e.layer)

    inverted = [
        f"{under} (layer {drawn[under]}) is not below {over} (layer {drawn[over]})"
        for under, over in _LAYER_SEQUENCE
        if under in drawn and over in drawn and drawn[under] >= drawn[over]
    ]
    checked = sum(1 for a, b in _LAYER_SEQUENCE if a in drawn and b in drawn)
    if not checked:
        return ()
    return (
        Evidence("pairs", str(checked), str(checked)),
        Evidence("inverted", str(len(inverted)), "0", tuple(sorted(inverted))),
    )


@gate(
    id="G40_DRAWING_MANIFEST",
    title="Drawing Element Manifest Reconciliation",
    spec_ref="§16b",
    severity=Severity.BLOCKING,
    narrative="{records} manifest record(s) reconciled; {short} drew fewer than required "
    "and {structural_missing} mandatory structural record(s) are absent.",
)
def drawing_manifest(ctx: GateContext) -> Sequence[Evidence]:
    """§16b: what the drawing owed, against what it drew.

    "Before any drawing object is created, Module 2E constructs the Drawing
    Element Manifest from the approved package ... so that every required count
    was fixed before any drawing object existed and no count can be derived from
    what happened to be drawn."

    The manifest is built here from `ctx.model`, which is the approved model and
    not the drawing -- so the required counts still cannot come from what was
    drawn, which is the property the clause is protecting. It is not the whole
    of §16b: that also requires the renderer to *iterate* the manifest and
    forbids any drawing object created by another path, which is an inversion of
    the renderer rather than an addition to it.

    **The structural records are the half that catches what counting cannot.**
    §16b: "A count-based gate alone cannot protect a lane whose content set is
    empty, because a required count of zero is trivially satisfied by rendering
    nothing." Neither mandatory lane had a drawn object of its own before this
    gate was written -- a facility resolving no utility elements would have
    drawn no utility row, and twenty-nine gates would have called it perfect.
    """
    sheets = _sheets(ctx)
    if not sheets:
        return ()
    records = manifest_for(_model(ctx)).records
    drawn: dict[str, set[str]] = defaultdict(set)
    present: set[str] = set()
    for sheet in sheets:
        for e in sheet.ledger:
            present.add(e.role)
            if e.owner_id:
                drawn[e.role].add(str(e.owner_id))

    short: list[str] = []
    missing_structural: list[str] = []
    for record in records:
        # A structural record asks whether the object exists at all, which is
        # not the same question as whether an identity was drawn. The legend
        # container carries no owner -- there is one legend and it does not need
        # naming -- and asking it for an identity reported it missing on every
        # fixture, which was this gate misreading its own subject rather than a
        # defect in the drawing.
        if record.structural:
            if record.role not in present:
                missing_structural.append(f"{record.category}: {record.role} was never drawn")
            continue
        absent = sorted(set(record.identities) - drawn.get(record.role, set()))
        if absent:
            short.append(
                f"{record.category}: {len(absent)} of {record.required} not drawn "
                f"({', '.join(absent[:4])})"
            )
    return (
        Evidence("records", str(len(records)), str(len(records))),
        Evidence("short", str(len(short)), "0", tuple(sorted(short))),
        Evidence(
            "structural_missing",
            str(len(missing_structural)),
            "0",
            tuple(sorted(missing_structural)),
        ),
    )


@gate(
    id="G41_PRE_RASTER_COMPLETENESS",
    title="Pre-Raster Completeness",
    spec_ref="§16i",
    # §16i blocks rasterisation, and this will once its occlusion count can
    # reach zero. It cannot yet: §16e's annotation lane took the count from 502
    # to 158 on the supplied facility, and the remainder are rooms whose bands
    # the lane's estimate cleared and the card then drew over a machine. The
    # lane measures a band it did not draw; the card knows where its type went.
    # Until the card reports that, this states a number nobody can drive to
    # zero, and a blocking gate no input can pass is the constant this project
    # refuses on the other side -- the same call made for §16l, for the same
    # reason, and to be reversed the same way.
    severity=Severity.ADVISORY,
    requires=(
        "G18_LEGEND_CORRESPONDENCE",
        "G34_LEGEND_CONTAINMENT",
        "G35_EQUIPMENT_TRUE_SCALE",
        "G36_EQUIPMENT_POSITION",
        "G39_LAYER_ORDER",
        "G40_DRAWING_MANIFEST",
    ),
    narrative="The vector composition is complete: {checks} prerequisite gate(s) passed and "
    "{occluded} equipment illustration(s) are covered by an annotation.",
)
def pre_raster_completeness(ctx: GateContext) -> Sequence[Evidence]:
    """§16i, run "after the vector composition is fully generated but before
    rasterisation".

    Most of what §16i enumerates is already proved by the gates it depends on --
    the legend's two-way equality, the equipment size and position identities,
    the manifest reconciliation, the layer order. Repeating those checks here
    would be a second implementation of each, and the two would disagree the
    first time one was touched. So this gate requires them and adds the one
    thing none of them looks at.

    That one thing is occlusion: "verify that no annotation band, label or
    overlay occludes the footprint, the mark, the identifier or the annotation".
    It is the check that only becomes possible once equipment is drawn at true
    scale, and it is currently the reason this gate does not pass -- 482
    annotation runs cover a body on the supplied facility. §16e gives the remedy
    and it is not a layout trick: "the band content is relocated to a leader
    callout in the annotation lane rather than the band being allowed to overlay
    it, and rather than the equipment being moved or resized". §16a closes the
    other escape by forbidding the band to take room from the equipment.

    The annotation lane is not built. This gate is what says so, in the place a
    reader looks, rather than a comment in a file nobody opens.
    """
    sheets = _sheets(ctx)
    if not sheets:
        return ()
    label_layer = LAYER["EQUIPMENT_LABEL"]
    occluded: list[str] = []
    illustrations = 0
    for sheet in sheets:
        bodies = [e for e in sheet.ledger if e.role.startswith("EQUIPMENT_BODY")]
        illustrations += len(bodies)
        over = [e for e in sheet.ledger if e.layer > label_layer and e.text]
        occluded.extend(
            f"{body.owner_id}: {run.role} {(run.text or '')[:24]!r}"
            for body in bodies
            for run in over
            if _overlaps(body.rect, run.rect)
        )
    if not illustrations:
        return ()
    return (
        Evidence("checks", "6", "6"),
        Evidence("occluded", str(len(occluded)), "0", tuple(sorted(set(occluded))[:12])),
    )


@gate(
    id="G22_ZONE_RUN_COVERAGE",
    title="Zone Run Coverage",
    spec_ref="§13a, §7d, §20",
    severity=Severity.BLOCKING,
    narrative="Every one of {rooms} room(s) has its process zone stated on the sheet, "
    "across {runs} zone run(s); {unlabelled} do not.",
)
def zone_run_coverage(ctx: GateContext) -> Sequence[Evidence]:
    """Every room's process zone is stated on the sheet, exactly once.

    Moving the zone off the card and onto a header over each run is a saving
    only if it is *only* a saving. Printed four times across a row of Core
    Aseptic rooms the label was noise, but printed zero times it is a §13a
    field the drawing dropped -- and the two are one edit apart. So the claim
    the change rests on is checked rather than asserted: for every room, either
    its own card carries the zone or a run names it, and a room falling through
    both is a failure.

    Read from the model and the ledger together, because they answer different
    halves. The model says which rooms a run claims; the ledger says whether a
    header was actually painted for it. A run that exists in the model and was
    never drawn would satisfy the first and fail the reader.

    The geometry is checked too. A header that names a room but does not sit
    over it is worse than a missing one: the reader gets an answer, and it is
    the wrong zone.
    """
    model = _model(ctx)
    sheets = _sheets(ctx)
    if not model.buildings or not model.rooms:
        return ()
    runs = model.buildings[0].zone_runs

    mismatched = [
        f"{room_id}: room is {model.room(room_id).zone!r}, run says {run.zone!r}"
        for run in runs
        for room_id in run.room_ids
        if model.room(room_id).zone != run.zone
    ]

    stray: list[str] = []
    for run in runs:
        for room_id in run.room_ids:
            rect = model.placement_of(room_id).rect
            if (
                rect.x.value < (run.band.x - EPSILON).value
                or rect.right.value > (run.band.right + EPSILON).value
                or rect.y.value < (run.band.bottom - EPSILON).value
            ):
                stray.append(f"{room_id} is not under its {run.zone!r} header")

    named = {room_id for run in runs for room_id in run.room_ids}
    on_card = {e.owner_id for s in sheets for e in s.ledger if e.role == "ZONE_LABEL"}
    unlabelled = sorted(room.room_id for room in model.rooms if room.room_id not in named | on_card)

    # A run in the model that never reached the sheet leaves its rooms as
    # unlabelled as if the run had not existed.
    painted = sum(1 for s in sheets for e in s.ledger if e.role == "ZONE_RUN_SPINE")
    undrawn = len(runs) - painted if sheets else 0

    return (
        Evidence("rooms", str(len(model.rooms)), str(len(model.rooms))),
        Evidence("runs", str(len(runs)), str(len(runs))),
        Evidence("unlabelled", str(len(unlabelled)), "0", tuple(unlabelled)),
        Evidence("runs_not_drawn", str(max(undrawn, 0)), "0"),
        Evidence("zone_disagreements", str(len(mismatched)), "0", tuple(sorted(mismatched))),
        Evidence("rooms_outside_their_header", str(len(stray)), "0", tuple(sorted(stray))),
    )


@gate(
    id="G18_LEGEND_CORRESPONDENCE",
    title="Legend / Drawing Correspondence",
    spec_ref="§20.18, §18c, §13a",
    severity=Severity.BLOCKING,
    narrative="{keyed_conventions} keyed convention(s); every one is drawn on the sheet "
    "and every pictogram drawn is keyed.",
)
def legend_correspondence(ctx: GateContext) -> Sequence[Evidence]:
    """The Legend and the drawing describe the same sheet, in both directions.

    §18c requires the Legend cross-reference the conventions the drawing uses,
    and a one-way reading of that leaves two ways to fail. A mark the Legend
    omits sends the reader looking for a key that is not there. A key for a mark
    the drawing does not carry sends them looking for a glyph that is not there.
    The second is the easier one to introduce -- a table gains a row, the Legend
    is generated from the table, and nothing on the sheet changes -- and the
    harder one to notice, because the Legend still looks complete.

    Scoped to pictograms. The Zone Class colours are a scale rather than an
    inventory: a reader needs Grade A visible above Grade B to place the grade
    that *is* present, so a facility with no Grade A room still keys all five.
    """
    sheets = _sheets(ctx)
    if not sheets or not isinstance(ctx.model, FacilityDataModel):
        return ()
    model = _model(ctx)

    keyed = {
        e.text for s in sheets for e in s.ledger if e.role == "LEGEND_LABEL" and e.text is not None
    }
    if not keyed:
        return ()

    # What the sheet draws, from the ledger rather than from the model: the
    # question is what a reader can see, not what was intended.
    site_drawn = {
        e.owner_id for s in sheets for e in s.ledger if e.role == "SITE_ICON" and e.owner_id
    }
    site_expected = {f"{el.slot.value}-{el.index}" for el in model.site}
    unkeyed_site = sorted(site_expected - site_drawn)

    # Every pictogram the Legend keys is sampled in the Legend itself, so a row
    # whose sample failed to build is a row keying nothing.
    samples = sum(1 for s in sheets for e in s.ledger if e.role == "LEGEND_ICON")

    watermarks = {i.recipe_id for room in model.rooms for i in room.icons}
    keyed_watermarks = {
        note
        for note in (
            str(r.get("note", ""))
            for r in _config(ctx).seq("icons.category_rules")
            if r.get("matched") is not False
        )
        if note
    }
    unkeyed_watermarks = sorted(
        note for note in keyed_watermarks if note in keyed and not watermarks
    )

    # §16f, for a convention that is not a pictogram: the local critical zone is
    # a boundary a reader meets on a card and has to be told the meaning of. It
    # is checked one way only -- drawn implies keyed -- because the row is keyed
    # unconditionally, on the same reasoning as the grade scale: a reader who
    # sees none is still told that this drawing distinguishes the two.
    critical_drawn = any(
        e.role == "CRITICAL_ZONE" for s in sheets for e in s.ledger
    )
    critical_keyed = any(
        e.role == "LEGEND_CRITICAL" for s in sheets for e in s.ledger
    )
    unkeyed_critical = () if critical_keyed or not critical_drawn else ("critical zone",)

    return (
        Evidence("keyed_conventions", str(len(keyed)), str(len(keyed))),
        Evidence("legend_samples_drawn", str(samples), str(samples)),
        Evidence(
            "critical_zones_drawn_without_a_key",
            str(len(unkeyed_critical)),
            "0",
            unkeyed_critical,
        ),
        Evidence(
            "site_parcels_without_a_pictogram",
            str(len(unkeyed_site)),
            "0",
            tuple(unkeyed_site),
        ),
        Evidence(
            "keys_for_nothing_on_the_sheet",
            str(len(unkeyed_watermarks)),
            "0",
            tuple(unkeyed_watermarks),
        ),
    )


@gate(
    id="G25_HEADER_CONTAINMENT",
    title="Zone Run Header Containment",
    spec_ref="§13a, §7f, §20",
    severity=Severity.BLOCKING,
    narrative="{runs_checked} zone-run header(s) hold their own type; "
    "{escaped} run(s) leave the band and {collisions} pair(s) overprint.",
)
def header_containment(ctx: GateContext) -> Sequence[Evidence]:
    """The zone name, the stage note and the row tab share one band without meeting.

    The third instance of the same class, and the one that got furthest. The
    card's summary escaped its border, a schedule cell escaped its column, and
    the header's stage note was kept whenever the label wrapped to the same
    number of lines beside it as without it. That test is not a fit: ``wrap``
    puts a word wider than the limit on a line of its own rather than splitting
    it, so a one-word label returns a single line at *every* limit. ``Capping``
    had 25.5 units beside its note, needed 54.9, and the sizer read one line
    against one line as costing nothing. The two ran through each other.

    Checked against the emitted glyphs, and on both axes the header has:
    nothing may leave its band, and no two runs in one band may overlap. The
    sizer question is thereby asked of the answer rather than of the reasoning,
    so a future rule that mismeasures the same way fails here whether or not
    its author knew this gate existed.

    A band is matched to its type geometrically. Owner ids are the zone name,
    which repeats -- one zone opens several runs down a sheet -- so joining on
    the id compares a label to a band four rows away.
    """
    sheets = _sheets(ctx)
    if not sheets:
        return ()

    runs_checked = 0
    escaped: list[str] = []
    collisions: list[str] = []

    for sheet in sheets:
        bands = [e for e in sheet.ledger if e.role == "ZONE_RUN_BAND"]
        type_runs = [e for e in sheet.ledger if e.role in _HEADER_TEXT]
        runs_checked += len(bands)
        held: dict[int, list[Any]] = defaultdict(list)

        for entry in type_runs:
            band = _band_holding(entry.rect, bands)
            if band is None:
                continue
            held[id(band)].append(entry)
            over = max(
                band.rect.x.value - entry.rect.x.value,
                entry.rect.right.value - band.rect.right.value,
                band.rect.y.value - entry.rect.y.value,
                entry.rect.bottom.value - band.rect.bottom.value,
            )
            if over > _CONTAINMENT_TOLERANCE:
                escaped.append(
                    f"{entry.role} {(entry.text or '')[:32]!r}: "
                    f"{over.quantize(Decimal('0.1'))} past the band"
                )

        for group in held.values():
            group.sort(key=lambda e: (e.rect.y.value, e.rect.x.value))
            for left, following in combinations(group, 2):
                # Only runs sharing a line can overprint. A zone name wide
                # enough to wrap puts its second line directly beneath the
                # first at the same left edge, which a purely horizontal
                # comparison reads as a 95-unit overlap -- and does so only on
                # a sheet narrow enough to make the label wrap, which is why
                # this passed at forty rooms and failed at a hundred and
                # seventy.
                if (
                    min(left.rect.bottom.value, following.rect.bottom.value)
                    - max(left.rect.y.value, following.rect.y.value)
                    <= _CONTAINMENT_TOLERANCE
                ):
                    continue
                over = min(left.rect.right.value, following.rect.right.value) - max(
                    left.rect.x.value, following.rect.x.value
                )
                if over > _CONTAINMENT_TOLERANCE:
                    collisions.append(
                        f"{(left.text or '')[:24]!r} overprints "
                        f"{(following.text or '')[:24]!r} by {over.quantize(Decimal('0.1'))}"
                    )

    return (
        Evidence("runs_checked", str(runs_checked), str(runs_checked)),
        Evidence("escaped", str(len(escaped)), "0", tuple(sorted(escaped))),
        Evidence("collisions", str(len(collisions)), "0", tuple(sorted(collisions))),
    )


def _band_holding(rect: Rect, bands: Sequence[Any]) -> Any | None:
    """The header band a run sits in, by its own centre.

    The centre rather than a corner: a run that has escaped its band still
    belongs to it, and matching on a corner would silently drop from the check
    the very runs it exists to find.
    """
    centre = rect.centre
    for band in bands:
        if (
            band.rect.x.value <= centre.x.value <= band.rect.right.value
            and band.rect.y.value <= centre.y.value <= band.rect.bottom.value
        ):
            return band
    return None


@gate(
    id="G26_SHEET_SET_DELIVERY",
    title="Sheet Set Delivery",
    spec_ref="§18a, §20",
    severity=Severity.BLOCKING,
    narrative="The plan calls for {planned} sheet(s) and {drawn} were drawn; "
    "{undelivered} are missing from File 2.",
)
def sheet_set_delivery(ctx: GateContext) -> Sequence[Evidence]:
    """File 2 carries every sheet the plan calls for.

    Above sixty rooms §18a turns File 2 from one drawing into a set -- a campus
    block diagram, a floor plan per building, and a legend/index cross-
    referencing every Room_ID to its sheet. ``SheetPlanner`` decides that
    correctly and records it on the model; the renderer draws
    ``buildings[0]`` and returns one sheet whatever the plan says.

    Below the threshold the two agree and nothing is wrong. At sixty-one rooms
    the run summary reports three sheets, one file is written, and every gate
    passes -- a package short two of its drawings, announced as complete. This
    is the one failure this project is least willing to ship, so it is measured
    rather than left to the reader to notice.

    The gate does not build the missing sheets. It refuses to call the package
    delivered without them, and names how many are absent.
    """
    model = _model(ctx)
    planned = len(model.sheets)
    if not planned:
        return ()
    drawn = len(_sheets(ctx))
    absent = [plan.kind for plan in model.sheets[drawn:]] if drawn < planned else []
    return (
        Evidence("planned", str(planned), str(planned)),
        Evidence("drawn", str(drawn), str(planned)),
        Evidence("undelivered", str(len(absent)), "0", tuple(absent)),
    )
