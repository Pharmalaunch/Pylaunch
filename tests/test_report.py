"""File 1 -- the Room Register workbook, and the deterministic writer beneath it.

Two things are being proved here. The first is that the workbook says what the
model says: the columns are the pack's, the values are the card's, and no room
is dropped or reordered. The second is that it says it the same way every time --
an .xlsx is a ZIP of XML with a timestamp in every member, and File 1 has to be
byte-identical across runs the way the drawing already is, or the determinism
contract holds for three artifacts out of four.
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from pathlib import Path

import pytest
from docx import Document
from openpyxl import load_workbook

from pharma_layout.config.loader import load_config
from pharma_layout.errors import ReportError
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.enums import FlowKind, SiteSlot
from pharma_layout.model.sortkeys import EQUIPMENT_ORDER, room_id_sort_value
from pharma_layout.model.units import Scale
from pharma_layout.pipeline import RunContext, RunResult, generate
from pharma_layout.render.raster import rasterise
from pharma_layout.report.file1 import build_file1
from pharma_layout.report.file2 import build_file2
from pharma_layout.report.file3 import _material_only, _personnel_only, write_file3
from pharma_layout.report.xlsx import Sheet, serialize_workbook, workbook_of
from tests.helpers import assert_images_fit, made

_EPOCH_ZIP = (1980, 1, 1, 0, 0, 0)


@pytest.fixture
def config():
    return load_config()


@pytest.fixture
def formatter(config) -> DimFormatter:
    return DimFormatter.from_config(config)


@pytest.fixture
def scale(config) -> Scale:
    return Scale(config.decimal("layout.units_per_metre"))


def _docx_svgs(data: bytes) -> dict[str, str]:
    """Every embedded SVG in a .docx, by media part name."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n).decode("utf-8") for n in z.namelist() if n.endswith(".svg")}


def _docx_document(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read("word/document.xml").decode("utf-8")


@pytest.fixture
def run(config, matrix: Path, tmp_path: Path) -> RunResult:
    return generate(matrix, RunContext.build(config, tmp_path / "out"))


def _sheets(data: bytes) -> dict[str, list[tuple[object, ...]]]:
    wb = load_workbook(io.BytesIO(data))
    return {name: list(wb[name].iter_rows(values_only=True)) for name in wb.sheetnames}


# --------------------------------------------------------------- the writer


class TestDeterministicWorkbook:
    def _book(self) -> bytes:
        return serialize_workbook(
            workbook_of(
                (
                    Sheet("One", ("A", "B"), (("x", 1), ("y", 2))),
                    Sheet("Two", ("C",), (("z",),)),
                )
            )
        )

    def test_the_same_workbook_serialises_to_identical_bytes(self) -> None:
        assert self._book() == self._book()

    def test_no_wall_clock_reaches_the_archive(self) -> None:
        """Every member timestamp is the fixed epoch, not a build time."""
        with zipfile.ZipFile(io.BytesIO(self._book())) as z:
            stamps = {info.date_time for info in z.infolist()}
        assert stamps == {_EPOCH_ZIP}

    def test_the_core_properties_carry_no_build_time(self) -> None:
        """openpyxl overwrites `modified` with utcnow(); it must be pinned back."""
        with zipfile.ZipFile(io.BytesIO(self._book())) as z:
            core = z.read("docProps/core.xml").decode("utf-8")
        assert "1980-01-01T00:00:00Z" in core
        assert "2026" not in core and "2025" not in core

    def test_integers_stay_numeric_and_blanks_are_empty(self) -> None:
        sheets = _sheets(self._book())
        assert sheets["One"][1] == ("x", 1)  # the 1 is a number, not "1"

    def test_a_workbook_needs_at_least_one_sheet(self) -> None:
        with pytest.raises(ReportError) as exc:
            workbook_of(())
        assert exc.value.code == "E-RPT-001"

    @pytest.mark.parametrize("title", ["", "a" * 32, "bad/name", "colon:here"])
    def test_an_illegal_sheet_title_is_refused(self, title: str) -> None:
        with pytest.raises(ReportError) as exc:
            workbook_of((Sheet(title, ("A",), ()),))
        assert exc.value.code == "E-RPT-002"


# ------------------------------------------------------------- Room Register


class TestRoomRegister:
    def test_the_register_carries_the_layout_reconstruction_fields(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        """Row Number and Corridor Number are §15's own last two columns and
        were missing outright. With Fill Direction, Door Edge, Role Tag and
        Exterior Shutter Side they are the set a later module needs to rebuild
        the geometry from this workbook alone, without the Equipment Matrix.

        Every one is checked against the *placed* layout, not recomputed: the
        register has to state where the drawing actually put the room.
        """
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        rows = sheets["Room Register"]
        col = {name: i for i, name in enumerate(rows[0])}
        for name in ("Row Number", "Corridor Number", "Fill Direction", "Door Edge",
                     "Role Tag", "Exterior Shutter Side"):
            assert name in col, name
        by_id = {row[col["Room_ID"]]: row for row in rows[1:]}

        seen_shutter = seen_role = False
        for building in run.model.buildings:
            at = {p.room_id: p for p in building.placements}
            for planned in building.rows:
                for room_id in planned.room_ids:
                    row, placement = by_id[room_id], at[room_id]
                    assert row[col["Row Number"]] == str(planned.number)
                    assert row[col["Corridor Number"]] == str(planned.corridor)
                    assert row[col["Door Edge"]] == placement.door.edge.value.title()
                    if placement.shutter is not None:
                        seen_shutter = True
                        assert (row[col["Exterior Shutter Side"]]
                                == placement.shutter.elevation.value.title())
                    else:
                        # An empty string is written as an empty cell and reads
                        # back as None; either way the register says nothing,
                        # which is the point -- no shutter, no side.
                        assert not row[col["Exterior Shutter Side"]]
                    if row[col["Role Tag"]]:
                        seen_role = True
        assert seen_shutter and seen_role, "the fixture must exercise both"

    def test_fill_direction_is_measured_from_the_placement(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        """Read off the drawing, not inferred from the row number's parity.

        Parity is only the serpentine setting's behaviour, and a register
        reporting a direction the placement did not take would be worse than one
        omitting it. Both directions must appear, or the assertion is vacuous.
        """
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        rows = sheets["Room Register"]
        col = {name: i for i, name in enumerate(rows[0])}
        by_id = {row[col["Room_ID"]]: row for row in rows[1:]}
        directions = set()
        for building in run.model.buildings:
            at = {p.room_id: p for p in building.placements}
            for planned in building.rows:
                placed = [at[r] for r in planned.room_ids if r in at]
                want = "L->R" if placed[-1].rect.x.value >= placed[0].rect.x.value else "R->L"
                directions.add(want)
                for room_id in planned.room_ids:
                    assert by_id[room_id][col["Fill Direction"]] == want
        assert directions == {"L->R", "R->L"}, directions

    def test_the_workbook_carries_every_supporting_register(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        assert list(sheets) == [
            "Room Register",
            "Corridor Details",
            "Exterior Access",
            "Assumptions & Open Items",
            "Traceability",
        ]

    def test_the_header_is_the_configured_column_set(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        wanted = tuple(str(c) for c in config.seq("registers.room.columns"))
        assert sheets["Room Register"][0] == wanted

    def test_there_is_one_row_per_room_in_room_id_order(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        body = sheets["Room Register"][1:]
        assert len(body) == len(run.model.rooms)
        ids = [row[0] for row in body]
        assert ids == sorted(ids, key=room_id_sort_value)
        assert set(ids) == {room.room_id for room in run.model.rooms}

    def test_every_dimension_is_the_formatter_the_drawing_uses(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        """The one-source guarantee: the register cell is the card's own string."""
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        columns = list(sheets["Room Register"][0])
        dim_col = columns.index("Dimensions (m)")
        by_id = {row[0]: row for row in sheets["Room Register"][1:]}
        for room in run.model.rooms:
            assert by_id[room.room_id][dim_col] == formatter.render(room.dims)

    def test_every_room_carries_its_door_dimension(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        """The Door Dimension column is the sizer's value, rendered by the same
        formatter as every other dimension, so it reads and compares the same."""
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        columns = list(sheets["Room Register"][0])
        door_col = columns.index("Room Door Dimension (m)")
        by_id = {row[0]: row for row in sheets["Room Register"][1:]}
        for room in run.model.rooms:
            assert room.door is not None, f"{room.room_id} has no door dimension"
            assert by_id[room.room_id][door_col] == formatter.render(room.door)

    def test_a_generated_room_has_no_source_record_id(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        """A change or support room links to no matrix row, so the cell is blank."""
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        columns = list(sheets["Room Register"][0])
        sid_col = columns.index("Source_Record_ID(s)")
        by_id = {row[0]: row for row in sheets["Room Register"][1:]}
        generated = [r for r in run.model.rooms if not r.records]
        assert generated, "the calibration fixture always generates change rooms"
        for room in generated:
            assert not by_id[room.room_id][sid_col]

    def test_the_shared_column_reads_yes_only_for_shared_rooms(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        columns = list(sheets["Room Register"][0])
        col = columns.index("Shared (2+ drugs)")
        by_id = {row[0]: row for row in sheets["Room Register"][1:]}
        for room in run.model.rooms:
            expected = "Yes" if (room.sharing and room.sharing.shared) else "No"
            assert by_id[room.room_id][col] == expected

    def test_an_unknown_sort_is_refused(
        self, run: RunResult, formatter: DimFormatter
    ) -> None:
        """The model does not depend on the sort, so a good run supplies it and
        a pack naming an ordering that does not exist is refused at write time."""
        bad = load_config(set_overrides=["registers.room.sort=by_vibes"])
        with pytest.raises(ReportError) as exc:
            build_file1(run.model, bad, formatter)
        assert exc.value.code == "E-RPT-004"


# ------------------------------------------------------- Assumptions appendix


class TestAssumptionsAppendix:
    def test_it_lists_every_assumption_then_every_open_item(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        body = sheets["Assumptions & Open Items"][1:]
        assert len(body) == len(run.model.assumptions) + len(run.model.open_items)
        kinds = [row[0] for row in body]
        assert kinds == ["Assumption"] * len(run.model.assumptions) + ["Open item"] * len(
            run.model.open_items
        )

    def test_each_note_text_is_carried_verbatim(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        items = {row[3] for row in sheets["Assumptions & Open Items"][1:]}
        for note in (*run.model.assumptions, *run.model.open_items):
            assert note.text in items


# ------------------------------------------------------ supporting registers


class TestTraceability:
    def test_one_row_per_room_with_its_records_and_products(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        body = sheets["Traceability"][1:]
        assert len(body) == len(run.model.rooms)
        by_id = {row[0]: row for row in body}
        cols = list(sheets["Traceability"][0])
        sid_col, prod_col = cols.index("Source_Record_ID(s)"), cols.index("Originating product(s)")
        for room in run.model.rooms:
            sids = ", ".join(sorted(rec.sid for rec in room.records))
            assert (by_id[room.room_id][sid_col] or "") == sids
            assert (by_id[room.room_id][prod_col] or "") == ", ".join(room.drugs)

    def test_a_generated_room_traces_to_nothing(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        by_id = {row[0]: row for row in sheets["Traceability"][1:]}
        generated = [r for r in run.model.rooms if not r.records]
        assert generated
        for room in generated:
            assert not by_id[room.room_id][2]  # Source_Record_ID(s) blank


class TestExteriorAccess:
    def test_a_row_per_shutter_with_role_elevation_and_purpose(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        shutters = [
            p.shutter for b in run.model.buildings for p in b.placements if p.shutter is not None
        ]
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        body = sheets["Exterior Access"][1:]
        assert len(body) == len(shutters)
        by_room = {row[0]: row for row in body}
        for shutter in shutters:
            row = by_room[shutter.room_id]
            assert row[3] == shutter.elevation.value.title()
            assert row[4] == shutter.purpose
            assert row[2] in {"Material Reception", "Internal Dispatch"}

    def test_the_reception_and_dispatch_roles_are_labelled(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        by_room = {row[0]: row for row in sheets["Exterior Access"][1:]}
        if run.model.roles.material_reception:
            assert by_room[run.model.roles.material_reception][2] == "Material Reception"
        if run.model.roles.internal_dispatch:
            assert by_room[run.model.roles.internal_dispatch][2] == "Internal Dispatch"


class TestCorridorDetails:
    def test_the_row_count_is_top_plus_corridors_plus_bottom(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        """The §20 consistency rule: rows == top-row + K + bottom-row."""
        top = sum(1 for e in run.model.site if e.slot is SiteSlot.CONTEXT_STRIP)
        bottom = sum(1 for e in run.model.site if e.slot is SiteSlot.UTILITY_ROW)
        corridors = len(run.model.buildings[0].corridors)
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        assert len(sheets["Corridor Details"][1:]) == top + corridors + bottom

    def test_the_sections_are_composed_in_position_order(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        positions = [str(row[0]) for row in sheets["Corridor Details"][1:]]
        tops = [p for p in positions if p.startswith("Top row")]
        corrs = [p for p in positions if p.startswith("Corridor")]
        bots = [p for p in positions if p.startswith("Bottom row")]
        assert positions == tops + corrs + bots  # sections in order, none interleaved

    def test_a_mixed_flow_corridor_has_a_blank_box_name(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        """The default role model is mixed, so every corridor's Box Name is blank."""
        mixed = config.text("corridors.name_template_mixed")
        assert all(c.role == mixed for c in run.model.buildings[0].corridors)
        sheets = _sheets(serialize_workbook(build_file1(run.model, config, formatter)))
        corridor_rows = [r for r in sheets["Corridor Details"][1:] if str(r[0]).startswith("Corri")]
        assert corridor_rows
        assert all(not row[1] for row in corridor_rows)


# ------------------------------------------------------ File 3 schematics


def _emit_file3(model, config, formatter: DimFormatter, scale: Scale, out: Path) -> bytes:
    out.mkdir(parents=True, exist_ok=True)
    return write_file3(model, config, formatter, scale, out).read_bytes()


class TestSchematicDiagrams:
    def test_it_embeds_two_diagrams_each_as_a_vector_svg(
        self, run: RunResult, config, formatter: DimFormatter, scale: Scale, tmp_path: Path
    ) -> None:
        data = _emit_file3(run.model, config, formatter, scale, tmp_path / "d")
        svgs = _docx_svgs(data)
        assert len(svgs) == 2, sorted(svgs)
        # both diagrams point at their SVG through the svgBlip extension
        assert _docx_document(data).count("svgBlip") == 2

    def test_the_raster_beside_each_vector_is_the_drawing_itself(
        self, run: RunResult, config, formatter: DimFormatter, scale: Scale, tmp_path: Path
    ) -> None:
        """Word 2016 reads the SVG; Google Docs, Pages and Preview read only the
        raster, so a placeholder there is a blank page for those readers. The
        bytes must be the rasterised vector, not a second drawing that could
        drift from it."""
        data = _emit_file3(run.model, config, formatter, scale, tmp_path / "d")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            pngs = sorted(n for n in archive.namelist() if n.endswith(".png"))
            svgs = sorted(n for n in archive.namelist() if n.endswith(".svg"))
            assert len(pngs) == len(svgs) == 2, archive.namelist()
            for png, svg in zip(pngs, svgs, strict=True):
                assert archive.read(png) == rasterise(archive.read(svg))

    def test_every_diagram_fits_the_page_it_is_placed_on(
        self, run: RunResult, config, formatter: DimFormatter, scale: Scale, tmp_path: Path
    ) -> None:
        """An image sized against a page the file did not set runs off the sheet
        and spills onto the next one."""
        path = write_file3(run.model, config, formatter, scale, made(tmp_path / "p"))
        assert_images_fit(Document(str(path)))

    def test_the_two_pages_are_separated_by_a_page_break(
        self, run: RunResult, config, formatter: DimFormatter, scale: Scale, tmp_path: Path
    ) -> None:
        data = _emit_file3(run.model, config, formatter, scale, tmp_path / "d")
        assert 'w:type="page"' in _docx_document(data)

    def test_the_material_diagram_carries_the_routes_and_the_personnel_one_does_not(
        self, run: RunResult, config, formatter: DimFormatter, scale: Scale, tmp_path: Path
    ) -> None:
        """The whole point of two pages: one movement each, uncrossed."""
        route = config.text("palette.route")
        material = config.text("palette.material_flow")
        personnel = config.text("palette.personnel_flow")
        data = _emit_file3(run.model, config, formatter, scale, tmp_path / "d")
        svgs = list(_docx_svgs(data).values())
        d_material = max(svgs, key=lambda s: s.count(material))
        d_personnel = max(svgs, key=lambda s: s.count(personnel))
        assert d_material is not d_personnel
        # the material page draws truck routes; the personnel page draws none
        assert d_material.count(route) > d_personnel.count(route)
        # each page is dominated by its own flow colour
        assert d_material.count(material) > d_material.count(personnel)
        assert d_personnel.count(personnel) > d_personnel.count(material)

    def test_each_diagram_names_its_flow_in_the_banner(
        self, run: RunResult, config, formatter: DimFormatter, scale: Scale, tmp_path: Path
    ) -> None:
        data = _emit_file3(run.model, config, formatter, scale, tmp_path / "d")
        svgs = "".join(_docx_svgs(data).values())
        assert "MATERIAL &amp; TRUCK FLOW" in svgs
        assert "PERSONNEL FLOW" in svgs
        # the File 2 caption must not leak onto a File 3 page
        assert "FILE 2 OF 2" not in svgs

    def test_two_runs_write_the_same_docx(
        self, run: RunResult, config, formatter: DimFormatter, scale: Scale, tmp_path: Path
    ) -> None:
        a = _emit_file3(run.model, config, formatter, scale, tmp_path / "a")
        b = _emit_file3(run.model, config, formatter, scale, tmp_path / "b")
        assert hashlib.sha256(a).hexdigest() == hashlib.sha256(b).hexdigest()

    def test_the_normalize_flag_governs_whether_the_archive_is_pinned(
        self, run: RunResult, formatter: DimFormatter, scale: Scale, tmp_path: Path
    ) -> None:
        """With normalisation off the archive carries a build time; on, it does not."""
        off = load_config(set_overrides=["output.docx_normalize_zip_timestamps=false"])
        raw = _emit_file3(run.model, off, formatter, scale, tmp_path / "off")
        stamps = {i.date_time for i in zipfile.ZipFile(io.BytesIO(raw)).infolist()}
        assert stamps != {(1980, 1, 1, 0, 0, 0)}  # a real time reached the archive
        on = load_config()
        pinned = _emit_file3(run.model, on, formatter, scale, tmp_path / "on")
        stamps = {i.date_time for i in zipfile.ZipFile(io.BytesIO(pinned)).infolist()}
        assert stamps == {(1980, 1, 1, 0, 0, 0)}


class TestFlowFiltering:
    def test_the_material_model_drops_the_personnel_legs(self, run: RunResult) -> None:
        material = _material_only(run.model)
        assert all(leg.kind is FlowKind.MATERIAL for leg in material.flows)
        assert material.routes == run.model.routes  # truck routes kept

    def test_the_personnel_model_drops_the_routes(self, run: RunResult) -> None:
        personnel = _personnel_only(run.model)
        assert all(leg.kind is FlowKind.PERSONNEL for leg in personnel.flows)
        assert personnel.routes == ()


# --------------------------------------------------------- pipeline wiring


def _named(run: RunResult, stem: str) -> Path:
    return next(p for p in run.artifacts if p.name.startswith(stem) and p.suffix == ".xlsx")


def _artifact(run: RunResult, stem: str, suffix: str) -> Path:
    return next(p for p in run.artifacts if p.name.startswith(stem) and p.suffix == suffix)


def _svg_texts(svg: str) -> set[str]:
    """Every contiguous ``<text>`` string in an SVG, entity-decoded.

    The drawing writes each card field -- id, name, dimension, zone class -- as
    its own ``<text>`` element, so a room's id and its dimension each land whole
    rather than split across positioned glyphs. That is what lets a cross-file
    test match the register cell against the drawing byte for byte.
    """
    return {t.replace("&amp;", "&") for t in re.findall(r"<text[^>]*>([^<]*)</text>", svg)}


class TestRegistersAreEmitted:
    def test_generate_writes_both_register_workbooks(self, run: RunResult) -> None:
        xlsx = sorted(p.name for p in run.artifacts if p.suffix == ".xlsx")
        assert len(xlsx) == 2, run.artifacts
        assert _named(run, "ROOM_REGISTER").is_file()
        assert _named(run, "EQUIPMENT_REGISTER").is_file()

    def test_the_room_register_opens_and_carries_the_rooms(self, run: RunResult) -> None:
        wb = load_workbook(_named(run, "ROOM_REGISTER"))
        assert wb["Room Register"].max_row - 1 == len(run.model.rooms)

    def test_the_equipment_register_opens_and_carries_the_items(self, run: RunResult) -> None:
        wb = load_workbook(_named(run, "EQUIPMENT_REGISTER"))
        assert wb["Equipment Register"].max_row - 1 == len(run.model.equipment)

    def test_both_registers_are_byte_stable_across_runs(
        self, config, matrix: Path, tmp_path: Path
    ) -> None:
        def digests(where: str) -> dict[str, str]:
            result = generate(matrix, RunContext.build(config, tmp_path / where))
            return {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in result.artifacts
                if p.suffix == ".xlsx"
            }

        assert digests("a") == digests("b")

    def test_generate_writes_both_word_documents(self, run: RunResult) -> None:
        """Two now: the schematic diagrams, and the area programme beside them."""
        docx = sorted(p.name for p in run.artifacts if p.suffix == ".docx")
        assert len(docx) == 2, run.artifacts
        assert docx[0].startswith("AREA_PROGRAMME")
        assert docx[1].startswith("SCHEMATIC_DIAGRAMS")
        assert all(p.is_file() for p in run.artifacts if p.suffix == ".docx")

    def test_every_writer_target_is_no_longer_disclosed_as_undelivered(
        self, run: RunResult
    ) -> None:
        """The undelivered note named each of these until its writer landed."""
        undelivered = [n for n in run.model.open_items if "output.emit" in n.text]
        assert undelivered, "the trace-export note should still fire for geometry/decisions/ingest"
        for note in undelivered:
            asked_but_absent = note.text.split("produces")[0]
            for target in ("file1", "equipment", "file3"):
                assert target not in asked_but_absent


# ----------------------------------------------------- Equipment Register


class TestEquipmentRegister:
    def test_the_header_is_the_spec_columns_plus_watermark(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file2(run.model, config, formatter)))
        header = list(sheets["Equipment Register"][0])
        assert header[:-1] == [str(c) for c in config.seq("registers.equipment.columns")]
        assert header[-1] == "Watermark"

    def test_there_is_one_row_per_item_in_room_then_sid_order(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file2(run.model, config, formatter)))
        body = sheets["Equipment Register"][1:]
        assert len(body) == len(run.model.equipment)
        want = [(e.room_id, e.sid) for e in sorted(run.model.equipment, key=EQUIPMENT_ORDER)]
        got = [(row[0], row[1]) for row in body]
        assert got == want

    def test_the_name_and_the_model_are_two_columns(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        """§14 lists both, and they were one.

        The single column was filled from `display_equipment` -- the *card's*
        reading, which joins them because a detail block has one line to spend.
        In a register that produced one 150-character cell holding both and no
        Equipment Model Name column at all. Split here; joined still on the
        card, and the two together must reproduce exactly what the card shows,
        so the split loses nothing.
        """
        sheets = _sheets(serialize_workbook(build_file2(run.model, config, formatter)))
        columns = list(sheets["Equipment Register"][0])
        name_col, model_col = columns.index("Equipment"), columns.index("Equipment Model Name")
        display = {r.sid: r.display_equipment for r in run.model.records}
        by_sid = {row[1]: row for row in sheets["Equipment Register"][1:]}
        seen_a_model = False
        for item in run.model.equipment:
            row = by_sid[item.sid]
            assert row[name_col] == item.name
            # Carried through unchanged, blank where the input row leaves it
            # blank, "never defaulted to an invented value" -- §14's own words.
            assert row[model_col] == (item.model or "")
            if row[model_col]:
                seen_a_model = True
            joined = f"{row[model_col]} {row[name_col]}".strip()
            assert joined == display[item.sid], item.sid
        assert seen_a_model, "the fixture must exercise a row that states a model"

    def test_the_quantity_is_a_number_and_the_dimension_is_the_formatter(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        sheets = _sheets(serialize_workbook(build_file2(run.model, config, formatter)))
        columns = list(sheets["Equipment Register"][0])
        qty_col, dim_col = columns.index("Qty"), columns.index("Dimensions")
        by_sid = {row[1]: row for row in sheets["Equipment Register"][1:]}
        for item in run.model.equipment:
            assert by_sid[item.sid][qty_col] == item.qty
            assert isinstance(by_sid[item.sid][qty_col], int)
            assert by_sid[item.sid][dim_col] == formatter.render(item.dims)

    def test_the_watermark_is_a_short_label_for_the_pictogram_it_names(
        self, run: RunResult, config, formatter: DimFormatter
    ) -> None:
        """§13 asks this column for "a short descriptive icon-category label",
        and gives `Storage/Shelf` as one of its examples.

        It carried the rule's `note` instead -- *Storage, quarantine or
        controlled storage* -- which is the sentence written to explain the rule
        to a reviewer. The Legend keeps the note, and rightly: a legend says
        what a glyph covers. The register says what it is called. Different
        wording, same pictogram, which is what this now asserts.
        """
        labels: dict[str, str] = {}
        for rule in config.seq("icons.category_rules"):
            if rule.get("value") and rule.get("label"):
                labels.setdefault(str(rule["value"]), str(rule["label"]))
        recipe = {icon.sid: icon.recipe_id for room in run.model.rooms for icon in room.icons}

        sheets = _sheets(serialize_workbook(build_file2(run.model, config, formatter)))
        columns = list(sheets["Equipment Register"][0])
        wm_col = columns.index("Watermark")
        by_sid = {row[1]: row for row in sheets["Equipment Register"][1:]}
        for item in run.model.equipment:
            shown = by_sid[item.sid][wm_col]
            assert shown == labels[recipe[item.sid]]
            # A label, not the sentence: §13's examples are two or three words.
            assert shown and len(shown) <= 24, shown
            assert "," not in shown, f"{shown} reads as prose, not a label"

    def test_every_pictogram_rule_carries_a_label(self, config) -> None:
        """§13: a category matching no pattern "resolves to the generic fallback
        label, never a blank cell" -- so every rule needs one, the catch-all
        included, or some row somewhere reaches a rule with nothing to print."""
        for rule in config.seq("icons.category_rules"):
            assert rule.get("label"), rule.get("id")

    def test_an_unknown_sort_is_refused(
        self, run: RunResult, formatter: DimFormatter
    ) -> None:
        bad = load_config(set_overrides=["registers.equipment.sort=by_vibes"])
        with pytest.raises(ReportError) as exc:
            build_file2(run.model, bad, formatter)
        assert exc.value.code == "E-RPT-004"


# ------------------------------------------------ the four files cannot disagree
#
# Every per-file test above proves one file matches the model. This proves the
# files match *each other*, and does it against the bytes on disk rather than the
# in-memory model -- so a writer that drops a value on its way to a file, or a
# formatter used in one file and not another, is caught even while every per-file
# test still passes. The model is one source; these are the joins across it.


class TestHiddenColumns:
    """A column written but not displayed.

    The join identity has to sit on the row it identifies -- a sidecar file or
    a lookup keyed by row number breaks the moment somebody sorts the sheet,
    and breaks silently. Hidden keeps it on the row while leaving the file
    looking like the columns the specifications list.
    """

    def test_a_hidden_column_is_written_and_readable(self, tmp_path: Path) -> None:
        from openpyxl import load_workbook  # noqa: PLC0415

        from pharma_layout.report.xlsx import Sheet, workbook_of, write_workbook  # noqa: PLC0415

        path = write_workbook(
            workbook_of((Sheet("T", ("A", "Line ID"), [["v", "abc123"]], hidden=("Line ID",)),)),
            tmp_path / "h.xlsx",
        )
        book = load_workbook(path)
        sheet = book["T"]
        assert sheet.cell(row=2, column=2).value == "abc123"
        assert sheet.column_dimensions["B"].hidden is True
        assert sheet.column_dimensions["A"].hidden is False
        book.close()

    def test_hiding_a_column_that_is_not_there_is_a_writer_defect(self) -> None:
        """Silently ignoring it would hide nothing and say nothing, which is
        how a column meant to be invisible ends up on a customer's screen."""
        from pharma_layout.errors import ReportError  # noqa: PLC0415
        from pharma_layout.report.xlsx import Sheet, workbook_of  # noqa: PLC0415

        with pytest.raises(ReportError) as caught:
            workbook_of((Sheet("T", ("A",), [["v"]], hidden=("Nope",)),))
        assert caught.value.code == "E-RPT-002"

    def test_hiding_changes_nothing_about_determinism(self) -> None:
        from pharma_layout.report.xlsx import (  # noqa: PLC0415
            Sheet,
            serialize_workbook,
            workbook_of,
        )

        def build() -> bytes:
            return serialize_workbook(
                workbook_of((Sheet("T", ("A", "B"), [["x", "y"]], hidden=("B",)),))
            )

        assert build() == build()


class TestCrossFileConsistency:
    def _room_register(self, run: RunResult) -> dict[str, str]:
        """The emitted Room Register, read back from disk: {Room_ID: dimension}."""
        rows = _sheets(_artifact(run, "ROOM_REGISTER", ".xlsx").read_bytes())["Room Register"]
        header = list(rows[0])
        rid, dim = header.index("Room_ID"), header.index("Dimensions (m)")
        return {str(r[rid]): str(r[dim]) for r in rows[1:]}

    def test_the_room_register_lists_exactly_the_model_rooms(self, run: RunResult) -> None:
        """The register on disk names the model's rooms -- no more, no fewer."""
        assert set(self._room_register(run)) == {room.room_id for room in run.model.rooms}

    def test_every_equipment_row_points_at_a_registered_room(self, run: RunResult) -> None:
        """File 2 -> File 1 referential integrity: no equipment item sits in a
        room the Room Register does not carry."""
        registered = set(self._room_register(run))
        rows = _sheets(_artifact(run, "EQUIPMENT_REGISTER", ".xlsx").read_bytes())[
            "Equipment Register"
        ]
        col = list(rows[0]).index("Room (Room_ID)")
        referenced = {str(r[col]) for r in rows[1:]}
        assert referenced <= registered, referenced - registered

    def test_the_drawing_draws_every_registered_room_and_its_dimension(
        self, run: RunResult
    ) -> None:
        """File 1 <-> the drawing, on disk. Each room's id and its dimension
        string appear verbatim on the floor plan, so the register and the drawing
        state one id and one size per room -- the size the card carries is the
        size the register cell holds, character for character."""
        register = self._room_register(run)
        drawn = _svg_texts(_artifact(run, "FLOOR_PLAN", ".svg").read_text())
        for room_id, dimension in register.items():
            assert room_id in drawn, f"{room_id} is registered but not drawn"
            assert dimension in drawn, (
                f"{room_id}'s dimension {dimension!r} is in the register but not on the drawing"
            )

    def test_the_schematic_pages_draw_every_registered_dimension(self, run: RunResult) -> None:
        """File 1 <-> File 3, on disk. The two schematic pages are the same floor
        plan filtered to one flow each, so every dimension the register states is
        drawn on them too -- the fourth file cannot quote a different size."""
        register = self._room_register(run)
        svgs = _docx_svgs(_artifact(run, "SCHEMATIC_DIAGRAMS", ".docx").read_bytes())
        assert svgs, "File 3 always embeds its two diagrams"
        drawn = set().union(*(_svg_texts(svg) for svg in svgs.values()))
        missing = {dimension for dimension in register.values() if dimension not in drawn}
        assert not missing, missing
