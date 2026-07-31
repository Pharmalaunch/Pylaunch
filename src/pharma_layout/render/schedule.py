"""The Equipment Schedule: every register item, in a table on the sheet.

§13a puts the equipment detail block inside the room card. Read literally that is
where every item goes, and on this matrix it is most of the card: a room with two
items spends four lines on their names, the longest label runs to 159 characters,
and what is left over is a strip too thin for the room's own identity to breathe
in or for its pictogram to be seen.

The block moves here instead. Nothing is dropped and nothing is shortened -- the
schedule carries the same lines the card carried, unabridged -- so a reader still
finds every item on the drawing, and the card gets back the space it needs to be
a room rather than a list.

**A schedule rather than a click.** The obvious alternative is to hide the block
behind an interaction. That fails on the thing the drawing is actually for: a
script runs when the SVG is opened in a browser and nowhere else, so a printed
sheet, a PDF export and a sheet embedded in File 1 would each carry no equipment
at all while the file still technically contained it. The gates read the ledger,
so they would go on passing -- a check that says yes about a drawing nobody can
read is worse than no check. A table is on the paper.

It is also what a real drawing set does. Doors, rooms and equipment get schedules;
the plan carries the tags that point at them.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.layout.cells import baseline as _baseline
from pharma_layout.metrics import FontMetrics
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.entities import Equipment, Room
from pharma_layout.model.geometry import Point, Rect
from pharma_layout.model.units import Units
from pharma_layout.render.canvas import Canvas

__all__ = ["Row", "SchedulePainter", "ScheduleStyle"]

#: Padding inside the schedule box.
_PAD: Final = Decimal(22)
#: Gap between the two flowed table columns.
_COLUMN_GAP: Final = Decimal(28)
#: Space between a column rule and the text in the cell beside it. Applied on
#: both sides, and subtracted from the wrap limit, so a value can never sit
#: against a rule or run under the next column.
_CELL_PAD: Final = Decimal(9)


@dataclass(frozen=True, slots=True)
class ScheduleStyle:
    """Colours the schedule draws with."""

    ink: str
    ink_soft: str
    ink_muted: str
    paper: str
    card_paper: str
    band: str
    sans: str
    serif: str


@dataclass(frozen=True, slots=True)
class Row:
    """One Equipment Register item, as the schedule prints it."""

    sid: str
    room_id: str
    item: str
    dims: str
    drug: str

    def value(self, key: str) -> str:
        return {"room": self.room_id, "item": self.item, "dims": self.dims, "drug": self.drug}[key]


@dataclass(frozen=True, slots=True)
class SchedulePainter:
    """Draws the Equipment Schedule."""

    title: str
    subtitle: str
    gap: Units
    columns: int
    row_height: Units
    header_height: Units
    text_size: Decimal
    heading_size: Decimal
    title_size: Decimal
    keys: tuple[tuple[str, str, Decimal], ...]
    metrics: FontMetrics

    @classmethod
    def from_config(cls, config: ResolvedConfig, metrics: FontMetrics) -> SchedulePainter:
        return cls(
            title=config.text("schedule.title"),
            subtitle=config.text("schedule.subtitle"),
            gap=Units(config.decimal("schedule.gap_units")),
            columns=config.integer("schedule.column_count"),
            row_height=Units(config.decimal("schedule.row_height_units")),
            header_height=Units(config.decimal("schedule.header_height_units")),
            text_size=config.decimal("schedule.text_size"),
            heading_size=config.decimal("schedule.heading_size"),
            title_size=config.decimal("schedule.title_size"),
            keys=tuple(
                (str(c["key"]), str(c["title"]), Decimal(str(c["width_fraction"])))
                for c in config.seq("schedule.columns")
            ),
            metrics=metrics,
        )

    # ------------------------------------------------------------------ public

    @staticmethod
    def rows(
        rooms: tuple[Room, ...], equipment: tuple[Equipment, ...], formatter: DimFormatter
    ) -> tuple[Row, ...]:
        """Every register item linked to a room, in room then record order.

        Driven by the rooms rather than by the equipment table so the schedule
        cannot list an item belonging to no room on the drawing, and ordered the
        way the sheet reads so a reader scanning down finds rooms in the order
        they meet them.
        """
        by_sid = {item.sid: item for item in equipment}
        out: list[Row] = []
        for room in rooms:
            for record in sorted(room.records, key=lambda r: r.sid):
                item = by_sid.get(record.sid)
                out.append(
                    Row(
                        sid=record.sid,
                        room_id=room.room_id,
                        item=record.display_equipment,
                        dims="" if item is None else formatter.render(item.dims),
                        drug=record.drug,
                    )
                )
        return tuple(out)

    def depth(self, rows: tuple[Row, ...], width: Units) -> Units:
        """Height the box needs, from the rows it holds and how they wrap."""
        chunks = self._split(rows, self._table_width(width))
        tallest = max(
            (self._height_of(c, self._table_width(width)) for c in chunks),
            default=Units(Decimal(0)),
        )
        return (
            Units(self.title_size) + Units(Decimal(40)) + self.header_height + tallest + Units(_PAD)
        )

    def paint(
        self, canvas: Canvas, box: Rect, rows: tuple[Row, ...], *, style: ScheduleStyle
    ) -> None:
        """Draw the box, the column headers and every row."""
        canvas.rect(
            "SCHEDULE_BOX",
            box,
            layer="LEGEND",
            fill=style.card_paper,
            stroke=style.ink_muted,
            stroke_width=Decimal("1.2"),
            dash="6 5",
            radius=Decimal(8),
        )
        pad = Units(_PAD)
        baseline = box.y + pad + Units(self.title_size)
        canvas.text(
            "SCHEDULE_TITLE",
            Point(box.x + pad, baseline),
            self.title,
            layer="LEGEND",
            size=self.title_size,
            fill=style.ink,
            family=style.serif,
            weight="bold",
            letter_spacing=Decimal(3),
            advance=self.metrics.advance(
                self.title, self.title_size, bold=True, letter_spacing=Decimal(3)
            ),
        )
        canvas.text(
            "SCHEDULE_SUBTITLE",
            Point(
                box.x
                + pad
                + Units(
                    self.metrics.advance(
                        self.title, self.title_size, bold=True, letter_spacing=Decimal(3)
                    )
                )
                + Units(Decimal(18)),
                baseline,
            ),
            self.subtitle,
            layer="LEGEND",
            size=self.text_size,
            fill=style.ink_muted,
            family=style.sans,
            advance=self.metrics.advance(self.subtitle, self.text_size),
        )

        table_w = self._table_width(box.width)
        top = baseline + Units(Decimal(18))
        for index, chunk in enumerate(self._split(rows, table_w)):
            at = Rect(
                box.x + pad + (table_w + Units(_COLUMN_GAP)) * index,
                top,
                table_w,
                self.header_height + self._height_of(chunk, table_w),
            )
            self._table(canvas, at, chunk, style=style)

    # ----------------------------------------------------------------- private

    def _table_width(self, box_width: Units) -> Units:
        return (box_width - Units(_PAD) * 2 - Units(_COLUMN_GAP) * (self.columns - 1)) / Decimal(
            self.columns
        )

    def _cells_of(self, row: Row, table_w: Units) -> tuple[tuple[str, ...], ...]:
        """Every column of one row, each wrapped to its own width. Nothing cut.

        Every column, not just the equipment name. Only that one was wrapped
        before, on the reasoning that the others are short -- which holds for a
        room id and a dimension pair and does not hold at all for a product
        name. On a matrix whose products are called ``PANTOPRAZOLE SODIUM.
        Intravenous injection 40 mg`` the drug column ran through its own rule
        and out past the edge of the table, because nothing measured it.

        The longest equipment label a matrix has produced here is 159
        characters. A cell that held one line would have to shorten it, and
        shortening it is what put four rooms on the sheet with two equipment
        lines reading identically -- the whole reason the block was rewritten.
        So the row gets taller instead.
        """
        return tuple(
            self.metrics.wrap(
                row.value(key),
                self.text_size,
                (width - Units(_CELL_PAD) * 2).value,
                bold=key == "room",
            )
            or ("",)
            for (key, _, _), width in zip(self.keys, self._widths(table_w), strict=True)
        )

    def _lines_in(self, row: Row, table_w: Units) -> int:
        """How many lines deep the row is: whichever column needs the most."""
        return max(len(lines) for lines in self._cells_of(row, table_w))

    def _height_of(self, rows: tuple[Row, ...], table_w: Units) -> Units:
        return self.row_height * sum(self._lines_in(r, table_w) for r in rows)

    def _split(self, rows: tuple[Row, ...], table_w: Units) -> tuple[tuple[Row, ...], ...]:
        """Rows dealt into columns balanced by height rather than by count.

        Rows are not the same height once names wrap, so an even count leaves
        one column noticeably deeper than the other.
        """
        if self.columns <= 1 or not rows:
            return (rows,)
        target = self._height_of(rows, table_w).value / Decimal(self.columns)
        chunks: list[list[Row]] = [[]]
        used = Decimal(0)
        for row in rows:
            tall = self.row_height.value * self._lines_in(row, table_w)
            if used + tall / 2 > target and len(chunks) < self.columns:
                chunks.append([])
                used = Decimal(0)
            chunks[-1].append(row)
            used += tall
        return tuple(tuple(c) for c in chunks if c)

    def _widths(self, total: Units) -> tuple[Units, ...]:
        """Column widths, normalised so the fractions need not sum to one."""
        share = sum((f for _, _, f in self.keys), Decimal(0))
        return tuple(total * (f / share) for _, _, f in self.keys)

    def _table(
        self, canvas: Canvas, box: Rect, rows: tuple[Row, ...], *, style: ScheduleStyle
    ) -> None:
        """One table: header band, ruled columns, banded rows, boxed outline."""
        widths = self._widths(box.width)
        header = box.y + self.header_height
        body = self._height_of(rows, box.width)

        # Header band first, so the column rules and headings sit on top of it.
        canvas.rect(
            "SCHEDULE_HEADER_BAND",
            Rect(box.x, box.y, box.width, self.header_height),
            layer="LEGEND",
            fill=style.band,
            opacity=Decimal("0.85"),
        )

        x = box.x
        baseline = _baseline(box.y, self.heading_size, self.header_height)
        for (_, title, _), width in zip(self.keys, widths, strict=True):
            # Fitted to the column, exactly as every cell beneath it is. The
            # heading used to be drawn unmeasured -- `width` advanced the pen
            # and nothing else -- so a narrow building put `L X W` through
            # `PRODUCT`. It is the same defect the cells had, in the same
            # module, and it survived the fix that closed the cells.
            #
            # Truncated rather than wrapped: the header band is one line deep
            # by construction, so a second line would be drawn outside it.
            fitted = self.metrics.truncate(
                title,
                self.heading_size,
                (width - Units(_CELL_PAD) * 2).value,
                bold=True,
            )
            canvas.text(
                "SCHEDULE_HEADING",
                Point(x + Units(_CELL_PAD), baseline),
                fitted,
                layer="LEGEND",
                size=self.heading_size,
                fill=style.ink_muted,
                family=style.sans,
                weight="bold",
                letter_spacing=Decimal("1.1"),
                advance=self.metrics.advance(
                    fitted, self.heading_size, bold=True, letter_spacing=Decimal("1.1")
                ),
            )
            x = x + width

        def rule(x1: Units, y1: Units, x2: Units, y2: Units, weight: str) -> None:
            canvas.path(
                "SCHEDULE_RULE",
                f"M{x1.value},{y1.value} L{x2.value},{y2.value}",
                Rect(x1, y1, x2 - x1, y2 - y1),
                layer="LEGEND",
                stroke=style.ink_muted,
                stroke_width=Decimal("1.1") if weight == "heavy" else Decimal("0.5"),
                fill="none",
                opacity=Decimal("1") if weight == "heavy" else Decimal("0.55"),
            )

        bottom = header + body
        # Outline and header rule heavy; the column separators light, so the
        # table reads as columns of values rather than as a grid of boxes.
        rule(box.x, box.y, box.right, box.y, "heavy")
        rule(box.x, header, box.right, header, "heavy")
        rule(box.x, bottom, box.right, bottom, "heavy")
        rule(box.x, box.y, box.x, bottom, "heavy")
        rule(box.right, box.y, box.right, bottom, "heavy")
        edge = box.x
        for width in widths[:-1]:
            edge = edge + width
            rule(edge, box.y, edge, bottom, "light")

        y = header
        for index, row in enumerate(rows):
            cells = self._cells_of(row, box.width)
            tall = self.row_height * max(len(lines) for lines in cells)
            # A banded background rather than a rule per row: at this pitch a
            # rule between every pair of rows is more ink than the rows carry.
            if index % 2 == 0:
                canvas.rect(
                    "SCHEDULE_BAND",
                    Rect(box.x, y, box.width, tall),
                    layer="LEGEND",
                    fill=style.band,
                    opacity=Decimal("0.4"),
                    owner_id=row.room_id,
                )
            baseline = _baseline(y, self.text_size, self.row_height)
            x = box.x
            for (key, _, _), width, runs in zip(self.keys, widths, cells, strict=True):
                for offset, run in enumerate(runs):
                    canvas.text(
                        "SCHEDULE_CELL",
                        # The full cell pad, matching what the wrap limit gave
                        # up. Insetting the text by half of what was reserved
                        # left every column sitting closer to its own rule than
                        # to the next, which is the crowding a reader sees
                        # before they notice the overflow.
                        Point(x + Units(_CELL_PAD), baseline + self.row_height * offset),
                        run,
                        layer="LEGEND",
                        size=self.text_size,
                        fill=style.ink if key in {"room", "item"} else style.ink_soft,
                        family=style.sans,
                        weight="bold" if key == "room" else "normal",
                        advance=self.metrics.advance(run, self.text_size, bold=key == "room"),
                        owner_id=row.room_id,
                        # The unit symbol is case-sensitive: metres, not mega.
                        verbatim=key == "dims",
                    )
                x = x + width
            y = y + tall
