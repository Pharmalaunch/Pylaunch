"""Building a pictogram from its recipe.

Every icon on this sheet -- equipment watermarks, site pictograms, pressure
regimes -- is a list of primitives in the config, interpreted here into SVG.
Nothing is drawn from a literal shape in code, so a new equipment category needs
a table entry rather than a branch.

**Two primitives, minimum, and it is checked.** §7f refuses a single unstyled
rectangle or circle as a pictogram: a lone shape is not an illustration, and a
generation pass that emits one is a defect rather than an acceptable
simplification. The count is enforced here at build time, where the recipe is
read, so a thin recipe fails on the first run instead of producing a sheet full
of grey boxes that technically satisfies a watermark-coverage check.

**Every dimension is a fraction of the parent.** A recipe never carries a sheet
coordinate. That is what lets the same cylinder glyph sit inside a 181-unit card
and a 420-unit one at the same visual weight, and what makes the watermark scale
with the card's own dimension-driven size rather than floating free of it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import RenderError
from pharma_layout.model.geometry import Rect
from pharma_layout.model.units import Units
from pharma_layout.render.canvas import Canvas

__all__ = ["Primitive", "RecipeBook", "emit"]

#: A pictogram needs at least this many primitives to be one.
MIN_PRIMITIVES = 2

#: Which field moves a shape along each axis. A rect and a path are placed by
#: their leading corner; a circle and an ellipse by their centre.
_OFFSET_KEYS: Final[Mapping[str, tuple[str, str]]] = {
    "rect": ("x", "y"),
    "path": ("x", "y"),
    "circle": ("cx", "cy"),
    "ellipse": ("cx", "cy"),
}


@dataclass(frozen=True, slots=True)
class Primitive:
    """One shape of a pictogram, already resolved to sheet coordinates.

    Colours are carried as *slot names* rather than hex values. A recipe says
    "paper" or "primary" and the caller resolves it against the palette for the
    element it is drawing into, so one truck glyph works on a site box and on a
    legend swatch without the table knowing either.
    """

    kind: str
    attrs: tuple[tuple[str, str], ...]
    bounds: Rect
    fill_slot: str | None = None
    stroke_slot: str | None = None
    stroke_width: Decimal | None = None


@dataclass(frozen=True, slots=True)
class RecipeBook:
    """The versioned icon table, interpreted."""

    recipes: Mapping[str, tuple[Mapping[str, Any], ...]]
    fallback: str

    @classmethod
    def from_config(cls, config: ResolvedConfig, path: str, fallback_path: str) -> RecipeBook:
        raw = config.mapping(path)
        book = {
            str(name): tuple(dict(part) for part in entry["parts"]) for name, entry in raw.items()
        }
        fallback = config.text(fallback_path)
        if fallback not in book:
            raise RenderError(
                "E-RND-003",
                f"The fallback recipe {fallback!r} is not in `{path}`.",
                remediation=f"Add it, or point `{fallback_path}` at one of: "
                f"{', '.join(sorted(book))}",
                context={"fallback": fallback},
            )
        for name, parts in book.items():
            # A `repeat` is one entry in the table but several shapes on the
            # sheet, so the count that matters is what actually gets drawn.
            drawn = sum(
                int(p.get("count", 1)) if str(p.get("shape")) == "repeat" else 1 for p in parts
            )
            if drawn < MIN_PRIMITIVES:
                raise RenderError(
                    "E-RND-004",
                    f"Icon recipe {name!r} draws {drawn} primitive(s).",
                    remediation="A pictogram is built from two or more primitives combined into "
                    "one grouped shape; a single unstyled rectangle or circle never satisfies "
                    "the requirement. Add a primitive or remove the recipe.",
                    context={"recipe": name, "primitives": drawn},
                )
        return cls(recipes=book, fallback=fallback)

    def build(self, recipe_id: str, box: Rect) -> tuple[Primitive, ...]:
        """Resolve a recipe into primitives placed inside ``box``."""
        parts = self.recipes.get(recipe_id) or self.recipes[self.fallback]
        out: list[Primitive] = []
        for part in parts:
            out.extend(self._part(part, box))
        return tuple(out)

    # ----------------------------------------------------------------- private

    def _part(self, part: Mapping[str, Any], box: Rect) -> list[Primitive]:
        shape = str(part["shape"])
        if shape == "repeat":
            return self._repeat(part, box)
        return [self._shape(shape, part, box)]

    def _repeat(self, part: Mapping[str, Any], box: Rect) -> list[Primitive]:
        """A row of identical primitives -- rollers, nozzle heads, shelf slats.

        The offset lands on a different field per shape, and getting that wrong
        is silent: the depyrogenation tunnel's three chevrons were being moved
        by ``cx``, which :meth:`_path` does not read, so all three drew on top
        of one another at the left edge and the tunnel rendered as a blank
        panel with a single tick beside it. The count was right, the primitive
        floor was satisfied, and the watermark carried nothing. Hence the
        table, and hence an unknown shape raising rather than taking a default
        that happens to be wrong for it.
        """
        count = int(part.get("count", MIN_PRIMITIVES))
        axis = str(part.get("axis", "x"))
        start = _frac(part, "start", Decimal(0))
        step = _frac(part, "step", Decimal("0.2"))
        inner = dict(part["part"])
        shape = str(inner["shape"])
        try:
            keys = _OFFSET_KEYS[shape]
        except KeyError:
            raise RenderError(
                "E-RND-010",
                f"A repeat cannot position a {shape!r}: no offset field is known for it.",
                remediation=f"Repeatable shapes are {', '.join(sorted(_OFFSET_KEYS))}. "
                "Adding one means saying which field moves it, because a shape moved by a "
                "field it does not read draws every copy in the same place.",
                context={"shape": shape},
            ) from None
        key = keys[0] if axis == "x" else keys[1]
        out: list[Primitive] = []
        for index in range(count):
            moved = dict(inner)
            moved[key] = start + step * index
            out.append(self._shape(shape, moved, box))
        return out

    def _shape(self, shape: str, part: Mapping[str, Any], box: Rect) -> Primitive:
        if shape == "path":
            return self._path(part, box)
        width, height = box.width, box.height
        if shape == "rect":
            x = box.x + width * _frac(part, "x", Decimal(0))
            y = box.y + height * _frac(part, "y", Decimal(0))
            w = width * _frac(part, "w", Decimal(1))
            h = height * _frac(part, "h", Decimal(1))
            rect = Rect(x, y, w, h)
            attrs = _xy(rect)
            corner = part.get("rx")
            if corner is not None:
                radius = min(width, height) * Decimal(str(corner))
                attrs = (*attrs, ("rx", _num(radius)))
        elif shape in ("circle", "ellipse"):
            cx = box.x + width * _frac(part, "cx", Decimal("0.5"))
            cy = box.y + height * _frac(part, "cy", Decimal("0.5"))
            basis = {"width": width, "height": height, "min_dim": min(width, height)}[
                str(part.get("r_basis", "min_dim"))
            ]
            rx = basis * _frac(part, "rx" if shape == "ellipse" else "r", Decimal("0.2"))
            ry = basis * _frac(part, "ry" if shape == "ellipse" else "r", Decimal("0.2"))
            rect = Rect(cx - rx, cy - ry, rx * 2, ry * 2)
            attrs = (
                (("cx", _num(cx)), ("cy", _num(cy)), ("r", _num(rx)))
                if shape == "circle"
                else (("cx", _num(cx)), ("cy", _num(cy)), ("rx", _num(rx)), ("ry", _num(ry)))
            )
        else:
            raise RenderError(
                "E-RND-005",
                f"Unknown icon primitive {shape!r}.",
                remediation="Recipes support rect, circle, ellipse and repeat.",
                context={"shape": shape},
            )
        return Primitive(kind=shape, attrs=attrs, bounds=rect, **_style(part, box))

    def _path(self, part: Mapping[str, Any], box: Rect) -> Primitive:
        """A templated outline -- the chevron in the depyrogenation tunnel.

        The template names its own anchor points and nothing else. Any other
        field is refused rather than substituted: a format string that can reach
        through an attribute is not a coordinate, and the same guard applies to
        the room-number templates for the same reason.
        """
        x0 = box.x + box.width * _frac(part, "x", Decimal(0))
        x1 = x0 + box.width * _frac(part, "w", Decimal("0.1"))
        y0 = box.y + box.height * _frac(part, "y", Decimal(0))
        y1 = y0 + box.height * _frac(part, "h", Decimal("0.1"))
        anchors = {
            "x": _num(x0),
            "x2": _num(x1),
            "xc": _num(x0 + (x1 - x0) / 2),
            "y0": _num(y0),
            "y1": _num(y1),
            "cy": _num(y0 + (y1 - y0) / 2),
        }
        template = str(part["d"])
        try:
            data = template.format(**anchors)
        except (KeyError, IndexError, ValueError) as exc:
            raise RenderError(
                "E-RND-006",
                f"Icon path template {template!r} names an anchor that does not exist: {exc}.",
                remediation=f"Templates may substitute {', '.join(sorted(anchors))} only.",
                context={"template": template},
            ) from exc
        return Primitive(
            kind="path",
            attrs=(("d", data),),
            bounds=Rect(x0, y0, x1 - x0, y1 - y0),
            **_style(part, box),
        )


def emit(
    canvas: Canvas,
    part: Primitive,
    *,
    layer: str,
    role: str,
    primary: str,
    palette: Mapping[str, str],
    opacity: Decimal | None = None,
    owner_id: str = "",
) -> None:
    """Draw one resolved primitive, resolving its palette slots.

    Shared by every caller that draws a pictogram, and shared for a concrete
    reason: a ``path`` part is stroked and never filled, and a second emitter
    that forgot that filled the pressure chevrons instead of stroking them --
    so all five regimes drew the same illegible sliver, and the icon that §13a
    requires be unambiguous carried nothing at all.
    """
    slots = {**palette, "primary": primary}
    fill = slots.get(part.fill_slot or "", primary) if part.fill_slot != "none" else "none"
    stroke = slots.get(part.stroke_slot or "") if part.stroke_slot else None
    if part.kind == "path":
        canvas.path(
            role,
            dict(part.attrs)["d"],
            part.bounds,
            layer=layer,
            stroke=stroke or primary,
            stroke_width=part.stroke_width or Decimal(1),
            fill="none",
            opacity=opacity,
            owner_id=owner_id,
        )
        return
    canvas.shape(
        role,
        part.kind,
        part.attrs,
        part.bounds,
        layer=layer,
        fill=fill,
        stroke=stroke,
        stroke_width=part.stroke_width,
        opacity=opacity,
        owner_id=owner_id,
    )


def _style(part: Mapping[str, Any], box: Rect) -> dict[str, Any]:
    """Palette slots and stroke weight, both relative to the parent element."""
    width = part.get("stroke_width_frac")
    return {
        "fill_slot": None if part.get("fill") is None else str(part["fill"]),
        "stroke_slot": None if part.get("stroke") is None else str(part["stroke"]),
        "stroke_width": (
            None if width is None else min(box.width, box.height).value * Decimal(str(width))
        ),
    }


def _frac(part: Mapping[str, Any], key: str, default: Decimal) -> Decimal:
    value = part.get(key)
    return default if value is None else Decimal(str(value))


def _num(value: Units) -> str:
    return f"{value.value.quantize(Decimal('0.01'))}"


def _xy(rect: Rect) -> tuple[tuple[str, str], ...]:
    return (
        ("x", _num(rect.x)),
        ("y", _num(rect.y)),
        ("width", _num(rect.width)),
        ("height", _num(rect.height)),
    )


def stacked(box: Rect, count: int, ratio: Decimal, max_aspect: Decimal) -> tuple[Rect, ...]:
    """One slot per icon, stacked vertically and centred.

    §13a is specific about the arrangement: one icon per line, in the same
    Room_ID-then-Source_Record_ID order as the Equipment Detail Block, so a
    reader can map an icon to the line above it. A grid breaks that mapping and,
    on a two-item room, pushes the pair either side of centre where one of them
    lands under the equipment text.

    Each slot keeps a sane aspect: a glyph drawn for a squarish box stretched
    across a wide card stops looking like the machine it depicts. ``max_aspect``
    is what bounds it, and on a two-item room it is usually the binding
    constraint rather than the card's width -- two icons halve the band's
    height, and the width follows the height. Most of these machines genuinely
    are long, so the cap sits well above square: it exists to stop a stretch,
    not to force one.
    """
    if count <= 0:
        return ()
    slot_h = box.height / count
    height = slot_h * ratio
    width = min(box.width * ratio, height * max_aspect)
    left = box.x + (box.width - width) / 2
    return tuple(
        Rect(left, box.y + slot_h * index + (slot_h - height) / 2, width, height)
        for index in range(count)
    )
