"""Physical and sheet quantities as distinct types.

This module exists because of one bug class.  The pipeline converts metres to
sheet units in the middle of layout, and every stage downstream handles both.
Mixing them produces a drawing that is wrong but *consistently* wrong: no gate
catches it, because a uniformly mis-scaled sheet still has zero overlaps, still
passes contrast, still renders.  It looks fine and every number on it is a lie.

Plain ``Decimal`` cannot prevent that, and neither can ``NewType`` -- both
``Metres`` and ``Units`` would remain ``Decimal`` to the type checker, so
``metres + units`` type-checks cleanly.  Small wrapper types do prevent it: the
only route from one to the other is :meth:`Metres.to_units`, which requires a
:class:`Scale`.  A stray conversion becomes a type error at the point it is
written rather than a subtly wrong coordinate months later.

The arithmetic that makes sense is defined; the arithmetic that does not is
absent by construction.  ``Metres * Metres`` yields :class:`SquareMetres`
because the dimension formula works in area, and ``SquareMetres`` has no
addition with ``Metres``.

**Decimal context.**  All arithmetic runs under a module-level context with a
fixed precision and rounding mode, set once here.  Leaving it to the ambient
context would make output depend on whatever the host or an imported library
last configured -- the definition of a reproducibility hole.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Context, Decimal
from typing import Final

from pharma_layout.errors import InvariantError

__all__ = ["CONTEXT", "ZERO_M", "ZERO_U", "Metres", "Scale", "SquareMetres", "Units", "dec"]

# 28 significant digits is Decimal's default and far beyond what building
# geometry needs; the point is that it is *stated*, not inherited.
CONTEXT: Final = Context(prec=28, rounding=ROUND_HALF_EVEN)


def dec(value: object) -> Decimal:
    """Coerce to Decimal, refusing float.

    Typed as ``object`` rather than a union so the runtime guard is reachable.
    Static safety comes from the quantity classes' own field annotations; this
    is the second line, for a value arriving from JSON or a spreadsheet where
    the type checker cannot see it.

    A float here is almost always a literal someone typed, and it carries binary
    rounding error into a value that will later be compared character-for-
    character between a register and a drawing.
    """
    if isinstance(value, float):
        raise InvariantError(
            "E-INV-010",
            f"A float ({value!r}) was used where an exact quantity is required.",
            context={"value": repr(value)},
        )
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int | str):
        return Decimal(value)
    raise InvariantError(
        "E-INV-013",
        f"Cannot use {type(value).__name__} as an exact quantity.",
        context={"value": repr(value)[:120]},
    )


def _same(this: object, other: object, op: str) -> None:
    """Reject mixed-quantity arithmetic at runtime.

    A static check alone is not enough: these are plain attribute-bearing
    objects, so ``Metres.__add__`` reading ``other.value`` would happily accept
    a ``Units`` and return a number that is meaningless but looks fine.  That is
    the whole failure mode this module exists to prevent, so it is closed at
    runtime too -- the cost is one isinstance per operation.
    """
    if type(this) is not type(other):
        raise TypeError(
            f"cannot {op} {type(this).__name__} and {type(other).__name__}; "
            f"convert explicitly (Metres.to_units(scale)) rather than mixing quantities"
        )


@dataclass(frozen=True, slots=True, order=True)
class Metres:
    """A length in metres: the domain's own unit, independent of any drawing."""

    value: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", dec(self.value))

    def __add__(self, other: Metres) -> Metres:
        _same(self, other, "add")
        return Metres(CONTEXT.add(self.value, other.value))

    def __sub__(self, other: Metres) -> Metres:
        _same(self, other, "subtract")
        return Metres(CONTEXT.subtract(self.value, other.value))

    def __mul__(self, factor: Decimal | int) -> Metres:
        """Scale a length. Multiplying two lengths gives area -- use :meth:`by`."""
        return Metres(CONTEXT.multiply(self.value, dec(factor)))

    __rmul__ = __mul__

    def __truediv__(self, divisor: Decimal | int) -> Metres:
        return Metres(CONTEXT.divide(self.value, dec(divisor)))

    def __neg__(self) -> Metres:
        return Metres(-self.value)

    def by(self, other: Metres) -> SquareMetres:
        """Area of a rectangle this long and ``other`` wide."""
        _same(self, other, "multiply")
        return SquareMetres(CONTEXT.multiply(self.value, other.value))

    def ratio_to(self, other: Metres) -> Decimal:
        """Dimensionless ratio -- the only division of two lengths that is meaningful."""
        _same(self, other, "divide")
        return CONTEXT.divide(self.value, other.value)

    def to_units(self, scale: Scale) -> Units:
        """Convert to sheet units. The single sanctioned crossing point."""
        return Units(CONTEXT.multiply(self.value, scale.units_per_metre))

    def quantize(self, places: int) -> Metres:
        return Metres(self.value.quantize(Decimal(1).scaleb(-places), context=CONTEXT))

    def __str__(self) -> str:
        return f"{self.value} m"


@dataclass(frozen=True, slots=True, order=True)
class SquareMetres:
    """An area. Produced by :meth:`Metres.by`; the dimension formula works here."""

    value: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", dec(self.value))

    def __add__(self, other: SquareMetres) -> SquareMetres:
        _same(self, other, "add")
        return SquareMetres(CONTEXT.add(self.value, other.value))

    def __sub__(self, other: SquareMetres) -> SquareMetres:
        _same(self, other, "subtract")
        return SquareMetres(CONTEXT.subtract(self.value, other.value))

    def __mul__(self, factor: Decimal | int) -> SquareMetres:
        return SquareMetres(CONTEXT.multiply(self.value, dec(factor)))

    __rmul__ = __mul__

    def __truediv__(self, divisor: Decimal | int) -> SquareMetres:
        return SquareMetres(CONTEXT.divide(self.value, dec(divisor)))

    def ratio_to(self, other: SquareMetres) -> Decimal:
        _same(self, other, "divide")
        return CONTEXT.divide(self.value, other.value)

    def side(self) -> Metres:
        """Side of the square with this area.

        ``Decimal.sqrt`` is correctly rounded, so this is reproducible in a way
        ``math.sqrt`` on a float would not be.
        """
        if self.value < 0:
            raise InvariantError(
                "E-INV-011",
                f"Negative area {self.value} has no side length.",
                context={"area": str(self.value)},
            )
        return Metres(self.value.sqrt(context=CONTEXT))

    def __str__(self) -> str:
        return f"{self.value} m2"


@dataclass(frozen=True, slots=True, order=True)
class Units:
    """A length in sheet units: the drawing's coordinate space.

    There is deliberately no ``to_metres``.  Sheet space is downstream of the
    model, and a value read back out of it would be a derived quantity
    masquerading as a source one.
    """

    value: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", dec(self.value))

    def __add__(self, other: Units) -> Units:
        _same(self, other, "add")
        return Units(CONTEXT.add(self.value, other.value))

    def __sub__(self, other: Units) -> Units:
        _same(self, other, "subtract")
        return Units(CONTEXT.subtract(self.value, other.value))

    def __mul__(self, factor: Decimal | int) -> Units:
        return Units(CONTEXT.multiply(self.value, dec(factor)))

    __rmul__ = __mul__

    def __truediv__(self, divisor: Decimal | int) -> Units:
        return Units(CONTEXT.divide(self.value, dec(divisor)))

    def __neg__(self) -> Units:
        return Units(-self.value)

    def ratio_to(self, other: Units) -> Decimal:
        _same(self, other, "divide")
        return CONTEXT.divide(self.value, other.value)

    def quantize(self, places: int = 1) -> Units:
        """Round for emission. The only place a coordinate loses precision."""
        return Units(self.value.quantize(Decimal(1).scaleb(-places), context=CONTEXT))

    def __str__(self) -> str:
        return str(self.value)


@dataclass(frozen=True, slots=True)
class Scale:
    """Metres-to-units conversion.

    Carried as an object rather than a loose Decimal so a conversion site reads
    ``length.to_units(scale)`` and cannot silently use the wrong factor.
    """

    units_per_metre: Decimal

    def __post_init__(self) -> None:
        upm = dec(self.units_per_metre)
        if upm <= 0:
            raise InvariantError(
                "E-INV-012",
                f"Scale must be positive, got {upm}.",
                context={"units_per_metre": str(upm)},
            )
        object.__setattr__(self, "units_per_metre", upm)

    def to_metres(self, length: Units) -> Metres:
        """Sheet units back to metres, for a figure that is reported as derived.

        :class:`Units` deliberately has no ``to_metres`` of its own, and that
        stays true: the objection there is that "a value read back out of it
        would be a derived quantity masquerading as a source one". This is the
        crossing for the case where it is not masquerading as anything -- the
        facility area programme, whose whole contract is to show its arithmetic
        and be audited as a computed figure.

        It lives on ``Scale`` rather than on ``Units`` for the same reason
        :meth:`Metres.to_units` does: a conversion site has to name the factor it
        used, and cannot reach one by accident.
        """
        return Metres(CONTEXT.divide(length.value, self.units_per_metre))

    def __str__(self) -> str:
        return f"{self.units_per_metre} units/m"


ZERO_M: Final = Metres(Decimal(0))
ZERO_U: Final = Units(Decimal(0))
