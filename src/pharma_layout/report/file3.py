"""File 3 -- the Schematic Diagrams document.

Two full-page diagrams, one per page, nothing else: Diagram 1 isolates the
material and truck flow, Diagram 2 the personnel flow. Each is the same floor
plan the drawing renders, filtered to one flow so a reader sees one movement at a
time without the other crossing it -- which is the whole reason the two are
separated onto their own pages rather than layered on one.

**Vector, not raster.** Each diagram is embedded as the SVG itself, so File 3 is
a function of the model's bytes exactly as the other files are; a rasteriser
would make the document depend on a font stack and a cairo version no determinism
contract could pin. OOXML requires a raster *fallback* beside the vector, so a
small, deterministic placeholder is generated for the rare pre-2016 Word that
cannot show the SVG -- it names the diagram and says where to open it. Word 2016
and later, Word Online and Word for Mac all render the vector.

**The drawing is not re-rendered here.** The two diagrams come from
``render_sheets`` -- the one drawing engine -- against a model with its flows
filtered, so a schematic and the floor plan cannot disagree about where a room
sits. The archive is normalised the way every other Office file this build
writes is, behind ``output.docx_normalize_zip_timestamps``.
"""

from __future__ import annotations

import io
import re
import tempfile
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path

import docx
from docx.document import Document
from docx.enum.text import WD_BREAK
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import nsmap, qn
from docx.parts.image import ImagePart
from docx.shared import Cm, Emu, Length
from docx.text.run import Run
from PIL import Image as PILImage
from PIL import ImageDraw, ImageFont

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.dim import DimFormatter
from pharma_layout.model.enums import FlowKind
from pharma_layout.model.fdm import FacilityDataModel
from pharma_layout.model.units import Scale
from pharma_layout.naming import artifact_name
from pharma_layout.render.sheet import render_sheets
from pharma_layout.report.ooxml import EPOCH_DT, normalize_zip

__all__ = ["build_file3", "write_file3"]

#: The Microsoft extension that carries a vector SVG beside its raster fallback,
#: and its fixed extension GUID. Registered on python-docx's namespace map so
#: ``OxmlElement('asvg:svgBlip')`` resolves the prefix; ``setdefault`` so importing
#: this module twice does not fight over it.
_SVG_NS = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
_SVG_EXT_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"
nsmap.setdefault("asvg", _SVG_NS)

#: A4 portrait with 1 cm margins, leaving a 19 x 27.3 cm area a diagram fits into.
_PAGE_W, _PAGE_H = Cm(21.0), Cm(29.7)
_MARGIN = Cm(1.0)
_AVAIL_W, _AVAIL_H = Cm(19.0), Cm(27.3)

#: Reads the width and height off the SVG root, for the fit-to-page aspect ratio.
_SVG_SIZE = re.compile(rb'<svg\b[^>]*?\bwidth="([\d.]+)"[^>]*?\bheight="([\d.]+)"')

#: Width in pixels of the deterministic fallback raster; the height follows the
#: diagram's aspect ratio. Large enough to read the placeholder, small enough
#: that the fallback costs a few kilobytes against a vector it will rarely show.
_FALLBACK_W = 900


@dataclass(frozen=True, slots=True)
class _Diagram:
    """One page of File 3: its flow label, the SVG, and its raster fallback."""

    label: str
    svg: bytes
    ratio: Decimal


def build_file3(
    model: FacilityDataModel, config: ResolvedConfig, formatter: DimFormatter, scale: Scale
) -> Document:
    """Assemble the two-page schematic document from the filtered floor plans."""
    diagrams = (
        _diagram(_material_only(model), config, formatter, scale, "Material & Truck Flow"),
        _diagram(_personnel_only(model), config, formatter, scale, "Personnel Flow"),
    )
    doc = docx.Document()
    _pin_properties(doc)
    section = doc.sections[0]
    section.page_width, section.page_height = _PAGE_W, _PAGE_H
    section.left_margin = section.right_margin = _MARGIN
    section.top_margin = section.bottom_margin = _MARGIN

    for index, diagram in enumerate(diagrams):
        width, height = _fit(diagram.ratio)
        paragraph = doc.add_paragraph()
        paragraph.paragraph_format.space_before = Cm(0)
        paragraph.paragraph_format.space_after = Cm(0)
        run = paragraph.add_run()
        if index:
            run.add_break(WD_BREAK.PAGE)
        _embed_svg(doc, run, diagram, width=width, height=height)
    return doc


def write_file3(
    model: FacilityDataModel,
    config: ResolvedConfig,
    formatter: DimFormatter,
    scale: Scale,
    out_dir: Path,
) -> Path:
    """Write File 3 to ``out_dir`` and return its path."""
    doc = build_file3(model, config, formatter, scale)
    raw = io.BytesIO()
    doc.save(raw)
    data = raw.getvalue()
    if config.flag("output.docx_normalize_zip_timestamps"):
        data = normalize_zip(data)
    path = out_dir / artifact_name(config, "file3", ".docx")
    path.write_bytes(data)
    return path


# ------------------------------------------------------------- flow filtering


def _material_only(model: FacilityDataModel) -> FacilityDataModel:
    """The model showing only the material flow -- the truck routes stay."""
    legs = tuple(leg for leg in model.flows if leg.kind is FlowKind.MATERIAL)
    return replace(model, flows=legs)


def _personnel_only(model: FacilityDataModel) -> FacilityDataModel:
    """The model showing only the personnel flow -- no truck routes."""
    legs = tuple(leg for leg in model.flows if leg.kind is FlowKind.PERSONNEL)
    return replace(model, flows=legs, routes=())


# --------------------------------------------------------------- rendering


def _diagram(
    model: FacilityDataModel,
    config: ResolvedConfig,
    formatter: DimFormatter,
    scale: Scale,
    label: str,
) -> _Diagram:
    """Render one filtered floor plan to SVG bytes and measure its aspect ratio."""
    note = (
        f"File 3  ·  Schematic Diagram  ·  {label}  ·  "
        "Registers in File 1 are the authoritative source for every value shown here"
    )
    with tempfile.TemporaryDirectory() as tmp:
        sheets = render_sheets(model, config, formatter, scale, Path(tmp), banner_note=note)
        svg = Path(sheets[0].path).read_bytes()
    return _Diagram(label=label, svg=svg, ratio=_aspect_ratio(svg))


def _aspect_ratio(svg: bytes) -> Decimal:
    """Width over height, read off the SVG root the canvas wrote."""
    match = _SVG_SIZE.search(svg)
    if match is None:
        return Decimal(1)
    width, height = Decimal(match.group(1).decode()), Decimal(match.group(2).decode())
    return width / height if height > 0 else Decimal(1)


def _fit(ratio: Decimal) -> tuple[Length, Length]:
    """The largest width x height at ``ratio`` fitting the available page area."""
    width: Length = _AVAIL_W
    height: Length = Emu(int(_AVAIL_W / ratio))
    if height > _AVAIL_H:
        height = _AVAIL_H
        width = Emu(int(_AVAIL_H * ratio))
    return width, height


# ------------------------------------------------------------ docx assembly


def _embed_svg(
    doc: Document, run: Run, diagram: _Diagram, *, width: Length, height: Length
) -> None:
    """Place the SVG as the picture, with the raster fallback beside it.

    The fallback goes in first through the ordinary path, which builds the
    picture and its ``<a:blip>``; the SVG is then related to the document part and
    named inside the blip's extension list, which is the pointer Word 2016+ reads.
    """
    shape = run.add_picture(io.BytesIO(_fallback_png(diagram)), width=width, height=height)
    blip = shape._inline.graphic.graphicData.pic.blipFill.blip

    part = doc.part
    partname = part.package.next_partname("/word/media/image%d.svg")
    svg_part = ImagePart(partname, "image/svg+xml", diagram.svg, None)
    svg_rid = part.relate_to(svg_part, RT.IMAGE)

    ext_lst = OxmlElement("a:extLst")
    ext = OxmlElement("a:ext")
    ext.set("uri", _SVG_EXT_URI)
    svg_blip = OxmlElement("asvg:svgBlip")
    svg_blip.set(qn("r:embed"), svg_rid)
    ext.append(svg_blip)
    ext_lst.append(ext)
    blip.append(ext_lst)


def _fallback_png(diagram: _Diagram) -> bytes:
    """A deterministic placeholder for a viewer that cannot show the SVG.

    Plain, ASCII, drawn with Pillow's built-in bitmap font, so its bytes depend
    on nothing but the label -- no host font, no timestamp. It names the diagram
    and says where the vector opens, rather than being blank, which would read as
    a broken image.
    """
    height = max(1, int(_FALLBACK_W / float(diagram.ratio)))
    image = PILImage.new("RGB", (_FALLBACK_W, height), (245, 245, 242))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default()
    lines = (
        f"Schematic Diagram - {diagram.label}",
        "Vector image; open in Word 2016+ or Word Online to view.",
        "The floor plan is File 4.",
    )
    y = max(0, height // 2 - len(lines) * 8)
    for line in lines:
        draw.text((40, y), line, fill=(90, 90, 84), font=font)
        y += 20
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def _pin_properties(doc: Document) -> None:
    """Fix the document properties that would otherwise name the library or a date.

    The archive normaliser rewrites the core.xml timestamps regardless; this
    keeps the authorship line from reading ``python-docx`` on a governing document.
    """
    props = doc.core_properties
    props.author = "pharma-layout"
    props.last_modified_by = "pharma-layout"
    props.created = EPOCH_DT
    props.modified = EPOCH_DT
