"""Step 3 §8 -- how many of a model a plant needs.

Split out of `model.py`, which the 500-line rule put over budget when Stage
C5's price-provenance fields joined it. `Sizing` and `units_required` were
moved *into* that module from `vendors.py` for the same reason once, and the
split is by job rather than by size: everything here is the arithmetic that
turns a demand and a rate into a machine count, and it reads `VendorModel`
without knowing anything about how one is cached or rendered.

Nothing here reaches the network.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from pharma_layout.model.throughput import is_comparable

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.config.resolved import ResolvedConfig
    from pharma_layout.vendor.model import VendorModel

__all__ = ["Sizing", "units_required"]

#: §6 -- the three planning parameters, with the defaults §6 states.
DEFAULT_OEE = Decimal("0.80")
DEFAULT_WORKING_DAYS = 300
DEFAULT_OPERATING_HOURS = 16


@dataclass(frozen=True, slots=True)
class Sizing:
    """How a count was arrived at, so the figure can be argued with."""

    demand_per_day: Decimal
    effective_capacity: Decimal | None
    units: int
    rate_limited: bool
    #: The rate was stated in something the demand is not counted in -- a dryer
    #: rated in kilograms an hour against a demand in vials a day. Distinct from
    #: "no rate at all", because the remedy differs: one needs a lookup answered,
    #: the other needs a conversion nobody has supplied.
    unit_mismatch: str = ""


def units_required(
    demand_per_day: Decimal,
    model: VendorModel | None,
    *,
    config: ResolvedConfig,
    oee: Decimal = DEFAULT_OEE,
    operating_hours: int = DEFAULT_OPERATING_HOURS,
) -> Sizing:
    """§8 -- how many of this model meet this demand.

    Rated throughput is nameplate; OEE derates it to what a line sustains, and
    the operating hours turn an hourly rate into a day's output. The ceiling
    buys whole machines and the floor of one buys the step at all.

    Equipment that is not production-rate-limited -- storage, a QC workflow, a
    sampling booth -- takes one unit whatever the volume, because dividing a
    daily demand by a throughput it does not have would size it to nothing.

    **§8.5: the two must be counted in the same thing.** The demand is units of
    product a day. A rate stated in kilograms an hour, litres an hour or cases
    an hour is a rate for a different quantity, and dividing one by the other
    produces a number with no meaning that nevertheless looks like a machine
    count. The lookup answers in whatever unit the machine is really rated in --
    of the frozen cache's models, fourteen are litres, ten cases, six cartons
    and five kilograms -- so this is the common case, not the exotic one.

    ``config`` is required rather than defaulted for that reason: a caller that
    could omit the unit vocabulary would be a caller that could silently divide
    vials by kilograms, which is precisely what this stage did before, and what
    turned an ordinary product into a demand for sixty-six dryers.
    """
    if model is None or not model.throughput_limited:
        return Sizing(demand_per_day, None, 1, rate_limited=False)
    rate = model.throughput_per_hour
    if rate is None or rate <= 0:
        # §8.5 -- rate-limited but no rate is unresolved, not "one machine".
        return Sizing(demand_per_day, None, 0, rate_limited=True)
    if not is_comparable(model.throughput_unit, config):
        # The nameplate is in something else. The lookup is asked for the same
        # machine's rate in the unit the demand *is* counted in, precisely so a
        # dryer in kilograms an hour is still sizeable; where it supplied one,
        # that is what the division uses.
        if model.production_per_hour is not None and model.production_per_hour > 0:
            rate = model.production_per_hour
        else:
            # No honest conversion. Flagged, never divided.
            return Sizing(
                demand_per_day,
                None,
                0,
                rate_limited=True,
                unit_mismatch=model.throughput_unit or "not stated",
            )
    capacity = rate * Decimal(operating_hours) * oee
    units = max(1, math.ceil(demand_per_day / capacity))
    return Sizing(demand_per_day, capacity, units, rate_limited=True)
