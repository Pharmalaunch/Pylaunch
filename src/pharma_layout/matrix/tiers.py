"""Equipment tiers and cost ranking (Step 1 §7).

Every operation is offered three ways -- fully automated, semi-automated,
manual -- and the three are then **ranked by what they cost**, not by how
automated they are. §7 is explicit that the option number follows the price:
rank the three lowest to highest and label them 3, 2, 1.

**The ranking is not the automation order, and that is the interesting part.**
A manual line runs slower, so meeting the same daily volume takes more of them.
Enough of them and the manual option costs more in total than the semi-automated
one it was supposed to undercut. §7 requires the cost label to stand in that
case and an Engineering Note to explain it, rather than quietly relabelling to
make automation and price line up. On the tracked matrix this happens at the
filling line: semi-automated one unit at 40, manual five units at 50.

**Throughput is per category, not per drug.** §7 sets it once for an equipment
category and reuses it for every drug that has that category, so two drugs
running the same operation are sized against the same machine.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

__all__ = ["TIERS", "Priced", "Tier", "inversion_note", "rank"]


@dataclass(frozen=True, slots=True)
class Tier:
    """One automation level: what it is called, and what a unit of it costs."""

    key: str
    label: str
    #: §7's fixed capital-cost index, per unit. The only cost input there is.
    index: int
    plc: str
    scada: str
    #: Throughput as a fraction of the category's fully-automated rate.
    factor: Decimal


#: §7's three tiers and the fixed 100 / 40 / 10 index, unchanged across every
#: operation, archetype and drug. The throughput factors are the ratios the
#: tracked matrix holds exactly: a semi-automated line runs 5/11 of the
#: automated rate and a manual one 3/44 of it.
TIERS: Final = (
    Tier("full", "Fully Automated", 100, "Yes", "Yes", Decimal(1)),
    Tier("semi", "Semi-Automated (PLC-Assisted / RABS)", 40, "Yes", "No", Decimal(5) / Decimal(11)),
    Tier("manual", "Manual (Operator-Controlled)", 10, "No", "No", Decimal(3) / Decimal(44)),
)

#: The fully-automated hourly rate for a rate-limited category, as a multiple of
#: a 2200 units/hour base. Set once per category (§7) and read for every drug.
_BASE: Final = 2200
_RATE_MULTIPLE: Final[dict[str, int]] = {
    "powder filling line": 3,
    "ccit system": 3,
    "container closure integrity tester": 3,
    "liquid filling line": 4,
    "partial stoppering unit": 4,
    "dropper bottle filling line": 4,
    "canister bottle filling line": 4,
    "tube or jar filling line": 4,
    "cylinder filling line": 4,
    "capping / crimping machine": 6,
    "cartoning machine": 6,
    "blistering machine": 6,
    "bottling line": 6,
    "depyrogenation tunnel": 6,
    "stoppering unit": 6,
    "stoppering unit (post-lyophilization)": 6,
    "partial stoppering unit (pre-lyophilization)": 4,
    "sealing machine": 6,
    "vial washing machine": 6,
    "container washing machine": 6,
    "compression machine": 6,
    "labeling line": 8,
    "case packer": 10,
    "palletizer": 10,
}

#: Equipment sized to a batch rather than to an hourly rate: vessels, booths,
#: skids, storage. One unit serves the batch however large the daily volume is,
#: so a throughput division would be meaningless here (§7 prices per unit, and
#: the unit count is one).
_BATCH_SIZED_CAPACITY: Final = (
    "Batch-sized to Recommended Batch Size + 20% overage "
    "(custom-engineered single vessel/system)"
)


@dataclass(frozen=True, slots=True)
class Priced:
    """One tier, costed for one drug's daily volume."""

    tier: Tier
    units: int
    price: int
    capacity: str
    #: The option label this tier earned on price: "1 - Premium" and so on.
    option: str
    rate_limited: bool


def _rate(category: str, tier: Tier) -> int | None:
    """This tier's hourly rate for a category, or None if it is batch-sized."""
    multiple = _RATE_MULTIPLE.get(category.lower())
    if multiple is None:
        return None
    # Rounded, not truncated: 13200 x 5/11 is 6000 exactly in rational
    # arithmetic but 5999.999... in Decimal, and int() would publish a
    # machine rated 5,999 units an hour.
    exact = Decimal(_BASE * multiple) * tier.factor
    return int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def rank(category: str, daily_volume: Decimal, operating_hours: int) -> tuple[Priced, ...]:
    """The three tiers for an operation, priced and labelled by cost.

    Returned in cost order, cheapest first, which is also option order 3, 2, 1.
    Units come from the volume the tier must carry in a working day; price is
    §7's index times that count.
    """
    priced: list[tuple[int, int, Tier, str, bool]] = []
    for tier in TIERS:
        hourly = _rate(category, tier)
        if hourly is None or hourly <= 0:
            units, capacity, limited = 1, _BATCH_SIZED_CAPACITY, False
        else:
            per_day = hourly * operating_hours
            units = max(1, math.ceil(daily_volume / Decimal(per_day)))
            capacity = f"{hourly:,} units/hr rated"
            limited = True
        priced.append((tier.index * units, units, tier, capacity, limited))

    # Cheapest first. Ties break on the tier's own order so the ranking is
    # stable rather than dependent on how the list happened to be built.
    priced.sort(key=lambda row: (row[0], TIERS.index(row[2])))
    labels = ("3 - Lowest-cost", "2 - Budget", "1 - Premium")
    return tuple(
        Priced(
            tier=tier,
            units=units,
            price=price,
            capacity=capacity,
            option=label,
            rate_limited=limited,
        )
        for label, (price, units, tier, capacity, limited) in zip(labels, priced, strict=True)
    )


def inversion_note(priced: tuple[Priced, ...]) -> str:
    """§7 -- say so when a less automated tier costs more than a better one.

    Left silent, the row reads as though the option numbers track automation,
    and a reader comparing two operations would draw the wrong conclusion about
    both. Naming it is cheaper than a footnote nobody writes.
    """
    order = [entry.tier.key for entry in priced]
    if order == ["manual", "semi", "full"]:
        return ""
    return (
        "Cost-tier/automation-level inversion at this operation: ranking is by total "
        "capital cost per §7, and a lower-automation tier priced above a higher one "
        "because it needs more units to meet the same daily volume. The cost-based "
        f"label stands. Ranked cheapest first: {', '.join(order)}."
    )
