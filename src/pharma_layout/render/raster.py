"""A raster of an emitted drawing, for viewers that cannot show the vector.

OOXML lets a picture carry an SVG *and* a raster beside it, and Word 2016 and
later read the vector. Everything else -- Google Docs, Pages, Preview,
LibreOffice, Word 2013 -- reads the raster and only the raster. So the raster is
not a formality: for a large share of readers it *is* the drawing, and a
placeholder saying "open this somewhere else" renders the page blank to them.

**It rasterises the bytes that ship, not a second drawing.** The input is the
SVG already written, parsed back and replayed onto a Pillow canvas. A parallel
drawing routine could fall behind the renderer; a reading of the file cannot.
That is affordable because the canvas emits a closed, tiny vocabulary -- no
stylesheet, no ``class``, no ``transform``, no ``<g>``, every element carrying
its own presentation attributes -- so there is no cascade to resolve and the
parse is a flat walk in document order.

**Determinism.** Only the geometry the SVG states, Pillow's own bundled font,
and integer arithmetic reach the pixels; nothing reads the host's font stack or
clock. Antialiasing is a supersampled draw resampled down, which is a fixed
computation rather than a renderer setting. The same SVG gives the same PNG
bytes, which the determinism suite checks along with everything else.

**Deliberately not pixel-faithful.** Pillow's bundled face is not JetBrains
Mono, so text sets differently and a glyph may fall a pixel from where the
vector puts it. The fallback has to be *the drawing, legible* -- the vector is
what a reader measures against, and the register is what either of them is
checked against.
"""

from __future__ import annotations

import io
import itertools
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Final

from PIL import Image, ImageDraw, ImageFont

__all__ = ["rasterise"]

_SVG_NS: Final = "{http://www.w3.org/2000/svg}"

#: Output width in pixels. Sized so a room number on the floor plan stays
#: readable on screen at full width, against a file a document can carry.
_WIDTH_PX: Final = 1500
#: Drawn at this multiple and resampled down, which is where the smooth edges
#: come from -- Pillow's draw primitives have no antialiasing of their own.
_SUPERSAMPLE: Final = 2
#: Above this many pixels the supersample is dropped rather than risk a
#: several-hundred-megabyte intermediate on a very tall sheet.
_MAX_PIXELS: Final = 40_000_000

#: Arc flattening step. Half a degree keeps a door swing visibly round at the
#: supersampled size without turning a 44-arc sheet into a million points.
_ARC_STEP_RAD: Final = math.radians(0.5)

#: A `viewBox` states four numbers, a polyline needs two points, and an ellipse
#: is drawn from a centre and two radii. Named so the checks below read as
#: shape rather than as arithmetic.
_VIEWBOX_FIELDS: Final = 4
_MIN_POLYLINE: Final = 2
#: `#rrggbb` -- the only colour form the canvas writes.
_HEX_LEN: Final = 7
#: Coordinates arrive as decimals with one place, so anything this small is the
#: residue of float arithmetic rather than a length worth drawing.
_EPSILON: Final = 1e-9
#: Samples per bezier. None appear in the current drawings; this is here so a
#: future curve does not silently render as its chord.
_BEZIER_STEPS: Final = 24
#: Coordinate pairs each path command consumes.
_ARITY: Final = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "Q": 4, "A": 7}

_NUMBER: Final = re.compile(r"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?")
_COMMAND: Final = re.compile(r"[MmLlHhVvCcQqAaZz]")
_TOKEN: Final = re.compile(rf"{_COMMAND.pattern}|{_NUMBER.pattern}")

Point = tuple[float, float]
Colour = tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class _Paint:
    """One element's resolved colours and pen, in device pixels."""

    fill: Colour | None
    stroke: Colour | None
    width: int
    dash: tuple[float, ...]


def rasterise(svg: bytes, *, width_px: int = _WIDTH_PX) -> bytes:
    """Render ``svg`` to PNG bytes at ``width_px`` across."""
    root = ET.fromstring(svg.decode("utf-8"))
    view_w, view_h = _viewport(root)
    scale = width_px / view_w if view_w else 1.0
    height_px = max(1, round(view_h * scale))

    factor = _SUPERSAMPLE
    while factor > 1 and width_px * height_px * factor * factor > _MAX_PIXELS:
        factor -= 1

    # An RGB surface drawn through an RGBA pen: Pillow blends translucent ink
    # into an RGB image and writes it straight through on an RGBA one, where the
    # alpha is then dropped at save and a 10%-opacity shadow lands solid black.
    canvas = Image.new("RGB", (width_px * factor, height_px * factor), (255, 255, 255))
    pen = ImageDraw.Draw(canvas, "RGBA")
    for element in root.iter():
        _draw(pen, element, scale * factor)

    if factor > 1:
        canvas = canvas.resize((width_px, height_px), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    canvas.save(out, format="PNG", optimize=True)
    return out.getvalue()


def _viewport(root: ET.Element) -> tuple[float, float]:
    """The drawing's own coordinate extent, from the viewBox where it has one."""
    box = root.get("viewBox")
    if box:
        parts = [float(v) for v in _NUMBER.findall(box)]
        if len(parts) == _VIEWBOX_FIELDS:
            return parts[2], parts[3]
    return float(root.get("width") or 1), float(root.get("height") or 1)


# ---------------------------------------------------------------- dispatch


def _draw(pen: ImageDraw.ImageDraw, element: ET.Element, scale: float) -> None:
    tag = element.tag.removeprefix(_SVG_NS)
    if tag == "rect":
        _rect(pen, element, scale)
    elif tag == "circle":
        _circle(pen, element, scale)
    elif tag == "ellipse":
        _ellipse(pen, element, scale)
    elif tag == "path":
        _path(pen, element, scale)
    elif tag == "text":
        _text(pen, element, scale)


def _rect(pen: ImageDraw.ImageDraw, element: ET.Element, scale: float) -> None:
    paint = _paint(element, scale)
    x, y = _num(element, "x") * scale, _num(element, "y") * scale
    box = (x, y, x + _num(element, "width") * scale, y + _num(element, "height") * scale)
    radius = _num(element, "rx") * scale
    if paint.dash and paint.stroke is not None:
        if paint.fill is not None:
            pen.rectangle(box, fill=paint.fill)
        _stroke_polyline(pen, [
            (box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3]), (box[0], box[1])
        ], paint)
        return
    if radius > 0:
        pen.rounded_rectangle(box, radius=radius, fill=paint.fill,
                              outline=paint.stroke, width=paint.width)
    else:
        pen.rectangle(box, fill=paint.fill, outline=paint.stroke, width=paint.width)


def _circle(pen: ImageDraw.ImageDraw, element: ET.Element, scale: float) -> None:
    paint = _paint(element, scale)
    cx, cy, r = _num(element, "cx") * scale, _num(element, "cy") * scale, _num(element, "r") * scale
    pen.ellipse((cx - r, cy - r, cx + r, cy + r), fill=paint.fill,
                outline=paint.stroke, width=paint.width)


def _ellipse(pen: ImageDraw.ImageDraw, element: ET.Element, scale: float) -> None:
    paint = _paint(element, scale)
    cx, cy = _num(element, "cx") * scale, _num(element, "cy") * scale
    rx, ry = _num(element, "rx") * scale, _num(element, "ry") * scale
    pen.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=paint.fill,
                outline=paint.stroke, width=paint.width)


def _path(pen: ImageDraw.ImageDraw, element: ET.Element, scale: float) -> None:
    paint = _paint(element, scale)
    for points, closed in _flatten(element.get("d") or "", scale):
        if len(points) < _MIN_POLYLINE:
            continue
        if paint.fill is not None and closed:
            pen.polygon(points, fill=paint.fill)
        if paint.stroke is not None:
            _stroke_polyline(pen, [*points, points[0]] if closed else points, paint)


def _text(pen: ImageDraw.ImageDraw, element: ET.Element, scale: float) -> None:
    content = element.text or ""
    if not content.strip():
        return
    size = max(1, round(_num(element, "font-size", 10) * scale))
    font = _font(size, element.get("font-weight") == "bold")
    spacing = _num(element, "letter-spacing") * scale
    fill = _colour(element.get("fill"), 1.0) or (0, 0, 0, 255)
    x, y = _num(element, "x") * scale, _num(element, "y") * scale

    advance = sum(font.getlength(c) for c in content) + spacing * max(0, len(content) - 1)
    anchor = element.get("text-anchor", "start")
    if anchor == "middle":
        x -= advance / 2
    elif anchor == "end":
        x -= advance

    if not spacing:
        pen.text((x, y), content, font=font, fill=fill, anchor="ls")
        return
    for char in content:
        pen.text((x, y), char, font=font, fill=fill, anchor="ls")
        x += font.getlength(char) + spacing


# ----------------------------------------------------------------- painting


def _paint(element: ET.Element, scale: float) -> _Paint:
    alpha = _num(element, "opacity", 1)
    width = _num(element, "stroke-width") * scale
    dash = tuple(float(v) * scale for v in _NUMBER.findall(element.get("stroke-dasharray") or ""))
    return _Paint(
        fill=_colour(element.get("fill"), alpha),
        stroke=_colour(element.get("stroke"), alpha),
        width=max(1, round(width)) if width else 1,
        dash=dash,
    )


def _colour(value: str | None, alpha: float) -> Colour | None:
    """A hex colour at ``alpha``; ``None`` where the drawing asked for no paint.

    The canvas writes ``#rrggbb`` or ``none`` and nothing else, so an unknown
    string is a change in the canvas rather than a case to guess at, and is
    treated as no paint so it shows up as a missing mark rather than a wrong one.
    """
    if not value or value == "none" or not value.startswith("#") or len(value) != _HEX_LEN:
        return None
    return (
        int(value[1:3], 16),
        int(value[3:5], 16),
        int(value[5:7], 16),
        max(0, min(255, round(alpha * 255))),
    )


def _stroke_polyline(pen: ImageDraw.ImageDraw, points: list[Point], paint: _Paint) -> None:
    if paint.stroke is None:
        return
    if not paint.dash:
        pen.line(points, fill=paint.stroke, width=paint.width, joint="curve")
        return
    for start, end in _dashes(points, paint.dash):
        pen.line([start, end], fill=paint.stroke, width=paint.width)


def _dashes(points: list[Point], pattern: tuple[float, ...]) -> list[tuple[Point, Point]]:
    """Split a polyline into the drawn runs of a dash pattern.

    Pillow strokes solid lines only, so the pattern is walked here: distance
    along the path decides which run is on, exactly as a viewer does it, so the
    raster breaks its lines where the vector breaks them.
    """
    if not pattern or all(v <= 0 for v in pattern):
        return [(points[i], points[i + 1]) for i in range(len(points) - 1)]
    runs: list[tuple[Point, Point]] = []
    index, remaining, on = 0, pattern[0], True
    for (x0, y0), (x1, y1) in itertools.pairwise(points):
        length = math.hypot(x1 - x0, y1 - y0)
        travelled = 0.0
        while length - travelled > _EPSILON:
            step = min(remaining, length - travelled)
            if on:
                t0, t1 = travelled / length, (travelled + step) / length
                runs.append((
                    (x0 + (x1 - x0) * t0, y0 + (y1 - y0) * t0),
                    (x0 + (x1 - x0) * t1, y0 + (y1 - y0) * t1),
                ))
            travelled += step
            remaining -= step
            if remaining <= _EPSILON:
                index = (index + 1) % len(pattern)
                remaining, on = pattern[index], not on
    return runs


@lru_cache(maxsize=256)
def _font(size: int, bold: bool) -> ImageFont.FreeTypeFont:
    """Pillow's own bundled face, which travels with the library.

    Not the drawing's JetBrains Mono: reading a font off the host is the
    reproducibility hole this build refuses everywhere else, and the woff2 the
    page ships cannot be handed to Pillow without a decoder. Cached because a
    sheet asks for the same handful of sizes several hundred times.
    """
    del bold  # the bundled face has one weight; asking for another silently returns it
    font = ImageFont.load_default(size=size)
    if not isinstance(font, ImageFont.FreeTypeFont):  # pragma: no cover - Pillow < 10.1
        msg = "Pillow 10.1 or later is needed for a scalable bundled font."
        raise TypeError(msg)
    return font


# ------------------------------------------------------------------- paths


@dataclass(slots=True)
class _Trace:
    """A pen walking a ``d`` string, leaving one point list per subpath.

    One representation for all of it: a filled shape is the polygon through
    these points and a stroked one is the polyline, so fill, stroke and dash
    need no separate handling per command type. Carried as an object because a
    path command reads the position the previous one left and there are eight
    of them; threading five values through each would be worse.
    """

    scale: float
    x: float = 0.0
    y: float = 0.0
    start: Point = (0.0, 0.0)
    current: list[Point] = field(default_factory=list)
    done: list[tuple[list[Point], bool]] = field(default_factory=list)

    def moveto(self, x: float, y: float) -> None:
        self.close(joined=False)
        self.x, self.y = x, y
        self.start = (x, y)
        self.current = [(x * self.scale, y * self.scale)]

    def lineto(self, x: float, y: float) -> None:
        self.x, self.y = x, y
        self.current.append((x * self.scale, y * self.scale))

    def extend(self, points: list[Point], end: Point) -> None:
        self.current.extend(points)
        self.x, self.y = end

    def close(self, *, joined: bool) -> None:
        if len(self.current) > 1:
            self.done.append((self.current, joined))
        self.current = []
        if joined:
            self.x, self.y = self.start


def _flatten(d: str, scale: float) -> list[tuple[list[Point], bool]]:
    """Every subpath of ``d`` as a point list, curves and arcs sampled."""
    trace = _Trace(scale=scale)
    tokens = _TOKEN.findall(d)
    index, command = 0, ""

    while index < len(tokens):
        if _COMMAND.fullmatch(tokens[index]):
            command = tokens[index]
            index += 1
            if command in "Zz":
                trace.close(joined=True)
                continue
        elif command in "Mm":
            # A moveto with extra coordinate pairs continues as a lineto.
            command = "L" if command == "M" else "l"
        if index >= len(tokens) or not command:
            break

        arity = _ARITY.get(command.upper())
        if arity is None:  # an unknown command would mis-place everything after it
            break
        values = [float(v) for v in tokens[index : index + arity]]
        if len(values) < arity:
            break
        index += arity
        _apply(trace, command, values)

    trace.close(joined=False)
    return trace.done


def _apply(trace: _Trace, command: str, values: list[float]) -> None:
    """One path command, against the position the last one left."""
    upper, relative = command.upper(), command.islower()
    ox, oy = (trace.x, trace.y) if relative else (0.0, 0.0)
    if upper == "M":
        trace.moveto(ox + values[0], oy + values[1])
    elif upper == "L":
        trace.lineto(ox + values[0], oy + values[1])
    elif upper == "H":
        trace.lineto(ox + values[0], trace.y)
    elif upper == "V":
        trace.lineto(trace.x, oy + values[0])
    elif upper in "CQ":
        controls = [(ox + values[i], oy + values[i + 1]) for i in range(0, len(values), 2)]
        trace.extend(_bezier((trace.x, trace.y), controls, trace.scale), controls[-1])
    elif upper == "A":
        rx, ry, rotation, large, sweep, ex, ey = values
        end = (ox + ex, oy + ey)
        points = _arc(
            (trace.x, trace.y), end, radii=(rx, ry),
            rotation=rotation, large=bool(large), sweep=bool(sweep), scale=trace.scale,
        )
        trace.extend(points, end)


def _bezier(start: Point, controls: list[Point], scale: float) -> list[Point]:
    """A cubic or quadratic sampled at a fixed step, in device pixels."""
    points = [start, *controls]
    out: list[Point] = []
    for step in range(1, _BEZIER_STEPS + 1):
        t = step / _BEZIER_STEPS
        current = points
        while len(current) > 1:
            current = [
                (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                for a, b in itertools.pairwise(current)
            ]
        out.append((current[0][0] * scale, current[0][1] * scale))
    return out


def _arc(
    start: Point,
    end: Point,
    *,
    radii: tuple[float, float],
    rotation: float,
    large: bool,
    sweep: bool,
    scale: float,
) -> list[Point]:
    """An elliptical arc sampled along its sweep.

    SVG states an arc by where it ends; drawing one needs its centre. This is
    the endpoint-to-centre conversion of the SVG specification (F.6.5),
    including its correction for radii too small to span the two points.
    """
    x0, y0 = start
    x1, y1 = end
    rx, ry = abs(radii[0]), abs(radii[1])
    if rx == 0 or ry == 0 or (x0 == x1 and y0 == y1):
        return [(x1 * scale, y1 * scale)]

    phi = math.radians(rotation)
    cos_phi, sin_phi = math.cos(phi), math.sin(phi)
    dx2, dy2 = (x0 - x1) / 2, (y0 - y1) / 2
    x1p = cos_phi * dx2 + sin_phi * dy2
    y1p = -sin_phi * dx2 + cos_phi * dy2

    oversize = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if oversize > 1:
        rx, ry = rx * math.sqrt(oversize), ry * math.sqrt(oversize)

    numerator = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    denominator = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    factor = math.sqrt(max(0.0, numerator / denominator)) if denominator else 0.0
    if large == sweep:
        factor = -factor
    cxp, cyp = factor * rx * y1p / ry, -factor * ry * x1p / rx
    cx = cos_phi * cxp - sin_phi * cyp + (x0 + x1) / 2
    cy = sin_phi * cxp + cos_phi * cyp + (y0 + y1) / 2

    theta = math.atan2((y1p - cyp) / ry, (x1p - cxp) / rx)
    theta_end = math.atan2((-y1p - cyp) / ry, (-x1p - cxp) / rx)
    delta = theta_end - theta
    if not sweep and delta > 0:
        delta -= 2 * math.pi
    elif sweep and delta < 0:
        delta += 2 * math.pi

    steps = max(2, math.ceil(abs(delta) / _ARC_STEP_RAD))
    out: list[Point] = []
    for step in range(1, steps + 1):
        angle = theta + delta * step / steps
        px = cx + rx * math.cos(angle) * cos_phi - ry * math.sin(angle) * sin_phi
        py = cy + rx * math.cos(angle) * sin_phi + ry * math.sin(angle) * cos_phi
        out.append((px * scale, py * scale))
    return out


def _num(element: ET.Element, name: str, default: float = 0.0) -> float:
    raw = element.get(name)
    if raw is None:
        return default
    match = _NUMBER.search(raw)
    return float(match.group()) if match else default
