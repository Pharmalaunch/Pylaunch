"""How big a room's card is, and where everything inside it sits.

The spec makes card size proportional to the room's own dimensions rather than
uniform: width and height come from the §13c ``L x W`` value through the fixed
units-per-metre constant. Two things modify that.

**A floor, rarely reached.** ``card.min_size_units`` is calibrated just below
the smallest card the area formula produces on a real matrix, so it is a
legibility safeguard for an exceptional room and not the prevailing determinant
of size. If it starts firing on most rooms, the scale constant is wrong, and the
spec's remedy is to raise that constant once globally rather than tune the floor.

**Height, and only height, extends for content.** §13a caps the equipment detail
block at nothing: one line per item, no ``+N more``. A room with eleven items
needs eleven lines, and the card grows downward to hold them. Width never
changes, because width is what encodes the room's real footprint.

That second rule has to live *here*, in layout, rather than in the renderer.
Layout reserves each card's footprint, and a card that grows at draw time into
space nobody reserved lands on the row beneath it. The renderer draws the
rectangle it is given.

**One measurement, two readers.** :meth:`CellSizer.bands` computes the card's
whole internal geometry -- which lines the name wraps to, whether the Zone Class
badge fits beside the room tag, where the rule falls, where the equipment block
starts. Layout calls it to reserve a footprint; the renderer calls it to paint.
Two implementations would be two answers, and the one that lost would overflow
its card. Everything the header needs is summed from the type scale rather than
taken from a single header constant, so changing a type size moves the reserved
space with it instead of quietly eating into the equipment block.

**Height mode governs the reserve, and reaches nothing physical.** It used to
choose the card's own height, and ``uniform`` -- the default -- gave every card
the same one. That is §16a's degenerate-uniformity failure exactly: on the
tracked equipment matrix, seventy-five pairs of rooms with different real depths
were drawn at identical depths, each individually plausible, and no gate could
see it because uniformity is invisible when it is complete.

The argument for it was about packing, and it still holds -- of the reserve.
Widths pack end to end, so a wide card costs its own width, while a row is as
deep as its deepest *reserve*, so one demanding room costs the space beside
every card in its row. Measured on ``tests/fixtures/calibration.xlsx``, reserves
under ``scaled`` fill 75.8% of the row bands they sit in against ``uniform``'s
80.8%. Under either mode the drawn cards fill 73.3%, because that residue is
annotation space and belongs to no room.

All three fell -- from 85.6%, 89.0% and 83.0% -- when §8b's grouping put one
room per function rather than per operation, and the two that depend on the room
set fell again when §8d's material airlocks arrived. Rooms of varied depth pack
a band less evenly than a row of similar ones did, so more of each band is the
space beside a shallower card. The figures are worse and the drawing is not: the
residue is annotation space either way, and a row of one-operation rooms was
tidy because the facility it described did not exist.

What changed is which of those the reader is shown. The card is its room on both
axes now; the reserve absorbs everything else. A detail block that needs more
than its room has still gets it -- §13a forbids capping the block -- but it gets
it from the reserve, because §16a forbids an annotation band sizing the physical
object it annotates.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.metrics import FontMetrics, metrics_for
from pharma_layout.model.entities import DEDICATION_SEPARATOR, Room, SourceRecord
from pharma_layout.model.units import Scale, Units
from pharma_layout.text import shorten

__all__ = [
    "CAP_RATIO",
    "ITEM_INDENT",
    "ITEM_MARK",
    "ZONE_ON_RUN_HEADER",
    "CardBands",
    "Cell",
    "CellSizer",
    "ItemLines",
    "baseline",
    "line_box",
]

#: The `conformance.C8_zone_label_placement` setting that moves the zone name
#: off the card and onto a header over each contiguous run. One key decides both
#: halves, deliberately: two independent switches could be set so that the
#: header is suppressed *and* the card omits the zone, and the zone would then
#: appear nowhere at all -- a field silently dropped from the drawing, which is
#: the one outcome neither reading of §13a permits. It lives here, in the lowest
#: layout module, because the card sizer and the grid both have to agree on it.
ZONE_ON_RUN_HEADER: Final = "run_header"

#: The detail level that carries the door dimension on the card. The four-field
#: spec card withholds it -- the door lives in the Room Register -- so only the
#: rich card reserves a line for it.
_RICH_CARD: Final = "rich"

#: Vertical padding a pill adds to its type size, split evenly above and below.
_PILL_PAD_Y: Final = Decimal(9)
#: Horizontal padding a pill adds, split evenly either side of its text.
_PILL_PAD_X: Final = Decimal(14)
#: Leading added to a line of type to make its line box.
_LEADING: Final = Decimal(3)
#: Cap height as a fraction of type size, for optical centring. Measured on
#: the shipped face rather than assumed: JetBrains Mono's capitals rise 0.73 of
#: the em and Helvetica's 0.72, and the lower of the two is used so a run is
#: never set below the centre of its box under either.
CAP_RATIO: Final = Decimal("0.72")
#: Gap between the room tag and a Zone Class badge that had to drop below it.
_BADGE_DROP_GAP: Final = Decimal(4)
#: Indent for an equipment item's continuation and detail lines, so a wrapped
#: name reads as one entry rather than as two. A floor, not the whole answer:
#: the bullet may measure wider than this at a large type size, and the reserve
#: has to cover whichever is greater.
ITEM_INDENT: Final = Decimal(12)
#: The bullet the card sets before the first line of an item, and before its
#: one-line summary. It lives here rather than in the renderer because it is
#: part of what the wrap has to fit: a mark measured by one and drawn by the
#: other is exactly how a line comes to overrun the card it was sized for.
ITEM_MARK: Final = "▪ "


def line_box(size: Decimal) -> Units:
    """The vertical pitch of one line of type at ``size``.

    A module function rather than a method because the zone-run header sets
    type too, and a second leading constant living beside this one is how two
    elements on the same sheet come to sit on two different rhythms.
    """
    return Units(size + _LEADING)


def baseline(top: Units, size: Decimal, band: Units) -> Units:
    """Baseline that optically centres ``size`` type in a band of ``band`` depth.

    Optical rather than arithmetic: capitals sit entirely above the baseline
    and the line box reserves descender space that a run of capitals never
    uses, so centring the *box* leaves the type visibly high. Centring the cap
    height is what a reader reads as centred.

    ``band`` is separate from ``size`` because the two are not always the same:
    a pill may be built to one type size and set in another. Every renderer
    that sets type in a box calls this -- the card, the schedule, the zone-run
    header and the title block -- because the copy that derived the band from
    the type's own size instead put the row tab's number 1.4 units high in its
    pill, and a rule kept in four places is a rule that holds in three.
    """
    return top + (band + Units(size * CAP_RATIO)) / Decimal(2)


@dataclass(frozen=True, slots=True)
class Cell:
    """One room, at the size it is, and the space the drawing reserves for it.

    Two sizes, because §16a makes them two different things and conflating them
    is what put a second scale on the drawing.

    ``width`` and ``height`` are the **physical** rectangle: the room's approved
    dimensions through the one global transform, and nothing else. No floor, no
    uniform mode, no growing to fit text. This is what gets drawn.

    ``reserve_width`` and ``reserve_height`` are the **device** footprint the row
    planner packs against -- the rectangle plus whatever presentation objects
    hang off it, chiefly the annotation bands. Growing the pitch between cards so
    two bands do not collide is legal, because a band is a presentation object
    laid out in device space. Growing the rectangle is not.

    Keeping that a type distinction rather than a comment is the point. Both
    stretches this replaced were individually reasonable -- one grew the card to
    fit its own text, the other squared a row off to align its footers -- and
    together they left 43 of 43 cards untrue and no gate able to say so.
    """

    room: Room
    width: Units
    height: Units
    reserve_width: Units
    reserve_height: Units

    @property
    def room_id(self) -> str:
        return self.room.room_id

    @property
    def zone(self) -> str:
        return self.room.zone


@dataclass(frozen=True, slots=True)
class ItemLines:
    """One equipment item as the card draws it, in full.

    Two blocks: the model-and-name run, wrapped over as many lines as it needs,
    and a detail line carrying the register's dimensions -- plus, where two
    items in the room would otherwise read identically, the product the item
    came from. Nothing here is shortened, which is the point: the longest label
    the supplied matrix produces is 159 characters, and cutting it at thirty
    left four rooms whose equipment lines were indistinguishable from one
    another.
    """

    sid: str
    name: tuple[str, ...]
    detail: tuple[str, ...]

    @property
    def count(self) -> int:
        return len(self.name) + len(self.detail)


@dataclass(frozen=True, slots=True)
class CardBands:
    """Where each block sits inside a card, as offsets from its top edge.

    Offsets rather than absolute coordinates, because layout computes these
    before it knows where on the sheet the card will land. The renderer adds the
    card's own origin. ``height`` is what the whole stack needs; the card may end
    up taller under a uniform height mode, and the slack collects between the
    last equipment line and the bottom-pinned footer band.
    """

    tag_top: Units
    badge_top: Units
    badge_on_own_line: bool
    zone_lines: tuple[str, ...]
    zone_top: Units
    name_lines: tuple[str, ...]
    name_top: Units
    dedication_lines: tuple[str, ...]
    dedication_top: Units
    rule_y: Units
    items: tuple[ItemLines, ...]
    items_top: Units
    #: The card's pointer at the Equipment Schedule, where the detail block
    #: lives on the sheet rather than on the card, wrapped to the card's width.
    #: Empty when the block is on the card.
    summary: tuple[str, ...]
    #: Top of the door-dimension line, below the equipment block. Reserved only
    #: on the rich card; equal to the footer's top otherwise, so a painter that
    #: does not draw a door writes nothing there.
    door_top: Units
    height: Units


@dataclass(frozen=True, slots=True)
class CellSizer:
    """Turns room dimensions into reserved sheet footprints."""

    scale: Scale
    min_width: Units
    min_height: Units
    line_height: Units
    uniform_height: Units | None
    pad: Units
    gap: Units
    rule_gap: Units
    footer: Units
    tag_size: Decimal
    badge_size: Decimal
    zone_size: Decimal
    zone_tracking: Decimal
    name_size: Decimal
    dedication_size: Decimal
    item_size: Decimal
    on_card: bool
    #: Whether the card carries a door-dimension line. True only for the rich
    #: card; the spec card leaves the door to the Room Register.
    door_on_card: bool
    summary_template: str
    summary_empty: str
    item_max_chars: int | None
    ellipsis: str
    dedication_named_up_to: int
    dedication_summary_template: str
    qualify_duplicates: bool
    qualifier_max_chars: int | None
    #: Whether the sheet is set in capitals. The detail line is drawn
    #: ``verbatim`` so `2.5 x 1.5 m` is not uppercased into `2.5 X 1.5 M`, where
    #: `M` is mega rather than metres -- and the product names now share that
    #: line, so they inherited an exemption meant only for the units. They are
    #: cased here instead, where the measurement and the drawing agree because
    #: the drawn string is this one.
    upper: bool
    badge_drops: bool
    zone_on_card: bool
    zone_short: tuple[tuple[str, str], ...]
    metrics: FontMetrics

    @classmethod
    def from_config(
        cls, config: ResolvedConfig, scale: Scale, metrics: FontMetrics | None = None
    ) -> CellSizer:
        metrics = metrics or metrics_for(config)
        floor = config.seq("card.min_size_units")
        uniform = config.text("card.height_mode") == "uniform"
        return cls(
            scale=scale,
            min_width=Units(Decimal(str(floor[0]))),
            min_height=Units(Decimal(str(floor[1]))),
            line_height=Units(config.decimal("card.detail_block_line_height")),
            uniform_height=(
                Units(config.decimal("card.uniform_height_units")) if uniform else None
            ),
            pad=Units(config.decimal("card.text.pad_units")),
            gap=Units(config.decimal("card.text.line_gap_units")),
            rule_gap=Units(config.decimal("card.rule_gap_units")),
            footer=Units(config.decimal("card.footer_band_units")),
            tag_size=config.decimal("card.text.tag_size"),
            badge_size=config.decimal("card.text.badge_size"),
            zone_size=config.decimal("card.text.zone_size"),
            zone_tracking=config.decimal("card.zone_letter_spacing"),
            name_size=config.decimal("card.text.name_size"),
            dedication_size=config.decimal("card.text.equipment_size"),
            item_size=config.decimal("card.text.equipment_size"),
            on_card=config.text("card.equipment_block") == "on_card",
            door_on_card=config.text("card.detail_level") == _RICH_CARD,
            summary_template=config.text("card.equipment_summary_template"),
            summary_empty=config.text("card.equipment_summary_empty"),
            # `forbid` is the detail-block gate's reading of the conflict §13a
            # opens: no ellipsis anywhere in the block, so nothing is shortened
            # and a long label wraps. `allow` follows §13a's thirty-character
            # cap instead. A-014 records which was taken and why.
            item_max_chars=(
                config.integer("card.model_name_max_chars")
                if config.text("conformance.C2_detail_block_ellipsis") == "allow"
                else None
            ),
            dedication_named_up_to=config.integer("card.dedication_named_up_to"),
            dedication_summary_template=config.text("card.dedication_summary_template"),
            ellipsis=str(config.text("format.ellipsis")),
            qualify_duplicates=config.text("card.duplicate_line_qualifier") == "source_drug",
            qualifier_max_chars=config.optional_integer("card.qualifier_max_chars"),
            upper=config.text("format.text_case") == "upper",
            badge_drops=config.text("card.identity_row_overflow") == "badge_to_own_line",
            zone_on_card=config.text("conformance.C8_zone_label_placement") != ZONE_ON_RUN_HEADER,
            zone_short=tuple(
                sorted((str(k), str(v)) for k, v in config.mapping("zones.short_labels").items())
            ),
            metrics=metrics,
        )

    # ------------------------------------------------------------------ sizes

    def size(self, room: Room, item_dims: Mapping[str, str]) -> Cell:
        """The footprint reserved for one room.

        ``item_dims`` maps a source-record id to its Equipment Register
        dimension string. It is required rather than optional because it is what
        the equipment block wraps against: a caller that omitted it would
        reserve a different number of lines from the one the renderer draws, and
        an optional argument is exactly how those two come to disagree.
        """
        width = self.width_of(room)
        height = room.dims.width.to_units(self.scale)
        # The reserve, and only the reserve, answers to legibility. `uniform`
        # reserves one pitch for the whole drawing; `scaled` reserves what each
        # room's own content needs. Neither reaches the rectangle any more.
        base = self.uniform_height if self.uniform_height is not None else height
        return Cell(
            room=room,
            width=width,
            height=height,
            reserve_width=max(width, self.min_width),
            reserve_height=max(
                base, height, self.min_height, self.bands(room, width, item_dims).height
            ),
        )

    def width_of(self, room: Room) -> Units:
        """The card's drawn width: the room's length through the transform.

        No floor. `card.min_size_units` is a reserve concern now -- a card
        widened past its own room to stay legible is a second scale, which §16a
        forbids by name, and the floor has never fired on a tracked matrix
        anyway: every room on the equipment reference is at least 4.3 m long.
        """
        return room.dims.length.to_units(self.scale)

    def inner_width(self, width: Units) -> Units:
        return width - self.pad * 2

    # --------------------------------------------------------------- typography

    def pill_height(self, size: Decimal) -> Units:
        return Units(size + _PILL_PAD_Y)

    def pill_width(self, text: str, size: Decimal) -> Units:
        return Units(self.metrics.advance(text, size, bold=True) + _PILL_PAD_X)

    def line_box(self, size: Decimal) -> Units:
        return line_box(size)

    @property
    def item_indent(self) -> Units:
        """Width the bullet occupies, and therefore what a wrap has to give up.

        The first line of a bulleted block is drawn as ``mark + text`` from the
        left margin and every line after it from ``left + this``. Both fit only
        if the reserve covers *both* the mark's measured advance and the indent
        the continuations are drawn at, so it is the greater of the two rather
        than either one. Deriving it here is what keeps the two in agreement:
        the constant used to be read straight from the module by the renderer,
        which meant the mark's real width was never in the sum at all.
        """
        return Units(max(self.metrics.advance(ITEM_MARK, self.item_size), ITEM_INDENT))

    def name_lines(self, room: Room, width: Units) -> tuple[str, ...]:
        """The room name broken to fit the card, losing nothing.

        Never shortened. Two change rooms that differ only in their closing
        words -- ``(Unclassified / CNC to Grade B)`` against ``(... to Grade D)``
        -- render identically the moment a name is truncated, and a drawing that
        shows one room twice is worse than a taller card.
        """
        return self.metrics.wrap(
            room.name, self.name_size, self.inner_width(width).value, bold=True
        )

    def zone_label(self, room: Room) -> str:
        """The zone's reader-facing name, in full."""
        return dict(self.zone_short).get(room.zone, room.zone)

    def zone_lines(self, room: Room, width: Units) -> tuple[str, ...]:
        """The zone name, wrapped rather than abbreviated -- where the card carries it.

        It used to degrade to a two-letter code on a narrow card, which put
        ``SD`` where ``SAMPLING / DISPENSING`` belongs and sent the reader to
        the Legend to decode a field that had room to say what it meant. Giving
        the zone a band of its own removed that contention.

        Under ``run_header`` it moves off the card entirely, onto one header
        over each contiguous run -- because a row of four Core Aseptic rooms
        printed the name four times, and four identical labels are a different
        way of failing the same reader. Nothing is lost: every card sits beneath
        exactly one header, and the Zone Run Coverage gate is what proves it
        rather than this comment.
        """
        if not self.zone_on_card:
            return ()
        return self.metrics.wrap(
            self.zone_label(room),
            self.zone_size,
            self.inner_width(width).value,
            bold=True,
            letter_spacing=self.zone_tracking,
        )

    def dedication_lines(self, room: Room, width: Units) -> tuple[str, ...]:
        """Which product a dedicated room serves, wrapped and never cut.

        Two products whose names share a long prefix -- ``Artesunate Powder for
        Injecti…`` against ``Artesunate Powder for Inject…`` -- defeat the chip
        the moment a limit falls mid-prefix, and telling those two rooms apart
        is the entire reason the chip exists. So nothing here is truncated.

        **Above a size the chip counts rather than lists.** A room is dedicated
        to a compatibility *group*, and the room key names every member of it
        so that two dedicated copies of one operation cannot collide. That key
        is an identity; printing it was treating it as a caption. Where five of
        fifty products match a §12c segregation stem the other forty-five share
        one room, and naming all forty-five ran to eighty-two lines -- a card of
        1096 units against 178 for the same room type without the block, and
        about eighty per cent of the sheet's height.

        The summary keeps the leading product name rather than only a count.
        A product belongs to exactly one group in the cover, so that name is
        unique to the group and still tells two equally-sized rooms apart --
        which is the property this chip exists for and a bare count would lose.
        """
        token = room.key.dedication_token
        if not token:
            return ()
        members = token.split(DEDICATION_SEPARATOR)
        if len(members) > self.dedication_named_up_to:
            others = len(members) - 1
            text = self.dedication_summary_template.format(
                first=members[0], n=others, s="" if others == 1 else "s"
            )
        else:
            text = f"for {token}"
        return self.metrics.wrap(text, self.dedication_size, self.inner_width(width).value)

    def summary_of(self, room: Room) -> str:
        """The card's one line about its equipment, when the block is elsewhere.

        A card that simply omits the block leaves a reader unable to tell an
        empty room from one whose contents were moved, so the count is stated
        and the Schedule is named. A room with no equipment says so.
        """
        count = len(room.records)
        if not count:
            return self.summary_empty
        return self.summary_template.format(n=count, s="" if count == 1 else "s")

    def summary_lines(self, room: Room, width: Units) -> tuple[str, ...]:
        """That summary, broken to the card it is drawn on.

        It was the one run on the card that went out unmeasured, and on the
        twelve narrowest rooms it ran up to twelve units past the border --
        text hanging in the corridor outside a card whose every other field
        wraps. The sentence is configurable, so no length is safe to assume:
        whatever an operator puts in ``card.equipment_summary_template`` is
        wrapped like everything else.
        """
        if self.on_card:
            return ()
        limit = (self.inner_width(width) - self.item_indent).value
        return self.metrics.wrap(self.summary_of(room), self.item_size, limit)

    def item_lines(
        self, room: Room, width: Units, item_dims: Mapping[str, str]
    ) -> tuple[ItemLines, ...]:
        """Every equipment item, wrapped, with nothing dropped.

        The name used to be cut to thirty characters and then to the width,
        which on this matrix produced four rooms whose two equipment lines were
        character-for-character identical -- a 159-character label cut at thirty
        keeps only the manufacturer. §13a mandates that cut and §20's
        detail-block gate forbids any ellipsis in the block; ``item_max_chars``
        carries whichever reading `conformance.C2_detail_block_ellipsis`
        selects, and the wrap holds under either.

        **One machine is one line, however many products list it.** A shared
        room holds one register row per product, so a machine used by two drugs
        arrived here as two rows with the same name and the same dimensions --
        and was drawn as two identical entries. The card said two machines. The
        room had been sized for one, which is the correct reading of a shared
        room, so the drawing contradicted its own dimensions.

        Adding the product name to tell the copies apart was the previous
        answer, and it made the contradiction legible rather than removing it:
        two three-line entries, differing only in a trailing drug name, for one
        machine. Now the products are listed on the single line that describes
        the machine they share.

        Rows are the same machine when the reader cannot tell them apart -- same
        label, same rendered dimensions. Rendered rather than exact: the card
        shows one decimal place, so two footprints that print alike *are* alike
        to anyone reading the sheet, and splitting them would produce the
        identical-looking pair this exists to prevent.
        """
        limit = (self.inner_width(width) - self.item_indent).value
        groups: dict[tuple[str, str], list[SourceRecord]] = {}
        for record in sorted(room.records, key=lambda r: r.sid):
            groups.setdefault(
                (record.display_equipment, item_dims.get(record.sid, "")), []
            ).append(record)

        lines: list[ItemLines] = []
        for (equipment, dims), members in groups.items():
            label = equipment
            if self.item_max_chars is not None:
                label = shorten(label, self.item_max_chars, self.ellipsis)
            detail = dims
            if self.qualify_duplicates and len(members) > 1:
                # `dict.fromkeys` rather than a set: the products are listed in
                # the order their rows appear, which is source-id order, so the
                # line is reproducible rather than merely correct.
                joined = ", ".join(
                    drug
                    if self.qualifier_max_chars is None
                    else shorten(drug, self.qualifier_max_chars, self.ellipsis)
                    for drug in dict.fromkeys(r.drug for r in members)
                )
                if self.upper:
                    joined = joined.upper()
                detail = f"{detail} · {joined}" if detail else joined
            lines.append(
                ItemLines(
                    sid=members[0].sid,
                    name=self.metrics.wrap(label, self.item_size, limit),
                    detail=self.metrics.wrap(detail, self.item_size, limit),
                )
            )
        return tuple(lines)

    # ------------------------------------------------------------------- bands

    def bands(self, room: Room, width: Units, item_dims: Mapping[str, str]) -> CardBands:
        """Every block's offset from the card's top edge, and the height needed."""
        inner = self.inner_width(width)
        tag_h = self.pill_height(self.tag_size)
        badge_h = self.pill_height(self.badge_size)

        needed = self.pill_width(room.room_id, self.tag_size) + self.pill_width(
            room.zone_class.label, self.badge_size
        )
        drops = self.badge_drops and (needed + self.gap).value > inner.value

        cursor = self.pad
        tag_top = cursor
        cursor = cursor + tag_h
        if drops:
            cursor = cursor + Units(_BADGE_DROP_GAP)
            badge_top = cursor
            cursor = cursor + badge_h
        else:
            badge_top = tag_top + (tag_h - badge_h) / Decimal(2)

        cursor = cursor + self.gap
        zone_top = cursor
        zones = self.zone_lines(room, width)
        cursor = cursor + self.line_box(self.zone_size) * len(zones)

        name_top = cursor
        names = self.name_lines(room, width)
        cursor = cursor + self.line_box(self.name_size) * len(names)

        dedication_top = cursor
        dedications = self.dedication_lines(room, width)
        cursor = cursor + self.line_box(self.dedication_size) * len(dedications)

        cursor = cursor + self.rule_gap
        rule_y = cursor
        cursor = cursor + self.rule_gap

        items_top = cursor
        items = self.item_lines(room, width, item_dims) if self.on_card else ()
        summary = self.summary_lines(room, width)
        cursor = cursor + self.line_height * sum(item.count for item in items)
        cursor = cursor + self.line_height * len(summary)

        # The door dimension gets its own reserved line on the rich card, below
        # the equipment it is sized from, at the same line height the equipment
        # block uses. The spec card leaves it to the register, so nothing is
        # reserved and door_top collapses onto the footer.
        door_top = cursor
        if self.door_on_card and room.door is not None:
            cursor = cursor + self.line_height

        return CardBands(
            tag_top=tag_top,
            badge_top=badge_top,
            badge_on_own_line=drops,
            zone_lines=zones,
            zone_top=zone_top,
            name_lines=names,
            name_top=name_top,
            dedication_lines=dedications,
            dedication_top=dedication_top,
            rule_y=rule_y,
            items=items,
            items_top=items_top,
            summary=summary,
            door_top=door_top,
            height=cursor + self.footer + self.pad,
        )

    def content_height(self, room: Room, width: Units, item_dims: Mapping[str, str]) -> Units:
        """Height every block on the card needs, footer band included."""
        return self.bands(room, width, item_dims).height
