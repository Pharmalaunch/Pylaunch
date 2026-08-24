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
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Final

from pharma_layout.model.throughput import is_comparable

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.config.resolved import ResolvedConfig
    from pharma_layout.vendor.model import VendorModel

__all__ = ["Sizing", "extract_daily_demand", "units_required"]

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


#: A number followed by a per-day or per-hour unit hint, plus roughly a
#: sentence of context on either side. The context is what lets a caller pick
#: the "required" number over the "installed" one, since the prose interleaves
#: them: "12,000 vials/h rated throughput (installed 144,000 vials/day...);
#: required net line rate 2,864 vials/h" -- the two /h and one /day all sit
#: in the same sentence and mean three different things.
_RATE = re.compile(
    r"([^.;()]{0,80})"
    # `(?<![\d,])` -- start at a proper number boundary. Without it the
    # greedy context group ate `4,29` of `4,296` and left `6` alone as the
    # number, sizing every filling requirement to sixty-four units.
    r"(?<![\d,])"
    r"([\d]{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)\s*(?:[a-zA-Z]+)?/(day|hour|h|hr)\b"
    r"([^.;()]{0,40})",
    re.IGNORECASE,
)

#: Keywords whose presence in the surrounding phrase means the number is the
#: *demand* on the plant rather than a machine's rated output. The list is
#: closed rather than heuristic: only phrases the tracked em2 actually uses,
#: kept in one place so a reader can audit what "required" means here.
_DEMAND_MARKERS: Final = ("required", "demand", "workload", "load", "aggregate")

#: Keywords that identify a *supply* rate -- what a machine or line can
#: produce -- which is not what §8 divides against.
_SUPPLY_MARKERS: Final = (
    "rated", "installed", "throughput", "capacity", "productive", "governing"
)


def extract_daily_demand(
    prose: str, *, operating_hours: int = DEFAULT_OPERATING_HOURS
) -> Decimal | None:
    """§8 -- pull a daily demand out of the plant tab's `demand_basis` prose.

    The revised Step 2 workbook states demand as prose. Two shapes recur:

    * The compact form -- "Aggregate plant demand across 2 served process(es):
      65,000 stoppers/day total required" -- one number, one unit, obviously
      the demand.

    * The interleaved form -- "12,000 vials/h rated throughput (installed
      144,000 vials/day at 12 effective productive h/day); required net line
      rate 2,864 vials/h" -- three numbers, two are *supply* (what the line
      can produce) and one is *demand* (what it must produce). Taking the
      first /day here gives 144,000 -- the line's max output -- and dividing
      by a candidate model's rate then asks "how many of a smaller machine
      to match a bigger machine's output", which sized the tracked em2's
      capping requirement to twenty-seven units.

    So the extractor reads the words around each number. A number in a phrase
    naming "required" / "demand" / "aggregate" is a demand number; a number
    in a phrase naming "rated" / "installed" / "throughput" / "capacity" is a
    supply number and is skipped. Falls back to first-any-number where no
    marker is present, since the compact form lacks either.

    Prefers per-day rates over per-hour among demand-marked numbers: a source
    that publishes "X/day total required" has already done the operating-
    hours arithmetic itself. Where only per-hour is on the demand side, the
    caller's `operating_hours` supplies the multiplier.

    Returns ``None`` where no rate is extractable. Batch-volume prose
    ("largest required batch volume 481.30 L") gets no answer, and forcing
    one by inventing a batches-per-day count would size the plant to a rate
    nobody stated -- exactly the fabrication §1 forbids.
    """
    if not prose:
        return None
    matches = _RATE.findall(prose)
    if not matches:
        return None

    demand_only = [m for m in matches if _classify(m[0], m[3]) == "demand"]
    pool = demand_only or [m for m in matches if _classify(m[0], m[3]) != "supply"]
    if not pool:
        return None

    per_day = _first_by_unit(pool, {"day"})
    if per_day is not None:
        return per_day
    per_hour = _first_by_unit(pool, {"h", "hour", "hr"})
    if per_hour is None:
        return None
    return per_hour * Decimal(operating_hours)


def _classify(before: str, after: str) -> str:
    """Whether the number sitting between `before` and `after` is demand,
    supply, or unmarked. A number named as "required" *and* as "throughput" in
    the same sentence is ambiguous and treated as supply -- the safer reading,
    since over-picking demand over-buys machines while under-picking it leaves
    a row unsized and reported."""
    context = f"{before} {after}".lower()
    is_demand = any(word in context for word in _DEMAND_MARKERS)
    is_supply = any(word in context for word in _SUPPLY_MARKERS)
    if is_supply:
        return "supply"
    if is_demand:
        return "demand"
    return "unmarked"


def _first_by_unit(
    matches: list[tuple[str, str, str, str]], units: set[str]
) -> Decimal | None:
    """The first extracted value whose unit is in ``units``, as a Decimal.

    Matches are 4-tuples now: (before, count, unit, after). The extra context
    groups are what `_classify` reads to decide demand-vs-supply, and they are
    ignored here."""
    for _before, count, unit, _after in matches:
        if unit.lower() in units:
            try:
                return Decimal(count.replace(",", ""))
            except (InvalidOperation, ValueError):
                continue
    return None
