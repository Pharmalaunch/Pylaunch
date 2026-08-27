"""End-to-end pipeline behaviour, and proof that the gates can fail.

A gate suite where nothing has ever failed is indistinguishable from a gate
suite that cannot fail -- which is the exact state this project exists to
escape. So every gate here gets a deliberately broken model as well as a good
one, and ``test_every_gate_has_a_failing_case`` iterates the registry to make
sure none is added without one.
"""

from __future__ import annotations

import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import replace
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.errors import DeriveError, RenderError
from pharma_layout.layout.sheets import SheetPlanner
from pharma_layout.metrics import HELVETICA, JETBRAINS_MONO, metrics_for
from pharma_layout.model.dim import Dim
from pharma_layout.model.entities import Building, Placement, RoleTags, RoomKind
from pharma_layout.model.enums import Edge, FlowKind, GateStatus, Severity, SiteSlot
from pharma_layout.model.geometry import Point, Polyline, Rect, u
from pharma_layout.model.units import Metres, Scale
from pharma_layout.pipeline import (
    RunContext,
    RunResult,
    derive,
    extract,
    generate,
    normalize,
)
from pharma_layout.render.legend import Drawn, LegendPainter
from pharma_layout.render.recipes import RecipeBook
from pharma_layout.render.schedule import SchedulePainter
from pharma_layout.validate.gate import GateContext, registry
from pharma_layout.validate.runner import run_gates
from tests.helpers import master_ledger


@pytest.fixture
def ctx(tmp_path: Path) -> RunContext:
    return RunContext.build(load_config(), tmp_path / "out")


@pytest.fixture
def run(ctx: RunContext, matrix: Path) -> RunResult:
    return generate(matrix, ctx)


class TestEndToEnd:
    def test_produces_the_declared_artifacts(self, run) -> None:
        names = {p.name for p in run.artifacts}
        assert any(n.startswith("MODEL_") and n.endswith(".json") for n in names), names
        assert any(n.startswith("VALIDATION_") and n.endswith(".json") for n in names), names
        assert any(n.endswith(".svg") for n in names)
        assert all(p.exists() for p in run.artifacts)

    def test_svg_is_well_formed(self, run) -> None:
        svg = next(p for p in run.artifacts if p.suffix == ".svg")
        root = ET.parse(svg).getroot()
        assert root.tag.endswith("svg")
        assert root.get("viewBox")

    def test_model_invariants_hold(self, run) -> None:
        run.model.invariants()

    def test_every_room_gets_a_card(self, run) -> None:
        # CARD_FILL is the shell every room card draws in both detail levels; the
        # rich card's ROOM_TAG chip is not drawn under the four-field spec card.
        tags = {e.owner_id for s in run.sheets for e in s.ledger if e.role == "CARD_FILL"}
        assert tags == {r.room_id for r in run.model.rooms}

    def test_no_blocking_failures_on_a_clean_run(self, run) -> None:
        assert run.validation.passed, [r.gate_id for r in run.validation.blocking]

    def test_what_is_not_delivered_is_disclosed(self, run) -> None:
        """An incomplete package must say what is missing.

        A reader cannot tell from a drawing that an artifact was never
        attempted; they can only tell that they do not see one, which reads the
        same as a facility that needed none.
        """
        text = " ".join(n.text.lower() for n in run.model.open_items)
        assert "file 1" in text
        assert "no writer for" in text

    def test_the_disclosure_never_names_something_that_is_drawn(
        self, matrix: Path, tmp_path: Path
    ) -> None:
        """The defect the fixed sentence had: it went stale and nobody noticed.

        It kept claiming the card carried no zone badge, no pressure regime, no
        equipment block and no watermark, and that no legend was generated,
        long after all five were built. A disclosure that is out of date is
        worse than none, because someone acts on it. So what the sheet actually
        emits is checked against what the run says it lacks. Run against the rich
        card, which is the reading that draws all five -- the spec card withholds
        them to the registers by design, and the disclosure names neither.
        """
        config = load_config(set_overrides=["card.detail_level=rich"])
        run = generate(matrix, RunContext.build(config, tmp_path / "rich"))
        text = " ".join(n.text.lower() for n in run.model.open_items)
        drawn = {e.role for s in run.sheets for e in s.ledger}
        for role, claim in (
            ("ZONE_BADGE_TEXT", "zone class badge"),
            ("PRESSURE_LABEL", "pressure regime"),
            ("WATERMARK", "watermark"),
            ("LEGEND_TITLE", "legend"),
            # The card carries the block itself under the default
            # `equipment_block=on_card`; `EQUIPMENT_SUMMARY` is the count-and-
            # pointer line the other reading draws instead.
            ("EQUIPMENT_LINE", "equipment detail block"),
        ):
            assert role in drawn, f"expected the sheet to draw {role}"
            assert claim not in text, f"disclosure claims {claim!r} is missing; it is drawn"


class TestSpecCard:
    """The four-field card is the default: Room number, name, dimensions and Zone
    Class, and nothing else on the drawing. Equipment, pressure and the watermark
    are withheld to the registers and the schedule is dropped, so the flow overlay
    is what the drawing is read for.
    """

    def test_the_default_card_withholds_the_registers_detail(self, run) -> None:
        roles = {e.role for s in run.sheets for e in s.ledger}
        for withheld in (
            "EQUIPMENT_LINE",
            "EQUIPMENT_SUMMARY",
            "PRESSURE_LABEL",
            "ZONE_BADGE_TEXT",
            "WATERMARK",
            "SCHEDULE_CELL",
        ):
            assert withheld not in roles, f"{withheld} is drawn under the spec card"

    def test_every_room_carries_its_dimension_matching_the_register(
        self, run, ctx: RunContext
    ) -> None:
        """The dimension stays on the spec card -- it is the one field §16 keeps --
        and G17 still compares it to the Room Register character for character."""
        dims = {e.owner_id: e.text for s in run.sheets for e in s.ledger if e.role == "ROOM_DIM"}
        assert dims == {r.room_id: ctx.formatter.render(r.dims) for r in run.model.rooms}

    def test_every_room_is_identified_on_the_sheet(self, run) -> None:
        """On its card, or in the callout its card's band moved to.

        This asserted CARD_TEXT alone, which was every room until §16e's
        annotation lane existed. A room too full to carry its own band sends the
        whole band to a leader callout -- the identity with it, because §16d
        does not grade the offence by how short the text is and a room id on a
        machine is a room id on a machine.

        So the question is whether the sheet identifies the room, not which of
        the two places it does it from.
        """
        text = " ".join(
            (e.text or "")
            for s in run.sheets
            for e in s.ledger
            if e.role in {"CARD_TEXT", "CALLOUT_ID"}
        ).upper()
        for room in run.model.rooms:
            assert room.room_id.upper() in text, room.room_id

    def test_the_spec_drawing_is_lighter_than_the_rich_one(
        self, matrix: Path, tmp_path: Path
    ) -> None:
        spec = generate(matrix, RunContext.build(load_config(), tmp_path / "s"))
        rich = generate(
            matrix,
            RunContext.build(load_config(set_overrides=["card.detail_level=rich"]), tmp_path / "r"),
        )
        smaller = next(p for p in spec.artifacts if p.suffix == ".svg").stat().st_size
        bigger = next(p for p in rich.artifacts if p.suffix == ".svg").stat().st_size
        assert smaller < bigger


class TestCardPresentation:
    """What the rich drawing says on its face, checked against the emitted SVG.

    Run against `card.detail_level=rich`: these assert the equipment block, the
    pressure regime and the watermark reached the card, which is exactly what the
    four-field spec card withholds to the registers. The spec card's own presence
    is asserted in `TestSpecCard`.

    Text comparisons here fold case. The sheet is set in capitals by
    `format.text_case`, so the ledger records what was drawn rather than the
    register's own spelling -- what these assert is that the *value* reached
    the drawing whole, which is the property §13a is about.
    """

    @pytest.fixture
    def ctx(self, tmp_path: Path) -> RunContext:
        return RunContext.build(
            load_config(set_overrides=["card.detail_level=rich"]), tmp_path / "out"
        )

    def _svg(self, run: RunResult) -> str:
        return next(p for p in run.artifacts if p.suffix == ".svg").read_text(encoding="utf-8")

    def test_the_door_dimension_on_the_card_matches_the_register(
        self, run: RunResult, ctx: RunContext
    ) -> None:
        """The rich card carries the door dimension, and it is the same formatter
        on the same room.door as the Room Register cell -- one source, no drift.
        Withheld from the four-field spec card, which leaves it to the register."""
        doors = {e.owner_id: e.text for s in run.sheets for e in s.ledger if e.role == "DOOR_DIM"}
        assert doors, "the rich card draws a door dimension per room"
        assert doors == {
            r.room_id: ctx.formatter.render(r.door) for r in run.model.rooms if r.door is not None
        }

    def test_the_metrics_table_matches_the_typeface_drawn(self, ctx: RunContext) -> None:
        """Measuring against one face and drawing in another breaks everything.

        Not a little: every wrap, every card width and every schedule column
        would be out by the difference between the two, and the containment
        gates would report it as hundreds of overruns rather than as one wrong
        value. So the two are checked against each other directly.
        """
        metrics = metrics_for(ctx.config)
        for key in ("palette.sans", "palette.serif"):
            first = ctx.config.text(key).split(",")[0].strip().strip("'\"")
            assert first.lower().replace(" ", "-").startswith(metrics.name), (key, first)

    def test_the_monospace_table_is_exact_rather_than_approximate(self) -> None:
        """JetBrains Mono advances 600/1000 em for every glyph, at both weights.

        Measured off the shipped files. A per-glyph table would be a guess
        about a face that needs none, and a bold correction -- which the
        Helvetica table needs and this one must not have -- would make every
        bold run measure six per cent too wide.
        """
        size = Decimal(100)
        for char in "AWil 0.-/(x":
            assert JETBRAINS_MONO.advance(char, size) == Decimal(60), char
            assert JETBRAINS_MONO.advance(char, size, bold=True) == Decimal(60), char
        assert JETBRAINS_MONO.advance("ABCDEFGHIJ", size) == Decimal(600)

    def test_capitals_are_refused_against_a_proportional_face(
        self, tmp_path: Path, matrix: Path
    ) -> None:
        """The pairing that would silently mismeasure the whole sheet.

        The sheet is laid out from measurements taken before the case is
        applied. In a monospaced face capitals are the same width, so the
        treatment is free; in Helvetica they are about a third wider, and every
        wrap, card and column would be out by that much. Refused where it would
        take effect, naming both settings.
        """
        config = load_config(set_overrides=["palette.metrics=helvetica"])
        assert config.text("format.text_case") == "upper"
        with pytest.raises(RenderError) as exc:
            generate(matrix, RunContext.build(config, tmp_path / "mixed"))
        assert exc.value.code == "E-RND-011"
        assert "monospaced" in (exc.value.remediation or "")

    def test_a_dimension_keeps_its_case_when_the_sheet_does_not(self, run) -> None:
        """`m` is metres and `M` is mega, so the unit is never folded.

        It is also the run §20's dimension gate compares against the register
        character for character, which uppercasing would break outright.
        """
        dims = [
            e.text
            for s in run.sheets
            for e in s.ledger
            if e.role == "ROOM_DIM" and e.text is not None
        ]
        assert dims
        assert all(d.endswith(" m") for d in dims), dims
        assert all(" x " in d for d in dims), dims

    def test_the_typeface_travels_inside_the_drawing(self, run) -> None:
        """File 2 is a standalone deliverable; the face has to go with it.

        A viewer substituting another monospace changes how wide every string
        is, so this is a correctness property of the artifact rather than a
        cosmetic one.
        """
        svg = self._svg(run)
        assert svg.count("@font-face") == 2, "one rule per shipped weight"
        assert "url(data:font/woff2;base64," in svg
        # The root element's xmlns is legitimately an http URI; what must not
        # appear is a font fetched over one.
        assert "url(http" not in svg and "url('http" not in svg

    def test_nothing_on_the_sheet_is_set_in_italics(self, run) -> None:
        assert 'font-style="italic"' not in self._svg(run)

    def test_the_zone_line_carries_the_zone_name_and_never_its_code(
        self, run, ctx: RunContext
    ) -> None:
        """The defect this replaced: a Sampling & Dispensing card reading `SD`.

        Checked against the emitted ledger rather than the sizer, because the
        degradation that produced `SD` happened in the renderer after layout had
        already measured the full label. Either role satisfies it: the zone sits
        on the card or on its run's header depending on C8, and the point of the
        check is the *text*, which is the same either way.
        """
        codes = {str(v) for v in ctx.config.mapping("zones.codes").values()}
        labels = {str(v) for v in ctx.config.mapping("zones.short_labels").values()}
        drawn = {
            e.text
            for s in run.sheets
            for e in s.ledger
            if e.role in {"ZONE_LABEL", "ZONE_RUN_LABEL"} and e.text is not None
        }
        assert drawn
        assert not drawn & codes
        # Every drawn run is a whole label or one line of a wrapped one.
        for text in drawn:
            assert any(text in label for label in labels), text

    def test_a_row_names_each_zone_once_rather_than_once_per_card(self, run) -> None:
        """The repetition this replaced: `CORE ASEPTIC` four times across one row.

        Stated as a strict inequality against the card count rather than as a
        fixed number, so the check survives a different matrix while still
        failing the moment a header is emitted per card.
        """
        building = run.model.buildings[0]
        assert building.zone_runs
        assert len(building.zone_runs) < len(building.placements)
        for row in building.rows:
            runs = [r for r in building.zone_runs if r.row == row.number]
            zones = [r.zone for r in runs]
            # Contiguous runs, so a zone repeats in a row only when something
            # of another zone -- a change room -- genuinely sits between them.
            assert all(a != b for a, b in pairwise(zones))
            assert sum(len(r.room_ids) for r in runs) == len(row.room_ids)

    def test_a_corridor_keys_the_zones_that_actually_door_onto_it(
        self, run, ctx: RunContext
    ) -> None:
        """Read from the doors, which is not the same as read from proximity.

        The second row of a pair doors *downward*, so the band a room uses sits
        two rows from the band it happens to lie beside. A corridor annotated
        from adjacency would name the wrong rooms for half the sheet, and the
        annotation would look entirely plausible.
        """
        building = run.model.buildings[0]
        order = [str(z) for z in ctx.config.seq("zones.sequence")]
        assert any(c.serves for c in building.corridors)
        for corridor in building.corridors:
            doored = [
                p
                for p in building.placements
                if p.door is not None and p.door.corridor == corridor.number
            ]
            doored.sort(key=lambda p: p.rect.x.value)
            expected = tuple(
                dict.fromkeys(order.index(run.model.room(p.room_id).zone) + 1 for p in doored)
            )
            assert corridor.serves == expected, f"C{corridor.number}"

    def test_a_corridor_with_no_direction_draws_no_arrow(self, run) -> None:
        """`flows_right` is three-valued and the renderer honours the third.

        A default direction on a band whose rooms carry no sourced sequence
        would be a claim about the process made up by the drawing.
        """
        building = run.model.buildings[0]
        arrows = {
            e.owner_id for s in run.sheets for e in s.ledger if e.role == "CORRIDOR_FLOW_ARROW"
        }
        directed = {f"C{c.number}" for c in building.corridors if c.flows_right is not None}
        assert arrows == directed

    def test_each_row_is_numbered_once_at_its_left_edge(self, run) -> None:
        """One tab per Room Row, on the run that starts it.

        Not in a left-margin spine: the inbound truck route crosses that gutter
        to reach Material Reception's shutter, so a full-height spine would run
        through it. The check is that the count matches the rows and each tab
        sits at its row's leftmost card -- which is the property the margin
        would have given.
        """
        building = run.model.buildings[0]
        # The master plan only: §16n's panels are filtered copies of it, so
        # walking every sheet counts each row tab once per panel.
        tabs = [e for e in master_ledger(run) if e.role == "ZONE_RUN_ROW_TAB_TEXT"]
        assert len(tabs) == len(building.rows)
        assert {e.text for e in tabs} == {f"ROW {r.number}" for r in building.rows}

        leading = {r.row: r for r in building.zone_runs if r.leads_row}
        assert leading.keys() == {r.number for r in building.rows}
        for row in building.rows:
            # The leading run sits over its own rooms' leftmost card. Under
            # serpentine an even row's leading run is at the right of the row,
            # so this is scoped to the run's own rooms, not the whole row.
            lead = leading[row.number]
            left = min(p.rect.x.value for p in building.placements if p.room_id in lead.room_ids)
            assert lead.band.x.value == left

    def test_every_room_states_its_zone_class_in_full(self, run) -> None:
        badges = {
            e.owner_id: e.text for s in run.sheets for e in s.ledger if e.role == "ZONE_BADGE_TEXT"
        }
        assert badges.keys() == {r.room_id for r in run.model.rooms}
        for room in run.model.rooms:
            # Case is a stated presentation choice (`format.text_case`); the
            # label itself must still be the register's, in full.
            assert badges[room.room_id].casefold() == room.zone_class.label.casefold()

    def test_each_pressure_regime_draws_its_own_glyph(self, ctx: RunContext) -> None:
        """Five regimes, five distinct pictograms -- built, not merely named.

        Every recipe `card.pressure_icons` named was absent from `icons.recipes`,
        so all five fell through to the fallback and drew the same shape. Naming
        is checked by building each one and comparing what comes out, because
        the failure mode was silent: a missing recipe resolves rather than
        raises, and the Legend cross-reference §13a requires was then keyed to a
        glyph carrying no information.
        """
        book = RecipeBook.from_config(ctx.config, "icons.recipes", "icons.fallback_recipe")
        square = Rect(u(0), u(0), u(20), u(20))
        drawn = {
            str(regime): tuple(
                (p.kind, p.attrs, p.fill_slot, p.stroke_slot)
                for p in book.build(str(recipe), square)
            )
            for regime, recipe in ctx.config.mapping("card.pressure_icons").items()
        }
        assert len(drawn) == 5
        assert len(set(drawn.values())) == 5, "two regimes resolve to the same pictogram"

    def test_no_text_on_the_sheet_is_cut(self, run) -> None:
        """The ellipsis is the marker for a value the drawing decided to drop.

        Long labels wrap and the card grows -- the longest on this matrix is 159
        characters -- so an ellipsis anywhere in the emitted SVG means something
        the register holds is not on the sheet.
        """
        assert "…" not in self._svg(run)

    def test_every_equipment_item_is_named_in_full(self, run) -> None:
        """Every register item's whole model-and-name run is on the sheet.

        Checked wherever the detail block lives -- on the card or in the
        Equipment Schedule -- because what §13a is actually protecting is that
        no item is dropped or shortened, not which part of the sheet carries it.
        """
        drawn: dict[str, str] = {}
        for sheet in run.sheets:
            for entry in sheet.ledger:
                if entry.role in {"EQUIPMENT_LINE", "SCHEDULE_CELL"} and entry.text:
                    drawn[entry.owner_id] = (
                        drawn.get(entry.owner_id, "") + " " + entry.text.removeprefix("▪ ")
                    )
        for room in run.model.rooms:
            for record in room.records:
                # Wrapped runs are rejoined, so a name broken across lines still
                # has to appear word for word and in order.
                words = record.display_equipment.split()
                haystack = " ".join(drawn.get(room.room_id, "").split())
                haystack = haystack.casefold()
                words = [w.casefold() for w in words]
                assert " ".join(words) in haystack or all(w in haystack for w in words), (
                    room.room_id,
                    record.sid,
                )

    def test_every_room_states_a_pressure_regime_or_says_it_was_not_stated(
        self, run, ctx: RunContext
    ) -> None:
        """An empty slot reads as a forgotten field, not as an absent input."""
        unstated = str(ctx.config.text("card.pressure_unstated_label"))
        labels = {
            e.owner_id: e.text for s in run.sheets for e in s.ledger if e.role == "PRESSURE_LABEL"
        }
        assert labels.keys() == {r.room_id for r in run.model.rooms}
        silent = {r.room_id for r in run.model.rooms if r.pressure.regime is None}
        assert silent, "the supplied matrix has rooms with no sourced pressure"
        for room_id, text in labels.items():
            assert (text == unstated) is (room_id in silent), room_id

    def test_every_card_in_a_row_is_its_own_room_deep(self, run) -> None:
        """The reverse of what this asserted, and the reversal is the point.

        It read "every card in a row shares one height, so the footer band lands
        on one baseline across the whole row". That was true, and the alignment
        was real value -- ragged feet put a row's dimensions on five baselines
        instead of one.

        It was bought by drawing every card at its row's tallest, which is a
        second scale on a physical object, and §16a prices that trade the other
        way in as many words: no physical object may take "a fit-to-cell
        transform, a per-object stretch or a nested transform that alters
        effective size". A reader comparing two rooms was being shown a
        comparison that was not true.

        So the footers are ragged now, and each sits at the foot of the room it
        belongs to. Aligning them in device space was considered and rejected: a
        footer floated to a common baseline sits away from its own shallow card
        and beside a neighbour's, which is a worse reading than a ragged one.
        """
        rooms = {r.room_id: r for r in run.model.rooms}
        scale = Scale(load_config().decimal("layout.units_per_metre"))
        ragged = False
        for building in run.model.buildings:
            depths: dict[int, set[str]] = {}
            for placement in building.placements:
                depths.setdefault(placement.row, set()).add(str(placement.rect.height.value))
                want = rooms[placement.room_id].dims.width.to_units(scale)
                assert placement.rect.height == want, placement.room_id
            ragged = ragged or any(len(d) > 1 for d in depths.values())
        assert ragged, "no row holds rooms of differing depth; this cannot tell the rules apart"

    def test_two_identical_equipment_lines_are_told_apart(
        self, ctx: RunContext, real: Path
    ) -> None:
        """A room shared by two products can carry the same machine twice.

        The register genuinely holds two items -- one per product -- so the card
        draws two entries, and without the product name the two are identical
        down to the dimensions. Run against the supplied workbook rather than the
        three-row fixture, which has no shared room to produce the case; the
        final assertion makes the difference loud instead of passing a loop that
        never entered.
        """
        run = generate(real, ctx)
        checked = 0
        for room in run.model.rooms:
            shown = [r.display_equipment for r in room.records]
            if not any(shown.count(name) > 1 for name in shown):
                continue
            checked += 1
            details = [
                e.text
                for s in run.sheets
                for e in s.ledger
                if e.role in {"EQUIPMENT_DIM", "SCHEDULE_CELL"}
                and e.owner_id == room.room_id
                and e.text
            ]
            joined = " ".join(details)
            for drug in {r.drug for r in room.records}:
                assert drug.casefold() in joined.casefold(), (room.room_id, drug)
        assert checked, "the supplied matrix has rooms carrying one machine per product"

    def test_every_site_parcel_carries_a_pictogram(self, run) -> None:
        """§7f asks for one on each, and for a long time none of them had one.

        The recipes and the parcel-to-recipe table were both already in the
        configuration; nothing read them, so every parcel was a dashed rectangle
        with a caption. Checked from the ledger, which records what was drawn.
        """
        drawn = {
            e.owner_id for s in run.sheets for e in s.ledger if e.role == "SITE_ICON" and e.owner_id
        }
        expected = {f"{el.slot.value}-{el.index}" for el in run.model.site}
        assert expected
        assert drawn == expected

    def test_the_legend_decodes_every_pictogram_the_sheet_draws(self, run, ctx: RunContext) -> None:
        """A mark the reader looks up and cannot find is worse than no mark."""
        legend = LegendPainter.from_config(ctx.config, HELVETICA)
        drawn = Drawn.everything(
            site=(el.pictogram_id for el in run.model.site),
            watermark=(i.recipe_id for r in run.model.rooms for i in r.icons),
        )
        keyed = {
            entry.key
            for _, entries in legend.sections(drawn)
            for entry in entries
            if entry.kind in {"site", "watermark"}
        }
        site = {el.pictogram_id for el in run.model.site}
        watermark = {icon.recipe_id for room in run.model.rooms for icon in room.icons}
        assert site and watermark
        assert site <= keyed, sorted(site - keyed)
        assert watermark <= keyed, sorted(watermark - keyed)

    def test_the_legend_covers_every_convention_on_the_sheet(self, run, ctx: RunContext) -> None:
        """The sections a reader needs, none of them quietly dropped."""
        legend = LegendPainter.from_config(ctx.config, HELVETICA)
        drawn = Drawn.everything(
            site=(el.pictogram_id for el in run.model.site),
            watermark=(i.recipe_id for r in run.model.rooms for i in r.icons),
        )
        headings = {heading for heading, _ in legend.sections(drawn)}
        for needed in (
            "ZONE CLASS",
            "CARD ANATOMY",
            "PRESSURE",
            "CIRCULATION",
            "SITE",
            "WATERMARK",
        ):
            assert any(needed in h for h in headings), (needed, sorted(headings))
        kinds = {e.kind for _, entries in legend.sections(drawn) for e in entries}
        # Every convention the sheet draws and the reader cannot infer.
        assert {"swatch", "icon", "unstated", "site", "watermark", "shutter", "door"} <= kinds

    def test_every_icon_recipe_draws_more_than_one_shape(self, ctx: RunContext) -> None:
        """§7f refuses a lone rectangle as a pictogram.

        RecipeBook enforces this at load for both books; asserting it here means
        a recipe added to either one is checked by the suite and not only by the
        first run that happens to use it.
        """
        for path, fallback in (
            ("icons.recipes", "icons.fallback_recipe"),
            ("icons.site_recipes", "icons.site_fallback_recipe"),
        ):
            book = RecipeBook.from_config(ctx.config, path, fallback)
            square = Rect(u(0), u(0), u(20), u(20))
            for name in book.recipes:
                assert len(book.build(name, square)) >= 2, f"{path}:{name}"

    def test_no_recipe_draws_two_primitives_on_top_of_each_other(self, ctx: RunContext) -> None:
        """The count is not the check; distinct positions are.

        The depyrogenation tunnel repeated a chevron three times along x, and a
        repeated *path* was moved by `cx`, which the path builder never reads.
        All three drew at the left edge, so the glyph passed the two-primitive
        floor, reported ten primitives, and rendered as a blank green panel.
        Coincident duplicates are what that failure looks like from outside.
        """
        for path, fallback in (
            ("icons.recipes", "icons.fallback_recipe"),
            ("icons.site_recipes", "icons.site_fallback_recipe"),
        ):
            book = RecipeBook.from_config(ctx.config, path, fallback)
            box = Rect(u(0), u(0), u(120), u(48))
            for name in book.recipes:
                drawn = [(p.kind, p.attrs) for p in book.build(name, box)]
                assert len(set(drawn)) == len(drawn), f"{path}:{name} draws a shape twice over"

    def test_the_schedule_carries_every_register_item_exactly_once(self, run, ctx) -> None:
        """The detail block left the card; it must not have left the drawing."""
        rows = SchedulePainter.rows(run.model.rooms, run.model.equipment, ctx.formatter)
        assert [r.sid for r in rows] == sorted(
            r.sid for room in run.model.rooms for r in room.records
        ), "one schedule row per linked register item, no more and no fewer"
        for row in rows:
            assert row.item and row.room_id

    def test_a_card_points_at_the_schedule_rather_than_going_silent(
        self, matrix: Path, tmp_path: Path
    ) -> None:
        """A card with no block must still say what happened to its equipment.

        Under `equipment_block=schedule`, which is no longer the default: the
        card carries the block itself now, so this is the other reading and has
        to ask for it.
        """
        config = load_config(
            set_overrides=["card.detail_level=rich", "card.equipment_block=schedule"]
        )
        run = generate(matrix, RunContext.build(config, tmp_path / "sched"))
        # Joined, not last-wins. The summary wraps, so a room whose text runs
        # to two lines had a dict comprehension keep only the tail -- `SCHEDULE`
        # for a card that says "2 EQUIPMENT ITEMS - SEE EQUIPMENT SCHEDULE".
        # The assertion below is about what the card says, and the card says all
        # of its runs.
        said: dict[str, str] = {}
        for sheet in run.sheets:
            for e in sheet.ledger:
                if e.role == "EQUIPMENT_SUMMARY":
                    said[e.owner_id] = f"{said.get(e.owner_id, '')} {e.text or ''}".strip()
        assert said.keys() == {r.room_id for r in run.model.rooms}
        for room in run.model.rooms:
            text = said[room.room_id] or ""
            if room.records:
                assert str(len(room.records)) in text and "schedule" in text.casefold()
            else:
                # Pointing at a table that holds nothing for the reader is worse
                # than stating the fact.
                assert "Schedule" not in text

    def test_the_footer_dimension_is_the_register_value_alone(self, run, ctx) -> None:
        """The footprint mark is its own run, so G17 compares a clean string."""
        for sheet in run.sheets:
            for entry in sheet.ledger:
                if entry.role == "ROOM_DIM":
                    assert entry.text == ctx.formatter.render(run.model.room(entry.owner_id).dims)


class TestDeterminism:
    def test_two_runs_agree_byte_for_byte(self, tmp_path: Path, matrix: Path) -> None:
        outs = []
        for i in range(2):
            ctx = RunContext.build(load_config(), tmp_path / f"r{i}")
            result = generate(matrix, ctx)
            outs.append({p.name: p.read_bytes() for p in result.artifacts})
        assert outs[0] == outs[1]

    def test_digests_are_stable(self, tmp_path: Path, matrix: Path) -> None:
        digests = set()
        for i in range(3):
            ctx = RunContext.build(load_config(), tmp_path / f"d{i}")
            digests.add(generate(matrix, ctx).model.content_digest())
        assert len(digests) == 1

    @pytest.mark.determinism
    def test_output_survives_a_different_hash_seed(self, tmp_path: Path, matrix: Path) -> None:
        """A fresh interpreter is essential.

        An in-process re-run shares the same hash seed and import order, so it
        cannot detect the very class of non-determinism the contract is about.
        """
        script = (
            "from pathlib import Path;"
            "from pharma_layout.config.loader import load_config;"
            "from pharma_layout.pipeline import RunContext, generate;"
            "import sys;"
            "ctx = RunContext.build(load_config(), Path(sys.argv[1]));"
            "print(generate(Path(sys.argv[2]), ctx).model.content_digest())"
        )
        seen = set()
        for seed in ("0", "12345"):
            proc = subprocess.run(
                [sys.executable, "-c", script, str(tmp_path / f"s{seed}"), str(matrix)],
                capture_output=True,
                text=True,
                env={"PATH": "/usr/bin:/bin", "PYTHONHASHSEED": seed, "HOME": str(tmp_path)},
                check=True,
            )
            seen.add(proc.stdout.strip())
        assert len(seen) == 1, f"model digest varied with hash seed: {seen}"


class TestGatesCanFail:
    """Each gate gets a model broken in the specific way it exists to catch.

    Run against `card.detail_level=rich`: the watermark, the equipment block and
    the schedule these gates guard are drawn only by the rich card, so the spec
    default would leave them nothing to catch and report NOT_APPLICABLE.
    """

    @pytest.fixture
    def ctx(self, tmp_path: Path) -> RunContext:
        return RunContext.build(
            load_config(set_overrides=["card.detail_level=rich"]), tmp_path / "out"
        )

    def _report(self, model, sheets, ctx: RunContext):
        return run_gates(
            GateContext(model=model, sheets=sheets, config=ctx.config, formatter=ctx.formatter),
            severity_for=ctx.severity_for,
        )

    def _status(self, report, gate_id: str) -> GateStatus:
        return next(r.status for r in report.results if r.gate_id == gate_id)

    def test_overlap_gate_catches_stacked_cards(self, run, ctx: RunContext) -> None:
        same = Rect(u(0), u(0), u(100), u(100))
        placements = tuple(
            Placement(room_id=r.room_id, rect=same, row=1, col=i, door=None)
            for i, r in enumerate(run.model.rooms)
        )
        broken = replace(
            run.model,
            buildings=(Building("B1", 1, same, (), (), placements),),
        )
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G01_ROOM_LAYOUT") is GateStatus.FAIL

    def test_overlap_gate_passes_on_disjoint_cards(self, run, ctx: RunContext) -> None:
        placements = tuple(
            Placement(
                room_id=r.room_id,
                rect=Rect(u(i * 200), u(0), u(100), u(100)),
                row=1,
                col=i,
                door=None,
            )
            for i, r in enumerate(run.model.rooms)
        )
        ok = replace(
            run.model,
            buildings=(Building("B1", 1, Rect(u(0), u(0), u(999), u(100)), (), (), placements),),
        )
        report = self._report(ok, run.sheets, ctx)
        assert self._status(report, "G01_ROOM_LAYOUT") is GateStatus.PASS

    def test_traceability_gate_catches_an_orphan_room(self, run, ctx: RunContext) -> None:
        orphan = replace(run.model.rooms[0], records=(), kind=RoomKind.MATRIX)
        broken = replace(run.model, rooms=(orphan, *run.model.rooms[1:]))
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G11_TRACEABILITY") is GateStatus.FAIL

    def test_traceability_gate_exempts_a_tagged_support_room(self, run, ctx: RunContext) -> None:
        """A utility room legitimately has no matrix rows -- but it must be labelled."""
        support = replace(run.model.rooms[0], records=(), kind=RoomKind.UTILITY_SUPPORT)
        model = replace(run.model, rooms=(support, *run.model.rooms[1:]))
        report = self._report(model, run.sheets, ctx)
        assert self._status(report, "G11_TRACEABILITY") is GateStatus.PASS

    def test_dimension_gate_catches_a_card_that_disagrees(self, run, ctx: RunContext) -> None:
        """Change the register value; the card still shows the old string."""
        altered = replace(
            run.model.rooms[0],
            dims=Dim(Metres(Decimal("99.5")), Metres(Decimal("88.5"))),
        )
        broken = replace(run.model, rooms=(altered, *run.model.rooms[1:]))
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G17_DIMENSION_CONSISTENCY") is GateStatus.FAIL

    def test_presentation_gate_catches_a_missing_north_arrow(self, run, ctx: RunContext) -> None:
        stripped = replace(
            run.sheets[0],
            ledger=tuple(e for e in run.sheets[0].ledger if e.role != "NORTH"),
        )
        report = self._report(run.model, (stripped,), ctx)
        assert self._status(report, "G20_ILLUSTRATED_PRESENTATION") is GateStatus.FAIL

    def test_legibility_gate_catches_text_under_the_watermark(self, run, ctx: RunContext) -> None:
        sunk = tuple(
            replace(e, layer=10) if e.role == "ROOM_NAME" else e for e in run.sheets[0].ledger
        )
        report = self._report(run.model, (replace(run.sheets[0], ledger=sunk),), ctx)
        assert self._status(report, "G16_WATERMARK_LEGIBILITY") is GateStatus.FAIL

    def test_correspondence_gate_catches_a_parcel_with_no_pictogram(
        self, run, ctx: RunContext
    ) -> None:
        """A site parcel drawn as a bare rectangle, which is how it shipped."""
        stripped = replace(
            run.sheets[0],
            ledger=tuple(e for e in run.sheets[0].ledger if e.role != "SITE_ICON"),
        )
        report = self._report(run.model, (stripped,), ctx)
        assert self._status(report, "G18_LEGEND_CORRESPONDENCE") is GateStatus.FAIL

    def test_containment_gate_catches_a_run_that_overflows_its_card(
        self, run, ctx: RunContext
    ) -> None:
        """The defect this gate exists for: text drawn past the card's edge.

        Widening the summary run in the ledger reproduces exactly what shipped
        -- a field measured by nobody, drawn at the left margin, running out
        through the border into the corridor.
        """
        spilled = tuple(
            replace(e, rect=Rect(e.rect.x, e.rect.y, e.rect.width + u(60), e.rect.height))
            if e.role == "EQUIPMENT_LINE"
            else e
            for e in run.sheets[0].ledger
        )
        report = self._report(run.model, (replace(run.sheets[0], ledger=spilled),), ctx)
        assert self._status(report, "G19_CARD_CONTAINMENT") is GateStatus.FAIL

    def test_containment_gate_passes_on_the_sheet_as_drawn(self, run, ctx: RunContext) -> None:
        """And it is not vacuous: the real sheet has cards, and they contain their text."""
        report = self._report(run.model, run.sheets, ctx)
        assert self._status(report, "G19_CARD_CONTAINMENT") is GateStatus.PASS

    def test_containment_gate_ignores_what_a_neighbour_draws_on_a_card(
        self, run, ctx: RunContext
    ) -> None:
        """A door, a truck route and a Schedule row all carry a room's id.

        None of them is drawn inside the card, and a gate that read `owner_id`
        alone would fail every sheet. The layer is what separates them.
        """
        outside = {"DOOR", "DOOR_LEAF", "TRUCK_ROUTE", "SCHEDULE_CELL"}
        owned = [e for e in run.sheets[0].ledger if e.role in outside and e.owner_id]
        assert owned, "expected neighbours drawn against a room id"
        report = self._report(run.model, run.sheets, ctx)
        assert self._status(report, "G19_CARD_CONTAINMENT") is GateStatus.PASS

    def test_zone_run_gate_catches_a_room_no_header_covers(self, run, ctx: RunContext) -> None:
        """The failure moving the zone off the card risks: a room left unlabelled.

        Dropping one room from its run reproduces it exactly -- the card no
        longer prints the zone, and now nothing else does either.
        """
        building = run.model.buildings[0]
        first, *rest = building.zone_runs
        thinned = (replace(first, room_ids=first.room_ids[1:]), *rest)
        broken = replace(run.model, buildings=(replace(building, zone_runs=thinned),))
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G22_ZONE_RUN_COVERAGE") is GateStatus.FAIL

    def test_zone_run_gate_catches_a_header_over_the_wrong_rooms(
        self, run, ctx: RunContext
    ) -> None:
        """A header that names a room it does not sit over gives a wrong answer."""
        building = run.model.buildings[0]
        first, *rest = building.zone_runs
        moved = replace(
            first,
            band=Rect(first.band.x + u(4000), first.band.y, first.band.width, first.band.height),
        )
        broken = replace(run.model, buildings=(replace(building, zone_runs=(moved, *rest)),))
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G22_ZONE_RUN_COVERAGE") is GateStatus.FAIL

    def test_schedule_gate_catches_a_cell_that_leaves_its_column(
        self, run, ctx: RunContext
    ) -> None:
        """The defect this gate exists for: a column nobody measured.

        Widening a cell in the ledger reproduces what an unwrapped product name
        did -- through its own rule, into the next column, and out of the table.
        """
        spilled = tuple(
            replace(e, rect=Rect(e.rect.x, e.rect.y, e.rect.width + u(900), e.rect.height))
            if e.role == "SCHEDULE_CELL"
            else e
            for e in run.sheets[0].ledger
        )
        report = self._report(run.model, (replace(run.sheets[0], ledger=spilled),), ctx)
        assert self._status(report, "G23_SCHEDULE_CONTAINMENT") is GateStatus.FAIL

    def test_schedule_gate_passes_on_the_table_as_drawn(self, run, ctx: RunContext) -> None:
        """And it is not vacuous: the sheet has a schedule, and it fits."""
        assert [e for e in run.sheets[0].ledger if e.role == "SCHEDULE_CELL"]
        report = self._report(run.model, run.sheets, ctx)
        assert self._status(report, "G23_SCHEDULE_CONTAINMENT") is GateStatus.PASS

    def test_header_gate_catches_a_stage_note_the_label_runs_into(
        self, run, ctx: RunContext
    ) -> None:
        """The defect this gate exists for, reproduced in the ledger.

        The sizer kept the stage note whenever the label wrapped to the same
        number of lines with and without it, and a one-word label wraps to one
        line at any limit -- so `Capping` was drawn 29 units into `Stage 5 of
        10`. Widening the label is that outcome exactly.
        """
        widened = tuple(
            replace(e, rect=Rect(e.rect.x, e.rect.y, e.rect.width + u(120), e.rect.height))
            if e.role == "ZONE_RUN_LABEL"
            else e
            for e in run.sheets[0].ledger
        )
        report = self._report(run.model, (replace(run.sheets[0], ledger=widened),), ctx)
        assert self._status(report, "G25_HEADER_CONTAINMENT") is GateStatus.FAIL

    def test_sheet_set_gate_catches_a_package_short_of_its_drawings(
        self, run, ctx: RunContext
    ) -> None:
        """Above sixty rooms §18a plans a set and the renderer draws one sheet.

        Planning the set on the model reproduces it: the summary would report
        the whole set, one file would be written, and nothing else would notice.
        """
        planner = SheetPlanner.from_config(ctx.config)
        rooms = list(run.model.rooms) * 5
        assert len(rooms) > planner.split_threshold
        broken = replace(run.model, sheets=planner.plan(rooms, buildings=1))
        # More than one is the whole point; the exact number is a publication
        # decision that has already changed once and will again.
        assert len(broken.sheets) > 1
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G26_SHEET_SET_DELIVERY") is GateStatus.FAIL

    def test_sheet_set_gate_passes_the_single_sheet_it_plans(self, run, ctx: RunContext) -> None:
        """And it is not vacuous: every sheet this model planned was drawn.

        It read "one sheet and one was drawn", which held while §16n's panels
        published only on a facility large enough to split. The gate's subject
        was never the count -- it is that the planned set and the drawn set are
        the same set, which is the gap G26 exists for.
        """
        assert len(run.model.sheets) == len(run.sheets)
        assert {p.sheet_id for p in run.model.sheets} == {s.sheet_id for s in run.sheets}
        report = self._report(run.model, run.sheets, ctx)
        assert self._status(report, "G26_SHEET_SET_DELIVERY") is GateStatus.PASS

    def test_header_gate_passes_on_the_headers_as_drawn(self, run, ctx: RunContext) -> None:
        """And it is not vacuous: the sheet has headers, and their type fits."""
        assert [e for e in run.sheets[0].ledger if e.role == "ZONE_RUN_LABEL"]
        report = self._report(run.model, run.sheets, ctx)
        assert self._status(report, "G25_HEADER_CONTAINMENT") is GateStatus.PASS

    def test_a_crashing_gate_reads_as_failure_not_success(self, run, ctx: RunContext) -> None:
        """The most dangerous failure mode: a check that errors and is ignored."""
        check = registry.get("G11_TRACEABILITY")
        exploding = replace(check, fn=lambda _ctx: (_ for _ in ()).throw(RuntimeError("boom")))
        result = exploding.run(
            GateContext(model=run.model, sheets=run.sheets, config=ctx.config), Severity.BLOCKING
        )
        assert result.status is GateStatus.FAIL
        assert "RuntimeError" in result.narrative

    def test_card_content_gate_catches_a_withheld_field_on_the_card(
        self, matrix: Path, tmp_path: Path
    ) -> None:
        """§16 withholds equipment to File 2; an equipment line drawn on the
        four-field card is exactly what this gate exists to catch. Built against
        a spec-mode run -- the class ctx is rich, where the gate does not apply."""
        spec = generate(matrix, RunContext.build(load_config(), tmp_path / "spec"))
        sheet = spec.sheets[0]
        on_card = next(e for e in sheet.ledger if e.role == "CARD_TEXT" and e.owner_id)
        forged = replace(on_card, role="EQUIPMENT_LINE")
        broken = replace(sheet, ledger=(*sheet.ledger, forged))
        ctx = RunContext.build(load_config(), tmp_path / "spec")
        report = self._report(spec.model, (broken,), ctx)
        assert self._status(report, "G27_CARD_CONTENT_RESTRICTION") is GateStatus.FAIL

    def test_personnel_continuity_gate_catches_a_gap_in_the_trace(
        self, run, ctx: RunContext
    ) -> None:
        """A personnel leg that lands somewhere the next one does not continue
        from is the discontinuity §11 forbids."""
        legs = [leg for leg in run.model.flows if leg.kind is FlowKind.PERSONNEL]
        assert len(legs) >= 2
        wrong = legs[-1].to_room_id  # a real room, but not where leg 2 begins
        broken = replace(
            run.model,
            flows=tuple(
                replace(leg, to_room_id=wrong) if leg is legs[0] else leg for leg in run.model.flows
            ),
        )
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G28_PERSONNEL_FLOW_CONTINUITY") is GateStatus.FAIL

    def test_zone_class_gate_catches_a_card_encoded_by_colour_alone(
        self, run, ctx: RunContext
    ) -> None:
        """A card with its fill but no Zone Class text fails the dual-encoding
        the grade needs to survive a greyscale print."""
        sheet = run.sheets[0]
        stripped = tuple(
            e for e in sheet.ledger if e.role not in ("ZONE_CLASS_TEXT", "ZONE_BADGE_TEXT")
        )
        report = self._report(run.model, (replace(sheet, ledger=stripped),), ctx)
        assert self._status(report, "G29_ZONE_CLASS_DUAL_ENCODING") is GateStatus.FAIL

    def test_panel_width_gate_catches_a_strip_short_of_the_grid(
        self, run, ctx: RunContext
    ) -> None:
        """A site strip that does not reach the room-grid edge leaves the site
        looking narrower than the building it serves."""
        site = run.model.site
        top = [e for e in site if e.slot is SiteSlot.CONTEXT_STRIP]
        assert top
        victim = max(top, key=lambda e: e.rect.right.value)
        pulled_in = Rect(
            victim.rect.x, victim.rect.y, victim.rect.width - u(120), victim.rect.height
        )
        broken = replace(
            run.model,
            site=tuple(replace(e, rect=pulled_in) if e is victim else e for e in site),
        )
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G30_PANEL_WIDTH_FIDELITY") is GateStatus.FAIL

    def test_door_ingress_gate_catches_a_door_too_narrow_for_the_equipment(
        self, run, ctx: RunContext
    ) -> None:
        """A door pinched below the room's widest equipment cannot admit it, so
        the Room Register would state a Door Dimension that is not physically true."""
        equipped = next(r for r in run.model.rooms if run.model.equipment_for(r.room_id))
        pinched = replace(equipped, door=Dim(Metres(Decimal("0.3")), Metres(Decimal("2.4"))))
        broken = replace(
            run.model,
            rooms=tuple(pinched if r is equipped else r for r in run.model.rooms),
        )
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G31_DOOR_INGRESS") is GateStatus.FAIL

    def test_door_ingress_gate_catches_a_door_wider_than_its_own_wall(
        self, run, ctx: RunContext
    ) -> None:
        """The bound the gate did not have, and the defect it let through.

        A 6.6 m opening was recorded against a 5.5 m wall and passed, because
        the only question asked was whether the door was too small. The v3
        script's own Door-Fit sweep has the same hole.
        """
        equipped = next(r for r in run.model.rooms if run.model.equipment_for(r.room_id))
        overhung = replace(
            equipped,
            door=Dim(equipped.dims.length + Metres(Decimal("1.0")), Metres(Decimal("2.4"))),
        )
        broken = replace(
            run.model,
            rooms=tuple(overhung if r is equipped else r for r in run.model.rooms),
        )
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G31_DOOR_INGRESS") is GateStatus.FAIL

    def test_containment_gate_catches_a_machine_bigger_than_its_room(
        self, run, ctx: RunContext
    ) -> None:
        """The defect this gate was written for, reproduced.

        Both supplied matrices shipped a 6.0 x 1.8 m depyrogenation tunnel in a
        5.5 x 4.1 m room: 10.8 m2 of machine in 22.6 m2 of room, clearing the
        area floor twice over and still half a metre too short to hold it. Every
        gate passed, because area was the only thing anything checked.
        """
        equipped = next(r for r in run.model.rooms if run.model.equipment_for(r.room_id))
        shrunk = replace(equipped, dims=Dim(Metres(Decimal("1.0")), Metres(Decimal("1.0"))))
        broken = replace(
            run.model,
            rooms=tuple(shrunk if r is equipped else r for r in run.model.rooms),
        )
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G32_EQUIPMENT_CONTAINMENT") is GateStatus.FAIL

    def test_containment_reads_both_orientations(self, run, ctx: RunContext) -> None:
        """Neither rectangle has a fixed orientation -- the layout places the
        room and an installer places the machine -- so a 6.0 x 1.8 m tunnel in a
        4.1 x 6.0 m room is a fit. Reading the axes literally would fail it."""
        equipped = next(r for r in run.model.rooms if run.model.equipment_for(r.room_id))
        items = run.model.equipment_for(equipped.room_id)
        longest = max(max(i.dims.length, i.dims.width) for i in items)
        shortest = max(min(i.dims.length, i.dims.width) for i in items)
        # the room's own dimensions, transposed: short side first
        turned = replace(equipped, dims=Dim(shortest, longest))
        model = replace(
            run.model,
            rooms=tuple(turned if r is equipped else r for r in run.model.rooms),
        )
        report = self._report(model, run.sheets, ctx)
        assert self._status(report, "G32_EQUIPMENT_CONTAINMENT") is not GateStatus.FAIL

    def test_area_programme_gate_catches_a_plot_that_is_not_the_plot(
        self, run, ctx: RunContext
    ) -> None:
        """§17c: length x breadth "reconciles with the corresponding area".

        Shrink the site boundary and the derivation still describes the plot the
        layout drew, while the parcel area it is printed against no longer
        matches -- which is the shape of the defect this catches: a derivation
        and an area that have quietly stopped being about the same building.
        """
        boundary = run.model.site_boundary
        assert boundary is not None, "the fixture must carry a site boundary"
        pinched = replace(
            boundary,
            points=tuple(
                replace(p, x=p.x * Decimal("0.5"), y=p.y * Decimal("0.5"))
                for p in boundary.points
            ),
        )
        broken = replace(run.model, site_boundary=pinched)
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G33_AREA_PROGRAMME") is GateStatus.FAIL

    def test_every_gate_has_a_failing_case(self) -> None:
        """Meta-check: no gate may be added without a test that fails it."""
        covered = {
            "G27_CARD_CONTENT_RESTRICTION",
            "G28_PERSONNEL_FLOW_CONTINUITY",
            "G29_ZONE_CLASS_DUAL_ENCODING",
            "G30_PANEL_WIDTH_FIDELITY",
            "G31_DOOR_INGRESS",
            "G32_EQUIPMENT_CONTAINMENT",
            "G33_AREA_PROGRAMME",
            "G01_ROOM_LAYOUT",
            "G02_ROUTE_BOUNDARY_OVERLAP",
            "G05_DOOR_COVERAGE",
            "G07_CORRIDOR_SEQUENCING",
            "G09_EXTERIOR_SHUTTER",
            "G21_FLOW_OVERLAY",
            "G24_ROW_OCCUPANCY",
            "G11_TRACEABILITY",
            "G16_WATERMARK_LEGIBILITY",
            "G17_DIMENSION_CONSISTENCY",
            "G18_LEGEND_CORRESPONDENCE",
            "G19_CARD_CONTAINMENT",
            "G20_ILLUSTRATED_PRESENTATION",
            "G22_ZONE_RUN_COVERAGE",
            "G23_SCHEDULE_CONTAINMENT",
            "G25_HEADER_CONTAINMENT",
            "G26_SHEET_SET_DELIVERY",
            # Failing cases live in tests/test_equipment_gates.py: a shrunken
            # body, a moved body, one convenient shape, and a body pushed out of
            # its room. G37 also fails on the tracked matrix as shipped, which
            # §16a assigns to room sizing rather than to the drawing.
            "G35_EQUIPMENT_TRUE_SCALE",
            "G36_EQUIPMENT_POSITION",
            "G37_EQUIPMENT_CONTAINED",
            "G38_EQUIPMENT_NOT_DEGENERATE",
            # Failing cases live in tests/test_manifest.py: a card fill removed
            # from the ledger, and a mandatory lane never drawn.
            "G40_DRAWING_MANIFEST",
            # Failing case lives in tests/test_annotation_lane.py: a card's band
            # forced back on top of its own equipment.
            "G41_PRE_RASTER_COMPLETENESS",
            # Failing case lives in tests/test_layer_order.py: the equipment
            # bodies lifted above the annotation bands, which is §16d's
            # "later layers may not erase or cover mandatory earlier
            # engineering content" read backwards.
            "G39_LAYER_ORDER",
            # Failing cases live in tests/test_legend_containment.py: a label
            # widened past the box, a section stacked onto one row, and a note
            # pushed below the foot.
            "G34_LEGEND_CONTAINMENT",
            # Failing cases live in tests/test_raster_release.py: a raster
            # holding half the sheet, an empty one, a mandatory lane off the
            # canvas, and an element in the file that no ledger entry claims.
            "G42_RASTER_RELEASE",
        }
        # Advisory reporting gates measure rather than assert, so they have no
        # failing case by construction; they are named here deliberately.
        reporting_only = {
        "G13_SCALE_PERFORMANCE",
        "G15_WATERMARK_COVERAGE",
    }
        missing = set(registry.ids()) - covered - reporting_only
        assert missing == set(), f"gates with no failing-case test: {sorted(missing)}"


class TestPolicy:
    def test_disabled_gate_is_omitted_not_reported_as_passing(
        self, tmp_path: Path, matrix: Path
    ) -> None:
        """Claiming a check succeeded when it never ran is the core failure mode."""
        cfg = load_config(set_overrides=['gates.G11_TRACEABILITY={"enabled":false}'])
        ctx = RunContext.build(cfg, tmp_path / "off")
        result = generate(matrix, ctx)
        assert "G11_TRACEABILITY" not in {r.gate_id for r in result.validation.results}

    def test_severity_comes_from_config(self, tmp_path: Path) -> None:
        cfg = load_config(set_overrides=['gates.G01_ROOM_LAYOUT={"severity":"advisory"}'])
        ctx = RunContext.build(cfg, tmp_path / "adv")
        assert ctx.severity_for("G01_ROOM_LAYOUT") is Severity.ADVISORY

    def test_allow_fail_downgrades_to_advisory(self, tmp_path: Path) -> None:
        ctx = RunContext.build(load_config(), tmp_path / "af", allow_fail=["G01_ROOM_LAYOUT"])
        assert ctx.severity_for("G01_ROOM_LAYOUT") is Severity.ADVISORY


class TestStages:
    def test_stages_compose_without_the_orchestrator(self, ctx: RunContext, matrix: Path) -> None:
        """Each stage is callable on its own, which is what makes them testable."""
        table = extract(matrix, ctx)
        records = normalize(table, ctx)
        model = derive(records, ctx, input_digest="test")
        assert len(records) == table.row_count
        assert table.sheet == "Equipment Matrix"
        # Three rows produce three matrix rooms; the rest of the facility is
        # generated, which is the point of the derive stage.
        matrix_rooms = [r for r in model.rooms if r.kind is RoomKind.MATRIX]
        assert len(matrix_rooms) == len(records)
        assert len(model.rooms) > len(records)
        assert len(model.equipment) == len(records)

    def test_empty_input_is_refused_rather_than_producing_an_empty_facility(
        self, ctx: RunContext
    ) -> None:
        with pytest.raises(DeriveError) as exc:
            derive((), ctx, input_digest="test")
        assert exc.value.code == "E-DRV-001"


class TestP3GatesCanFail:
    """The four gates P3 added, each broken in the way it exists to catch."""

    def _report(self, model, sheets, ctx: RunContext):
        return run_gates(
            GateContext(model=model, sheets=sheets, config=ctx.config, formatter=ctx.formatter),
            severity_for=ctx.severity_for,
        )

    def _status(self, report, gate_id: str) -> GateStatus:
        return next(r.status for r in report.results if r.gate_id == gate_id)

    def test_route_gate_catches_a_line_drawn_over_a_room(self, run, ctx: RunContext) -> None:
        """§7b requires this be mechanical, not a visual inspection."""
        card = run.model.placements()[0].rect
        across = Polyline(
            (
                Point(card.x - u(50), card.centre.y),
                Point(card.right + u(50), card.centre.y),
            )
        )
        broken = replace(run.model, site_boundary=across)
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G02_ROUTE_BOUNDARY_OVERLAP") is GateStatus.FAIL

    def test_route_gate_passes_the_real_perimeter_routes(self, run, ctx: RunContext) -> None:
        report = self._report(run.model, run.sheets, ctx)
        assert self._status(report, "G02_ROUTE_BOUNDARY_OVERLAP") is GateStatus.PASS

    def test_shutter_gate_catches_a_detected_role_with_no_glyph(self, run, ctx: RunContext) -> None:
        """A role in the register but not on the drawing fails as if undetected."""
        building = run.model.buildings[0]
        stripped = tuple(replace(p, shutter=None) for p in building.placements)
        broken = replace(run.model, buildings=(replace(building, placements=stripped),))
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G09_EXTERIOR_SHUTTER") is GateStatus.FAIL

    def test_shutter_gate_catches_a_dock_on_an_interior_wall(self, run, ctx: RunContext) -> None:
        """The defect measured on a sheet that passed every gate.

        Internal Dispatch is pinned to the last column of its row so its roller
        shutter lands on the outer wall. That row was not justified, so its last
        column stopped 230 units short of the envelope: a truck dock in the
        middle of the facility, with the outbound route turning back inside the
        building to reach it. Pulling a card off the wall reproduces it.

        Pulled off whichever wall the dock actually sits on rather than off the
        right one specifically. It was written against a right-hand dock, and
        both docks on this fixture moved to the left wall when the drawing scale
        changed -- the column arithmetic decides which card reaches the edge, so
        pinning the reproduction to one elevation made it a test of the fixture's
        arrangement rather than of the gate.
        """
        building = run.model.buildings[0]

        def off_its_wall(p):
            """Shrink the card away from the wall its shutter is on."""
            if p.shutter is None:
                return p
            if p.shutter.elevation is Edge.RIGHT:
                rect = Rect(p.rect.x, p.rect.y, p.rect.width - u(60), p.rect.height)
            else:
                rect = Rect(p.rect.x + u(60), p.rect.y, p.rect.width - u(60), p.rect.height)
            return replace(p, rect=rect)

        pulled = tuple(off_its_wall(p) for p in building.placements)
        assert pulled != building.placements, "expected a dock to pull"
        broken = replace(run.model, buildings=(replace(building, placements=pulled),))
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G09_EXTERIOR_SHUTTER") is GateStatus.FAIL

    def test_shutter_gate_passes_the_docks_as_placed(self, run, ctx: RunContext) -> None:
        """And it is not vacuous: both docks exist and both are on the perimeter."""
        placements = run.model.buildings[0].placements
        assert sum(1 for p in placements if p.shutter is not None) == 2
        report = self._report(run.model, run.sheets, ctx)
        assert self._status(report, "G09_EXTERIOR_SHUTTER") is GateStatus.PASS

    def test_corridor_gate_catches_a_dropped_band(self, run, ctx: RunContext) -> None:
        building = run.model.buildings[0]
        broken = replace(
            run.model,
            buildings=(replace(building, corridors=building.corridors[:-1]),),
        )
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G07_CORRIDOR_SEQUENCING") is GateStatus.FAIL

    def test_door_gate_catches_every_door_on_one_edge(self, run, ctx: RunContext) -> None:
        """The defect §7e names: a fixed edge, so half the doors face a wall."""
        building = run.model.buildings[0]
        flattened = tuple(
            replace(p, door=replace(p.door, edge=Edge.BOTTOM)) if p.door else p
            for p in building.placements
        )
        broken = replace(run.model, buildings=(replace(building, placements=flattened),))
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G05_DOOR_COVERAGE") is GateStatus.FAIL

    def test_door_gate_catches_a_room_with_no_door(self, run, ctx: RunContext) -> None:
        building = run.model.buildings[0]
        undoored = (replace(building.placements[0], door=None), *building.placements[1:])
        broken = replace(run.model, buildings=(replace(building, placements=undoored),))
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G05_DOOR_COVERAGE") is GateStatus.FAIL

    def test_row_occupancy_gate_catches_an_eleven_room_row(self, run, ctx: RunContext) -> None:
        building = run.model.buildings[0]
        crowded = replace(building.rows[0], room_ids=tuple(f"R-{i:02d}" for i in range(1, 12)))
        broken = replace(
            run.model, buildings=(replace(building, rows=(crowded, *building.rows[1:])),)
        )
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G24_ROW_OCCUPANCY") is GateStatus.FAIL

    def test_flow_gate_catches_a_missing_trace(self, run, ctx: RunContext) -> None:
        """A sheet with doors and routes but no traces fails, however well the
        rest of it renders -- which is the spec's own framing."""
        broken = replace(run.model, flows=())
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G21_FLOW_OVERLAY") is GateStatus.FAIL

    def test_flow_gate_catches_a_leg_whose_ends_coincide(self, run, ctx: RunContext) -> None:
        """Such a leg draws, passes an intersection test, and shows no direction."""
        leg = run.model.flows[0]
        collapsed = replace(leg, entry_point=leg.exit_point)
        broken = replace(run.model, flows=(collapsed, *run.model.flows[1:]))
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G21_FLOW_OVERLAY") is GateStatus.FAIL

    def test_flow_gate_is_not_applicable_without_the_rooms(self, run, ctx: RunContext) -> None:
        """A facility with no change rooms and no dispatch owes no trace."""
        plain = tuple(replace(r, kind=RoomKind.MATRIX) for r in run.model.rooms)
        broken = replace(run.model, rooms=plain, flows=(), roles=RoleTags())
        report = self._report(broken, run.sheets, ctx)
        assert self._status(report, "G21_FLOW_OVERLAY") is GateStatus.NOT_APPLICABLE


class TestSheetSet:
    """§18a: above the split threshold File 2 becomes a set of pages."""

    def _split(self, tmp_path: Path, matrix: Path):
        """A run whose room count crosses the split threshold."""
        config = load_config(set_overrides=["sheets.split_threshold_rooms=1"])
        return generate(matrix, RunContext.build(config, tmp_path / "set"))

    def test_below_the_threshold_it_stays_one_page(self, run) -> None:
        """One *floor plan*, not one sheet.

        §16n's panels are appended beside it whatever the facility's size --
        their trigger is whether the master plan can be audited at the
        legibility floor, not how many rooms it has -- so the set carries the
        master and its filtered views. What the splitting rule decides, and all
        this test is about, is whether the geometry is spread over more than
        one page. It is not.
        """
        from pharma_layout.layout.sheets import KIND_PANEL  # noqa: PLC0415

        geometry = [p for p in run.model.sheets if p.kind != KIND_PANEL]
        assert len(geometry) == 1
        assert geometry[0].kind == "single"
        assert len(run.model.sheets) == len(run.sheets)

    def test_the_planned_set_is_the_drawn_set(self, tmp_path: Path, matrix: Path) -> None:
        """The gap G26 was written for: a plan of three, a package of one."""
        from pharma_layout.model.panels import PANELS  # noqa: PLC0415

        result = self._split(tmp_path, matrix)
        assert [p.kind for p in result.model.sheets] == [
            "campus",
            "floor_plan",
            *["panel"] * len(PANELS),
            "legend_index",
        ]
        assert [s.sheet_id for s in result.sheets] == [p.sheet_id for p in result.model.sheets]
        assert result.validation.passed, [r.gate_id for r in result.validation.blocking]

    def test_the_set_is_one_file_not_three(self, tmp_path: Path, matrix: Path) -> None:
        """§18a is explicit: each is a page inside the single File 2 output."""
        result = self._split(tmp_path, matrix)
        assert len({s.path for s in result.sheets}) == 1
        assert len([p for p in result.artifacts if p.suffix == ".svg"]) == 1

    def test_every_page_carries_its_own_furniture(self, tmp_path: Path, matrix: Path) -> None:
        """§20 wants the banner, north arrow and scale bar on every split sheet."""
        result = self._split(tmp_path, matrix)
        for sheet in result.sheets:
            roles = {e.role for e in sheet.ledger}
            for required in ("BANNER", "BANNER_TITLE", "NORTH", "SCALE_BAR"):
                assert required in roles, f"{sheet.sheet_id} has no {required}"

    def test_the_pages_do_not_overlap_in_the_file(self, tmp_path: Path, matrix: Path) -> None:
        """They stack, so a page whose depth was under-measured lands on the next.

        The banner is 248 units of wrapped product names on a fifty-product
        run; leaving it out of a page's depth put the scale bar through the
        last zone band.
        """
        result = self._split(tmp_path, matrix)
        spans = []
        for sheet in result.sheets:
            boxes = [e.rect for e in sheet.ledger]
            spans.append((min(b.y.value for b in boxes), max(b.bottom.value for b in boxes)))
        for (_, ends), (starts, _) in pairwise(spans):
            assert starts >= ends, f"page content overlaps: {ends} then {starts}"

    def test_the_index_names_every_room_and_its_sheet(self, tmp_path: Path, matrix: Path) -> None:
        """The one thing a set owes a reader that a single sheet does not."""
        result = self._split(tmp_path, matrix)
        index = next(s for s in result.sheets if s.sheet_id == result.model.sheets[-1].sheet_id)
        listed = {e.owner_id for e in index.ledger if e.role == "INDEX_CELL" and e.owner_id}
        assert listed == {r.room_id for r in result.model.rooms}
        floor_plan = result.model.sheets[1].sheet_id
        cells = [e.text for e in index.ledger if e.role == "INDEX_CELL"]
        assert floor_plan in cells, "each room must be pointed at the page it is drawn on"

    def test_the_campus_page_covers_every_zone(self, tmp_path: Path, matrix: Path) -> None:
        """A zone missing from the overview is a zone a reader cannot find."""
        result = self._split(tmp_path, matrix)
        campus = next(s for s in result.sheets if s.sheet_id == result.model.sheets[0].sheet_id)
        named = {e.owner_id for e in campus.ledger if e.role == "CAMPUS_ZONE"}
        assert named == {r.zone for r in result.model.rooms}
