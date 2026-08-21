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
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.config.resolved import ResolvedConfig
    from pharma_layout.matrix.plantsource import Requirement
    from pharma_layout.vendor.model import Sizing, VendorModel

__all__ = [
    "CAPACITY_MARGIN_LOW",
    "CAPACITY_UNIT_UNRESOLVED",
    "CapacityReport",
    "capacity_report",
]

#: §10's two flags, verbatim.
CAPACITY_UNIT_UNRESOLVED: Final = "CAPACITY_UNIT_UNRESOLVED"
CAPACITY_MARGIN_LOW: Final = "CAPACITY_MARGIN_LOW"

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
    temptation lives than in a note somewhere else. ``model`` is accepted for
    the caller's symmetry with `gate_report` and `fit_score`, which both take
    the candidate alongside the requirement; §10's arithmetic runs entirely off
    the `Sizing` `units_required` already derived from it.
    """
    del model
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
                "One unit -- not rate-limited: this equipment handles a sample, a "
                "workflow or a store rather than the full output, so daily volume "
                "does not decide how many the plant buys."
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
    return CapacityReport(
        basis=(
            f"units/hour derated to {sizing.effective_capacity} per day per unit x "
            f"{sizing.units} unit(s) = {installed} against aggregate plant demand "
            f"{demand} per day, over {len(requirement.source_record_ids)} Source "
            f"Record ID(s) (traceability, not a multiplier)."
        ),
        margin_pct=float(margin * 100),
        units=sizing.units,
        installed=installed,
        flags=flags,
    )
