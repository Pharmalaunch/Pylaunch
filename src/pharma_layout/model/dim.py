"""Room and equipment dimensions, and the single formatter for them.

The Dimension Consistency gate requires every dimension on a drawing to match
its register entry *character for character*.  The cheapest way to guarantee
that is to make it structurally impossible for the two to differ: both read the
same :class:`Dim` and call the same :meth:`Dim.render`.  There is no second
formatting path to drift.

Formatting is driven by config -- template, decimal places, rounding mode -- and
the locale is pinned to invariant.  A host locale producing ``8,0 x 6,0 m``
would fail the gate on a machine nobody tested on, which is exactly the kind of
defect that reaches a customer.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import InvariantError
from pharma_layout.model.units import CONTEXT, Metres, SquareMetres

__all__ = ["Dim", "DimFormatter"]


@dataclass(frozen=True, slots=True, order=True)
class Dim:
    """A length-by-width footprint in metres."""

    length: Metres
    width: Metres

    def __post_init__(self) -> None:
        if self.length.value <= 0 or self.width.value <= 0:
            raise InvariantError(
                "E-INV-030",
                f"A dimension must be positive, got {self.length} x {self.width}.",
                context={"length": str(self.length), "width": str(self.width)},
            )

    @property
    def area(self) -> SquareMetres:
        return self.length.by(self.width)

    @property
    def elongation(self) -> Decimal:
        """Longer side over shorter, always at least 1."""
        long_, short = max(self.length, self.width), min(self.length, self.width)
        return long_.ratio_to(short)

    def scaled(self, factor: Decimal) -> Dim:
        return Dim(self.length * factor, self.width * factor)

    @classmethod
    def from_area(cls, area: SquareMetres, elongation: Decimal) -> Dim:
        """Express an area as a rectangle at a target length-to-width ratio."""
        if elongation <= 0:
            raise InvariantError(
                "E-INV-031",
                f"Elongation ratio must be positive, got {elongation}.",
                context={"elongation": str(elongation)},
            )
        width = (area / elongation).side()
        return cls(width * elongation, width)


@dataclass(frozen=True, slots=True)
class DimFormatter:
    """Renders a :class:`Dim` the one sanctioned way.

    Built once from config and passed down.  Constructing it per call site would
    reintroduce the possibility of two sites disagreeing, which is the whole
    thing this exists to prevent.
    """

    template: str
    places: int
    rounding: str
    decimal_separator: str

    @classmethod
    def from_config(cls, config: ResolvedConfig) -> DimFormatter:
        template = config.text("format.dim_template")
        for token in ("{L}", "{W}"):
            if token not in template:
                raise InvariantError(
                    "E-INV-032",
                    f"`format.dim_template` must contain {token}; got {template!r}.",
                    context={"template": template},
                )
        return cls(
            template=template,
            places=config.integer("format.dim_places"),
            rounding=config.text("format.rounding"),
            decimal_separator=config.text("format.decimal_separator"),
        )

    def number(self, value: Metres) -> str:
        quantum = Decimal(1).scaleb(-self.places)
        text = str(value.value.quantize(quantum, rounding=self.rounding, context=CONTEXT))
        # str() on a Decimal always uses '.', so a project wanting another
        # separator substitutes here rather than relying on host locale.
        return text if self.decimal_separator == "." else text.replace(".", self.decimal_separator)

    def render(self, dim: Dim) -> str:
        """The one string both the register cell and the card tag use."""
        return self.template.format(L=self.number(dim.length), W=self.number(dim.width))
