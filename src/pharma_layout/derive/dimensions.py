"""Room dimensions: the three-component area formula.

A room's size is the sum of three parts, never averaged and never individually
capped:

1. **Packed equipment footprint** -- every linked item's footprint, combined by
   one fixed packing formula so the same equipment set always packs identically.
2. **Personnel circulation buffer** -- a fixed allowance for operator movement
   and access around that footprint.
3. **Process-specific buffer** -- a further allowance where the operation
   matches a pattern flagged as needing extra clearance, and *omitted entirely*
   otherwise rather than added as zero-with-a-note.

The sum is an optimum area. Expressing it as a rectangle introduces a second
constraint: the result must not exceed a fixed multiple of that optimum, so a
long thin room cannot quietly acquire fifty per cent more floor than the
calculation justified. Where the target elongation would breach the cap, both
sides scale back proportionally -- but never below the packed equipment
footprint, which is an absolute floor. Equipment that does not fit in its own
room is not a rounding question.

This matters more than it looks. Card geometry is derived from these values, so
every number here propagates into every coordinate on the drawing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.derive.shelves import extent, order
from pharma_layout.errors import DeriveError, LimitExceeded
from pharma_layout.model.dim import Dim
from pharma_layout.model.entities import SourceRecord
from pharma_layout.model.enums import Confidence, SizingMethod, Zone
from pharma_layout.model.trace import RuleTrace
from pharma_layout.model.units import Metres, SquareMetres
from pharma_layout.normalize.resolver import RuleSet, VocabularyReport
from pharma_layout.text import slug

__all__ = ["DimensionResolver", "DimensionResult", "parse_footprint", "shelf_pack"]


def _over_capacity_advice(record: SourceRecord) -> str:
    """What to actually do about a line that sizes past what a room can hold.

    The old advice was to raise the ceiling or reduce the input, and both are
    wrong for the case that produces this. A count in the hundreds is §8
    reporting that the machine chosen for this operation cannot carry the
    product's volume; drawing it would be a room with two hundred dryers in it,
    and raising the ceiling only moves where that room gets drawn.

    The remedy is the equipment tier, and the message names the one in play so
    a reader can see which way to move. The config knob stays mentioned last,
    for the genuine case of an input whose count really is that large.
    """
    tier = (record.equipment_name or "").split(" ", 2)[0].casefold()
    step = (
        "This is the least automated tier. Re-run on `2 - Budget` or "
        "`1 - Premium`: a faster machine carries the same volume in fewer units."
        if tier.startswith("manual")
        else "Re-run on a more automated tier -- `1 - Premium` is the fastest -- "
        "so the same volume needs fewer machines."
    )
    return (
        f"{step} The Consolidated Equipment Options Report compares all three "
        f"side by side. If the count is genuinely intended, raise "
        f"`limits.max_equipment_qty_per_row`."
    )


#: ``2.0 x 1.5``, ``2.0*1.5``, and the same with U+00D7 between the numbers.
#: Deliberately strict: exactly two positive numbers and an optional metre mark.
#: A three-number cell is refused rather than read as length-by-width-by-height,
#: because which two of the three sit on the floor is a guess, and guessing is
#: the thing this column exists to stop.
_FOOTPRINT_TEXT: Final = re.compile(
    # U+00D7 is written as an escape rather than as itself. A spreadsheet
    # autocorrects a typed `2x1.5` into it, so the reader has to accept both --
    # but the two glyphs are indistinguishable in a diff, and a pattern nobody
    # can proofread is how one of them silently stops being accepted.
    "^(\\d+(?:\\.\\d+)?)\\s*[x\\u00d7*]\\s*(\\d+(?:\\.\\d+)?)\\s*(?:m|metres?|meters?)?$",
    re.IGNORECASE,
)


def parse_footprint(text: str) -> Dim | None:
    """A stated footprint as a :class:`Dim`, or ``None`` where it cannot be read.

    ``None`` means *unreadable*, never *absent*: the caller distinguishes the
    two, because a blank cell is silence and a cell holding ``"approx 2m"`` is a
    reviewer question.
    """
    match = _FOOTPRINT_TEXT.match(text.strip())
    if match is None:
        return None
    length, width = Decimal(match.group(1)), Decimal(match.group(2))
    if length <= 0 or width <= 0:
        return None
    return Dim(Metres(length), Metres(width))


@dataclass(frozen=True, slots=True)
class DimensionResult:
    dims: Dim
    confidence: Confidence
    trace: RuleTrace
    optimum: SquareMetres
    footprint: SquareMetres
    #: Which of the two paths above produced `dims`. Recorded here rather than
    #: re-derived later from "does the room have records": the branch that
    #: decided it is right here, and a second place asking the same question is
    #: a second place that can answer it differently.
    method: SizingMethod = SizingMethod.EQUIPMENT


def _ceil(value: Decimal) -> Decimal:
    """One length, rounded *up* to one decimal.

    Up, because these are floors a room has to clear. Rounding the usual way
    would let a 6.04 m machine be answered with a 6.0 m room, which is the exact
    class of defect a floor exists to prevent.
    """
    return value.quantize(Decimal("0.1"), rounding=ROUND_CEILING)


def _ceil_sides(box: Dim) -> tuple[Metres, Metres]:
    """A rectangle's long and short side, each rounded *up* to one decimal.

    Up, because this is a floor a room has to clear. Rounding it the usual way
    would let a 6.04 m machine be answered with a 6.0 m room, which is the exact
    class of defect the floor exists to prevent.
    """
    step = Decimal("0.1")
    sides = sorted((box.length.value, box.width.value), reverse=True)
    return tuple(  # type: ignore[return-value]
        Metres(side.quantize(step, rounding=ROUND_CEILING)) for side in sides
    )


def shelf_pack(footprints: tuple[Dim, ...]) -> Dim | None:
    """Combine several equipment footprints into one packed *rectangle*.

    Next-fit decreasing-height shelving: sort by depth, lay items along a shelf
    until the row is as wide as it is going to get, start another. Deterministic
    once the input is sorted, which it always is here.

    The alternative -- summing bare areas -- understates the real footprint
    because it assumes items tessellate perfectly, and a filling line does not
    slot into the gap beside a lyophiliser. Shelving keeps the wasted strip
    above each shorter item, which is closer to how equipment actually sits.

    **The shape is returned, not just the area.** Every shelf is the same width,
    so the packed area was always ``shelf_width x sum(shelf depths)`` -- a
    rectangle the old signature computed and then threw away. Keeping it is what
    lets a caller ask the question area alone cannot answer: *does this actually
    fit?* A 6.0 x 1.8 m depyrogenation tunnel is 10.8 m2, and a room of 22.6 m2
    comfortably clears that on area while being 5.5 m long -- half a metre too
    short to put the tunnel in. ``.area`` is unchanged, to the digit.

    ``None`` where there is nothing to pack: :class:`Dim` is positive by
    construction, so a zero rectangle is not a value this can return.
    """
    if not footprints:
        return None

    ordered = sorted(footprints, key=lambda d: (-d.width.value, -d.length.value))
    shelf_width = max(d.length for d in ordered)

    depth = Metres(Decimal(0))
    run = Metres(Decimal(0))
    tallest = Metres(Decimal(0))
    for item in ordered:
        if run.value > 0 and (run + item.length).value > shelf_width.value:
            depth = depth + tallest
            run, tallest = Metres(Decimal(0)), Metres(Decimal(0))
        run = run + item.length
        tallest = max(tallest, item.width)
    return Dim(shelf_width, depth + tallest)


@dataclass(frozen=True, slots=True)
class DimensionResolver:
    """Computes room dimensions from equipment and configuration."""

    footprints: tuple[tuple[str, tuple[Decimal, Decimal]], ...]
    fallback: tuple[Decimal, Decimal]
    key_chain: tuple[str, ...]
    distinct_category_only: bool
    honour_quantity: bool
    max_qty_per_row: int
    circulation: Decimal
    process_buffers: RuleSet
    elongation: Decimal
    inflation_cap: Decimal
    footprint_is_floor: bool
    by_zone: tuple[tuple[str, tuple[Decimal, Decimal]], ...]

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> DimensionResolver:
        role = config.text("dimensions.category_role_default")
        chains = config.mapping("dimensions.footprint_key_chain_by_role")
        pair = config.seq("dimensions.equipment_footprint_fallback")
        return cls(
            footprints=tuple(
                sorted(
                    (slug(k), (Decimal(str(v[0])), Decimal(str(v[1]))))
                    for k, v in config.mapping("dimensions.equipment_footprint").items()
                )
            ),
            fallback=(Decimal(str(pair[0])), Decimal(str(pair[1]))),
            key_chain=tuple(str(f) for f in chains[role]),
            distinct_category_only=config.flag("dimensions.distinct_category_only"),
            honour_quantity=config.flag("dimensions.honour_stated_quantity"),
            max_qty_per_row=config.integer("limits.max_equipment_qty_per_row"),
            circulation=config.decimal("dimensions.personnel_circulation_buffer_m2"),
            process_buffers=RuleSet.from_config(
                "operation",
                "dimensions.process_buffer_by_pattern",
                config.rules("dimensions.process_buffer_by_pattern"),
                config.integer("limits.regex_timeout_ms"),
            ),
            elongation=config.decimal("dimensions.elongation_ratio"),
            inflation_cap=config.decimal("dimensions.max_inflation_multiple"),
            footprint_is_floor=config.flag("dimensions.footprint_is_absolute_floor"),
            by_zone=tuple(
                sorted(
                    (str(k), (Decimal(str(v[0])), Decimal(str(v[1]))))
                    for k, v in config.mapping("dimensions.room_dim_assumed_by_zone").items()
                )
            ),
        )

    # ------------------------------------------------------------- footprints

    def footprint_for(self, record: SourceRecord) -> tuple[Dim, str]:
        """One item's footprint, and the rule that produced it.

        **A footprint stated on the row wins outright.** The category table is
        compensation for a column the supplied matrices did not carry, and no
        estimate by category can beat the size of the machine actually
        specified. Where a row states one, the room stops resting on an
        engineering guess and the item is tagged CONFIRMED rather than DERIVED.

        A stated value that cannot be read is *not* treated as silence. It falls
        through to the table so the run still completes, but carries
        ``footprint.unreadable`` so the reviewer is told which cell to fix --
        the same posture the sharing resolver takes for a compatibility column
        nobody could interpret.
        """
        stated = (record.equipment_footprint_raw or "").strip()
        if stated:
            parsed = parse_footprint(stated)
            if parsed is not None:
                return parsed, "footprint.stated"
            return self._from_table(record)[0], "footprint.unreadable"
        return self._from_table(record)

    def _from_table(self, record: SourceRecord) -> tuple[Dim, str]:
        """The estimate by category, and the rule that found it.

        The key chain exists because ``Equipment Category`` means different
        things across source schemas -- an equipment type in one, an equipment
        class in another, a facility zone in a third. Trying the configured
        fields in order lets one table serve all three; the alternative is a
        whole facility silently receiving the fallback size.
        """
        table = dict(self.footprints)
        for field in self.key_chain:
            value = getattr(record, field, None) or getattr(record, f"equipment_{field}", None)
            if not value:
                continue
            hit = table.get(slug(value))
            if hit is not None:
                return Dim(Metres(hit[0]), Metres(hit[1])), f"footprint.{field}"
        return Dim(Metres(self.fallback[0]), Metres(self.fallback[1])), "footprint.fallback"

    # ------------------------------------------------------------- dimensions

    def resolve(
        self,
        records: tuple[SourceRecord, ...],
        zone: Zone,
        operation: str,
        *,
        subject: str,
        report: VocabularyReport,
    ) -> DimensionResult:
        """Compute one room's dimensions."""
        if not records:
            return self._from_zone(zone)

        chosen = self._contributing(records)
        footprints = self._footprints(chosen)
        box = shelf_pack(footprints)
        packed = SquareMetres(Decimal(0)) if box is None else box.area

        extra = Decimal(0)
        buffer_rule = "process_buffer.none"
        # Partial by design: the spec omits the buffer entirely for a
        # non-matching room rather than adding zero.
        resolution = self.process_buffers.try_resolve(operation, subject=subject, report=report)
        if resolution is not None and resolution.matched and resolution.value is not None:
            extra = Decimal(str(resolution.value))
            buffer_rule = resolution.rule_id

        optimum = packed + SquareMetres(self.circulation) + SquareMetres(extra)
        dims = self._as_rectangle(optimum, box, footprints)

        inputs = {
            "items": str(len(chosen)),
            "packed_footprint_m2": str(packed.value),
            "circulation_m2": str(self.circulation),
            "process_buffer_m2": str(extra),
            "process_buffer_rule": buffer_rule,
            "optimum_m2": str(optimum.value),
            "inflation": str(dims.area.ratio_to(optimum).quantize(Decimal("0.001"))),
        }
        # Only where it bit. A room the area formula already sized correctly
        # says nothing, so the appearance of this line is itself the finding:
        # this room is larger than its area calls for because a machine in it
        # would not otherwise fit.
        if box is not None and dims.area.value > 0:
            grown = self._as_rectangle(optimum, None)
            if grown != dims:
                inputs["packed_footprint_m"] = f"{box.length.value} x {box.width.value}"
                inputs["grown_to_contain_equipment_from"] = (
                    f"{grown.length.value} x {grown.width.value} m"
                )

        trace = RuleTrace.of(
            "dim.three_component_area",
            f"{dims.length.value} x {dims.width.value} m",
            confidence=Confidence.DERIVED,
            inputs=inputs,
            spec_ref="dimensions.formula",
        )
        return DimensionResult(
            dims, Confidence.DERIVED, trace, optimum, packed, SizingMethod.EQUIPMENT
        )

    def _footprints(self, chosen: tuple[SourceRecord, ...]) -> tuple[Dim, ...]:
        """Every footprint that goes into the pack, once per machine.

        With ``honour_stated_quantity`` off -- the default -- a row contributes
        its footprint once however many machines it asks for, which is the
        behaviour every run has had. The column is not believed by default
        because it does not always mean what its name says: one supplied matrix
        computes it as ``ceil(daily production / rated throughput)`` and asks
        for 348 of one mill, which would build a 42 x 31 m milling room.

        With the flag on, the count is believed and bounded. A row past
        ``limits.max_equipment_qty_per_row`` is refused rather than drawn,
        because the flag exists to admit real counts and the ceiling is what
        stops it admitting a throughput calculation by mistake.
        """
        out: list[Dim] = []
        for record in chosen:
            dim = self.footprint_for(record)[0]
            if not self.honour_quantity:
                out.append(dim)
                continue
            if record.qty > self.max_qty_per_row:
                raise LimitExceeded(
                    "E-LIM-006",
                    f"Sizing this line needs {record.qty} of "
                    f"{record.equipment_name!r}, which is not a room.",
                    limit_key="limits.max_equipment_qty_per_row",
                    limit=self.max_qty_per_row,
                    observed=record.qty,
                    remediation=_over_capacity_advice(record),
                    context={
                        "sid": record.sid,
                        "equipment": record.equipment_name,
                        "option": record.option or "not stated",
                        "means": "§8 sizes a line as demand / (rated throughput x "
                        "operating hours x OEE). A count this high is a statement "
                        "about the equipment tier rather than about the building: "
                        "the machine chosen for this operation cannot carry this "
                        "product's volume, however many of them are bought.",
                    },
                )
            out.extend([dim] * max(record.qty, 1))
        return tuple(out)

    def _contributing(self, records: tuple[SourceRecord, ...]) -> tuple[SourceRecord, ...]:
        """Which records contribute footprint area.

        With ``distinct_category_only`` a repeated category counts once: two
        identical filling lines listed separately usually mean one line recorded
        twice across products, not two machines on the floor. The flag exists
        because that reading is a judgement, not a fact.

        **The key is the category *and* the footprint, not the category alone.**
        "Recorded twice" is a claim that the two rows describe one machine, and
        two rows stating different sizes refute it: whatever they are, they are
        not the same object. Deduplicating on the label alone kept the first row
        by source id and dropped the other, so a room holding a 6.0 x 2.5 line
        for one product and a 9.0 x 4.0 line for another was sized for the 6.0 --
        chosen by nothing but which row the spreadsheet happened to list first,
        and reported nowhere. ``footprint_is_absolute_floor`` cannot catch it
        either, because the floor is computed from what survives this method.

        On a two-product facility this is not a corner case: 19 of 43 rooms in
        the supplied matrix hold one row per product under a shared category. It
        is latent only because a footprint read from the table is a function of
        the category, so both rows always agreed. A stated footprint is per row,
        and can differ.
        """
        if not self.distinct_category_only:
            return tuple(sorted(records, key=lambda r: r.sid))
        seen: dict[tuple[str, Dim], SourceRecord] = {}
        for record in sorted(records, key=lambda r: r.sid):
            key = (slug(record.equipment_category), self.footprint_for(record)[0])
            held = seen.get(key)
            # The survivor is the row asking for the most machines, not the row
            # the spreadsheet happened to list first. Under campaign scheduling
            # -- which is what sharing a room already asserts -- a room serving
            # a product needing five and another needing three must hold five.
            # Taking the first row would make that depend on sheet order. With
            # `honour_stated_quantity` off, qty reaches nothing and every row in
            # a group carries the same footprint by construction of the key, so
            # this changes which record is kept and nothing that is drawn.
            if held is None or (record.qty, held.sid) > (held.qty, record.sid):
                seen[key] = record
        # By source id rather than by the key: `shelf_pack` sorts its own input,
        # so this ordering reaches nothing that depends on it, and matching the
        # branch above keeps one order for the method rather than two.
        return tuple(sorted(seen.values(), key=lambda r: r.sid))

    def _as_rectangle(
        self, optimum: SquareMetres, packed: Dim | None, footprints: tuple[Dim, ...] = ()
    ) -> Dim:
        """Express an area as a rectangle under the inflation cap.

        Two floors, and they are not the same floor. The area floor keeps a room
        from being smaller than the square metres its equipment occupies; the
        *linear* floor keeps it from being the wrong shape to hold them. Area
        alone does not settle it, because the room is built at a fixed
        elongation and the equipment is whatever shape it is: a 6.0 x 1.8 m
        depyrogenation tunnel needs 10.8 m2 and gets a 22.6 m2 room, which
        clears the area floor twice over and is still 5.5 m long -- half a metre
        too short to put the tunnel in. This module's own opening paragraph
        already promised otherwise, and only the area half of it was true.
        """
        if optimum.value <= 0:
            raise DeriveError(
                "E-DRV-004",
                "A room computed to zero area.",
                remediation="Check `dimensions.personnel_circulation_buffer_m2`; the spec "
                "requires a room dimension never be blank, and a zero-area card is a blank "
                "by another name.",
                context={"optimum_m2": str(optimum.value)},
            )

        dims = Dim.from_area(optimum, self.elongation)
        ceiling = optimum * self.inflation_cap
        if dims.area.value > ceiling.value:
            shrink = ceiling.ratio_to(dims.area).sqrt()
            dims = dims.scaled(shrink)

        floor = SquareMetres(Decimal(0)) if packed is None else packed.area
        if self.footprint_is_floor and floor.value > 0 and dims.area.value < floor.value:
            grow = floor.ratio_to(dims.area).sqrt()
            dims = dims.scaled(grow)

        return self._contain(Dim(dims.length.quantize(1), dims.width.quantize(1)), footprints)

    def _contain(self, dims: Dim, footprints: tuple[Dim, ...]) -> Dim:
        """Grow the room until the arrangement that will be *drawn* in it fits.

        It used to grow the room to hold `shelf_pack`'s rectangle, which packs
        the footprints into a free rectangle of its own choosing. The placer
        packs them into the room's fixed length, and a pack constrained to a
        span is deeper than one free to pick its width -- so the two agreed on
        area and not on shape. Five rooms on the supplied matrix overflowed and
        every one of them on depth: `R-01` sized 5.1 x 3.8 for an arrangement
        drawn at 5.0 x 7.5.

        §8e names the question to ask instead -- "compute an analytic lower
        bound for each axis from the packed arrangement" -- so the length is
        settled first and the depth is read off the pack at that length, from
        the same function the placer uses.

        **One pass, because widening a span cannot deepen a shelf pack.** The
        length depends only on the boxes, never on the depth, so it is final
        before the depth is computed; the depth is then computed once at that
        final length. Sized for the *unturned* pack, which is the orientation
        the placer prefers and will therefore choose once it fits.

        Rounding goes up on the requirement and the room is compared after
        quantising, because rounding half-even can take a side *down* and a room
        rounded below the thing it has to hold is a defect reintroduced by the
        tidying step.
        """
        if not footprints or not self.footprint_is_floor:
            return dims
        boxes = order(tuple((f.length.value, f.width.value) for f in footprints))
        longest = max(max(b) for b in boxes)
        length = max(dims.length.value, dims.width.value, longest)
        _along, depth = extent(length, boxes, turn_first=False)
        short = min(dims.length.value, dims.width.value)
        return Dim(
            Metres(_ceil(length)),
            Metres(_ceil(max(short, depth))),
        )

    def _from_zone(self, zone: Zone) -> DimensionResult:
        """Fallback for a room with no equipment linkage.

        Tagged ASSUMED rather than DERIVED: nothing about the input determined
        this size, and the register must say so.
        """
        table = dict(self.by_zone)
        pair = table.get(zone)
        if pair is None:
            raise DeriveError(
                "E-DRV-011",
                f"No assumed dimensions for zone {zone!r}.",
                remediation=f"Add it to `dimensions.room_dim_assumed_by_zone`. "
                f"Known: {', '.join(sorted(table))}",
                context={"zone": zone},
            )
        dims = Dim(Metres(pair[0]), Metres(pair[1]))
        trace = RuleTrace.of(
            "dim.zone_default",
            f"{pair[0]} x {pair[1]} m",
            confidence=Confidence.ASSUMED,
            inputs={"zone": zone},
            spec_ref="dimensions.room_dim_assumed_by_zone",
            note="No equipment linkage, so the zone's assumed range applies.",
            matched=False,
        )
        return DimensionResult(
            dims,
            Confidence.ASSUMED,
            trace,
            dims.area,
            SquareMetres(Decimal(0)),
            SizingMethod.ROLE,
        )
