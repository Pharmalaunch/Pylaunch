"""Step 3 §10 -- capacity, quantity and unit reconciliation.

`model.units_required` already does the arithmetic and returns a `Sizing`; this
turns that into §15's two capacity columns and the quantity, and applies the two
rules §10 states as refusals rather than calculations:

* "Do not convert incomparable units by guess. If the conversion cannot be
  proven, flag CAPACITY_UNIT_UNRESOLVED and **do not claim final quantity**."
* "Require practical headroom; flag CAPACITY_MARGIN_LOW for marginal
  configurations."

**Installed Group Capacity is `C x Q` and nothing else.** Step 2 §5 states it as
a blocking check -- "No other multiplier is allowed", and "Never multiply
capacity by number of source records. Source-record count is traceability, not
installed-capacity arithmetic." A requirement served by six Source Record IDs
needs the machines its demand needs, not six of them.

**The basis cell must name the rate that was actually used, not a literal that
reads the same on every row.** A first pass here wrote `"units/hour derated
to..."` unconditionally for every rate-limited row, which is §10 bullet 2's
own failure mode: on a row sized off `model.production_per_hour` -- because
the nameplate rate was stated in litres, kilograms or cases and could not be
divided into the demand -- that literal asserts a basis nobody used, and
neither figure the row was actually sized from appears anywhere on the sheet.
`units_required`'s §8.5 substitution is exactly the conversion bullet 4 asks
this module to record.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Final

from pharma_layout.model.throughput import is_comparable

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.config.resolved import ResolvedConfig
    from pharma_layout.matrix.plantsource import Requirement
    from pharma_layout.vendor.model import Sizing, VendorModel

__all__ = [
    "BASES",
    "CAPACITY_MARGIN_LOW",
    "CAPACITY_UNIT_UNRESOLVED",
    "CapacityReport",
    "capacity_report",
]

#: §10's two flags, verbatim.
CAPACITY_UNIT_UNRESOLVED: Final = "CAPACITY_UNIT_UNRESOLVED"
CAPACITY_MARGIN_LOW: Final = "CAPACITY_MARGIN_LOW"

#: §10 bullet 2 names six process-relevant bases ("units/hour, units/batch,
#: working volume/mass, usable shelf area plus cycle time, load/cycle plus
#: cycle time, pallet/storage positions, or another defensible basis"). A
#: cached `VendorModel` states a rated hourly figure and, where that figure's
#: unit does not match the plant's demand unit, a second figure the lookup
#: already converted (`production_per_hour`) -- nothing else the six others
#: would need (a batch's cycle time, a shelf's area, a pallet count) is a field
#: this cache carries, so these two kinds, plus "not rate-limited" for
#: equipment §8 never divides a demand into, are the only bases this module
#: can name without inventing data the lookup never recorded.
BASES: Final[tuple[str, ...]] = (
    "units/hour",
    "production rate (nameplate unit not comparable to demand; converted "
    "figure used)",
    "not rate-limited",
)

#: Fallback for §10's "practical headroom" where no config is in scope. The
#: configured value is `limits.capacity_headroom_min`; this is what the rule
#: means when nobody has set one, and it is stated rather than defaulted to zero
#: because zero headroom would flag nothing and read as "every row is fine".
_DEFAULT_HEADROOM: Final = Decimal("0.10")


@dataclass(frozen=True, slots=True)
class CapacityReport:
    """§15's capacity cells, and the flags §10 raises rather than guessing.

    ``units`` is ``None`` rather than a number wherever §10 forbids claiming
    one: a count nobody could derive is not zero and not one, and either would
    be read as a decision somebody made.
    """

    basis: str
    margin_pct: float | None
    units: int | None
    installed: Decimal | None
    flags: tuple[str, ...]


def _headroom(config: ResolvedConfig | None) -> Decimal:
    """§10's practical-headroom floor.

    `ResolvedConfig.raw` raises on an absent key rather than returning `None`,
    which is right: once Step 4 adds `limits.capacity_headroom_min` to the pack,
    a missing key means a broken config and should say so rather than silently
    falling back. The fallback is for the `config is None` caller only.
    """
    if config is None:
        return _DEFAULT_HEADROOM
    return Decimal(str(config.raw("limits.capacity_headroom_min")))


def _throughput_basis(model: VendorModel | None, config: ResolvedConfig | None) -> str:
    """§10 bullet 2's basis, named from what ``model`` actually states.

    Three cases:

    * No rate at all (``model`` is ``None``, or the lookup stated no hourly
      figure) -- names the basis kind and nothing else, rather than printing
      ``None`` as if it were a rate.
    * The nameplate rate's own unit is comparable to the demand -- the rate
      and unit the model itself states.
    * It is not, and `units_required` substituted `production_per_hour` (§8.5)
      -- both figures, and that a conversion happened, per bullet 4's "record
      every conversion equation and source basis". Comparability needs
      ``config`` (`model.throughput.classify_unit`'s vocabulary); where no
      config is in scope this cannot be told apart from the direct case, so it
      states the nameplate rate rather than guessing which one sized the row.
    """
    if model is None or model.throughput_per_hour is None:
        return BASES[0]
    unit = model.throughput_unit or "unstated unit"
    comparable = config is not None and is_comparable(model.throughput_unit, config)
    if comparable or model.production_per_hour is None:
        return f"{BASES[0]} ({model.throughput_per_hour} {unit}/hour, as rated)"
    return (
        f"{BASES[1]} -- nameplate {model.throughput_per_hour} {unit}/hour is not "
        f"comparable to the plant's demand unit, so this row is sized off the "
        f"lookup's stated production rate of {model.production_per_hour}/hour instead"
    )


def capacity_report(
    requirement: Requirement,
    model: VendorModel | None,
    sizing: Sizing | None,
    *,
    config: ResolvedConfig | None = None,
) -> CapacityReport:
    """§10's capacity cells for one row.

    ``requirement`` is taken for its demand basis and Source Record IDs -- the
    latter only so this module can be the place that *does not* multiply by
    them, which is Step 2 §5's blocking check and easier to keep true where the
    temptation lives than in a note somewhere else. ``model`` names the rate
    the basis cell states (`_throughput_basis`); the quantity and margin
    arithmetic itself runs entirely off the `Sizing` `units_required` already
    derived from it.
    """
    if sizing is None:
        return CapacityReport(
            basis="UNRESOLVED -- no sizing was computed for this row.",
            margin_pct=None,
            units=None,
            installed=None,
            flags=(),
        )
    if sizing.unit_mismatch:
        return CapacityReport(
            basis=(
                f"UNRESOLVED -- rate stated in {sizing.unit_mismatch}, demand counted "
                f"in the plant's own unit; §10 forbids converting by guess."
            ),
            margin_pct=None,
            units=None,
            installed=None,
            flags=(CAPACITY_UNIT_UNRESOLVED,),
        )
    if not sizing.rate_limited:
        return CapacityReport(
            basis=(
                f"{BASES[2]} -- this equipment handles a sample, a workflow or a "
                "store rather than the full output, so daily volume does not decide "
                "how many the plant buys."
            ),
            margin_pct=None,
            units=sizing.units,
            installed=None,
            flags=(),
        )
    if sizing.effective_capacity is None:
        return CapacityReport(
            basis="UNRESOLVED -- rate-limited but no effective capacity was stated.",
            margin_pct=None,
            units=None,
            installed=None,
            flags=(CAPACITY_UNIT_UNRESOLVED,),
        )
    # Step 2 §5: C x Q, and no other multiplier. `requirement.source_record_ids`
    # is deliberately not in this expression.
    installed = sizing.effective_capacity * Decimal(sizing.units)
    demand = sizing.demand_per_day
    margin = (installed - demand) / demand if demand > 0 else Decimal(0)
    flags = (CAPACITY_MARGIN_LOW,) if margin < _headroom(config) else ()
    basis = _throughput_basis(model, config)
    return CapacityReport(
        basis=(
            f"{basis}, derated to {sizing.effective_capacity} per day per unit x "
            f"{sizing.units} unit(s) = {installed} against aggregate plant demand "
            f"{demand} per day, over {len(requirement.source_record_ids)} Source "
            f"Record ID(s) (traceability, not a multiplier)."
        ),
        margin_pct=float(margin * 100),
        units=sizing.units,
        installed=installed,
        flags=flags,
    )
