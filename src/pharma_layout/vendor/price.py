"""Step 3 §7A -- the model-price ladder, as data.

§7A is the 24 Aug revision's largest single addition. Before it, a price was one
number in one column and the reader had no way to tell a quoted figure from a
remembered one. After it there are two columns -- §15's 13 and 14 -- and the
second is a claim about the first: which rung of a six-rung ladder supported it,
and therefore whether it may be called CONFIRMED.

**The rung is derived, not asked.** §7A defines each rung by *what kind of
source* the figure came from, and `VendorModel.cost_basis` already records
exactly that -- it has since the cost column stopped displaying a guess with the
authority of a measurement. So this module is a mapping from a basis the cache
already carries onto the ladder the script now names, which is why it needs no
re-fill and reaches no network.

Two of §7A's rules are not about the source at all and are applied on top:

* **The range rule.** "when the strongest supportable source provides a low-high
  range, use its arithmetic midpoint ... Because the single displayed value is
  derived from a range, Model Price Status = APPROXIMATE." A banded figure is
  therefore demoted to P3 however strong its source, which is the one path by
  which a published price loses CONFIRMED.
* **The used-market prohibition.** "Used, refurbished, auction, liquidation and
  distressed-sale prices are prohibited as the model-price basis". Such a figure
  does not get a weaker rung -- it gets none, and the row states no price.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.vendor.model import VendorModel

__all__ = [
    "APPROXIMATE",
    "CONFIRMED",
    "CONFIRMED_RUNGS",
    "PRICE_STATUSES",
    "PROHIBITED_BASES",
    "RUNGS",
    "describe",
    "indicative_cost",
    "model_price",
    "price_status",
    "rung_of",
]

#: §7A's six, strongest first.
RUNGS: Final[tuple[str, ...]] = ("P1", "P2", "P3", "P4", "P5", "P6")

#: §15: Model Price Status "must be exactly CONFIRMED or APPROXIMATE".
CONFIRMED: Final = "CONFIRMED"
APPROXIMATE: Final = "APPROXIMATE"
PRICE_STATUSES: Final[tuple[str, ...]] = (CONFIRMED, APPROXIMATE)

#: §7A: "CONFIRMED is permitted only for P1/P2 exact-model pricing." The
#: boundary is one-way, like §7's E1, so this is a membership test rather than a
#: comparison and an unrecognised rung fails closed to APPROXIMATE.
CONFIRMED_RUNGS: Final[tuple[str, ...]] = ("P1", "P2")

#: §7A: "Used, refurbished, auction, liquidation and distressed-sale prices are
#: prohibited as the model-price basis unless the execution request explicitly
#: changes the procurement scope to used equipment." No such request exists, so
#: the basis is refused outright rather than ranked low: a used machine's price
#: is a *correct* figure for a different question, and the danger is that it
#: looks like an answer to this one.
PROHIBITED_BASES: Final[tuple[str, ...]] = ("used market listing",)

#: `VendorModel.cost_basis` -> the rung §7A puts that kind of source on.
#:
#: `comparable model` maps to P5 rather than P4 deliberately. P4 is "closest
#: **same-manufacturer** family/model price" and P5 is "closest technically
#: equivalent model from **another** credible manufacturer"; the cache records
#: only that a comparable was used, not whose. Claiming P4 would assert a
#: sameness nothing recorded, so the weaker rung is the one the evidence
#: carries. Both are APPROXIMATE, so nothing a reader acts on turns on it.
_BASIS_RUNGS: Final[dict[str, str]] = {
    "quotation": "P1",
    "published list price": "P1",
    "distributor listing": "P2",
    "comparable model": "P5",
    "professional estimate": "P6",
}

#: Where the range rule lands a figure whose source would otherwise be P1 or P2.
#: §7A's P3 is the rung that names it: "exact-model credible new-equipment
#: public listing, **or exact-model source range/midpoint**".
_MIDPOINT_RUNG: Final = "P3"

_DEFINITIONS: Final[dict[str, str]] = {
    "P1": (
        "exact-model OEM/manufacturer published price/quote visible in "
        "attached/cached/indexed content"
    ),
    "P2": (
        "exact-model current authorized distributor/integrator price visible in "
        "attached/cached/indexed content"
    ),
    "P3": (
        "exact-model credible new-equipment public listing, or exact-model source "
        "range/midpoint"
    ),
    "P4": (
        "closest same-manufacturer family/model price matched on process function, "
        "technology, GMP architecture, automation and nearest capacity"
    ),
    "P5": (
        "closest technically equivalent model from another credible manufacturer "
        "matched on the same criteria"
    ),
    "P6": (
        "professional budgetary estimate based on one to three closest known "
        "new-equipment comparables or defensible component/unit-cost logic"
    ),
}


def describe(rung: str) -> str:
    """§7A's own definition of one rung, or a sentence saying it has none."""
    return _DEFINITIONS.get(
        rung, f"{rung!r} is not one of §7A's price rungs; no figure may rest on it."
    )


def rung_of(model: VendorModel | None) -> str | None:
    """§7A's rung for this model's figure, or ``None`` where §7A forbids one.

    ``None`` has one meaning and it is not "unknown": the basis is one §7A
    prohibits, so there is no supportable model price at all. A caller must
    state no figure rather than reach for a weaker one, because there is no
    weaker one to reach for -- the only price on hand is the prohibited one.
    """
    if model is None:
        return None
    basis = " ".join(model.cost_basis.split()).casefold()
    if basis in PROHIBITED_BASES:
        return None
    rung = _BASIS_RUNGS.get(basis)
    if rung is None:
        return None
    if rung in CONFIRMED_RUNGS and _banded(model):
        return _MIDPOINT_RUNG
    return rung


def price_status(rung: str | None) -> str:
    """§15's column 14 for a rung: CONFIRMED for P1/P2, APPROXIMATE otherwise.

    An unresolved rung answers APPROXIMATE rather than raising: the status
    column has two legal values and neither is blank, so the safe one is the
    one that claims less. A row with no price at all is caught by A22, which
    reads the *price* column and not this one.
    """
    return CONFIRMED if rung in CONFIRMED_RUNGS else APPROXIMATE


def model_price(model: VendorModel | None) -> int | None:
    """§15 column 13 -- one unit of the named model, in INR.

    ``None`` where there is no model, or where §7A refuses the only basis on
    hand. §7A's closest-known rule says such a row must fall to P4-P6 rather
    than stay blank; offline there is nothing to fall to, so the honest output
    is no figure and a failed A22 rather than a number nobody can defend.
    """
    if model is None or rung_of(model) is None:
        return None
    return model.cost_inr


def indicative_cost(price: int | None, units: int | None) -> int | None:
    """§15 column 37, and the product §16's A23 reconciles it against.

    §7A's quantity rule keeps the two columns apart: column 13 "is per one
    model/configuration unit and is not multiplied by Number of Equipment
    Required", and column 37 "is the later requirement/configuration-level
    amount". Before the revision one column tried to be both, and a reader
    summing it got a plant priced as though it bought one of everything.

    ``None`` unless both factors are known: a product with an unknown factor is
    not a smaller product, it is not a product.
    """
    if price is None or units is None:
        return None
    return price * units


def _banded(model: VendorModel) -> bool:
    return model.cost_low_inr is not None and model.cost_high_inr is not None
