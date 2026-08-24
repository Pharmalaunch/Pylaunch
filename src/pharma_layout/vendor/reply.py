"""Step 3 §7.3/§7.4 -- reading a transport's reply, or refusing it.

Split out of `filler.py`, which the 500-line rule put over budget when Stage
C3's nine `supports_*` fields joined `REQUIRED_FIELDS`. The split is not
arbitrary: everything here validates *a reply*, and knows nothing about how the
reply was obtained. `filler.py` keeps the transports, the retry loop and the
cache write; this keeps the question "is this text a usable answer".

Nothing here reaches the network.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any, Final

from pharma_layout.vendor.budgets import SHORTLIST
from pharma_layout.vendor.evidence import LEVELS, may_state_exact_model
from pharma_layout.vendor.model import SOURCED_BASES
from pharma_layout.vendor.vendors import CHOICES

__all__ = ["MAX_UNITS", "REQUIRED_FIELDS", "parse", "scale_refusal"]

#: §7.3 -- every field a model record must carry. A reply missing one is
#: malformed, not partially usable.
REQUIRED_FIELDS: Final = (
    "rank",
    "equipment_model_name",
    "manufacturer",
    "approx_cost_inr",
    "cost_basis",
    "cost_low_inr",
    "cost_high_inr",
    "market_rating",
    "rated_capacity_display",
    # Where the figures came from, or null. Not used by any calculation: it is
    # what lets a reviewer months later tell a quoted price from a remembered
    # one, which is the difference between a number that can be checked and a
    # number that has to be trusted.
    "source_url",
    "rated_throughput_per_hour",
    "throughput_unit",
    # The rate in the unit the demand is counted in, which is the only one §8
    # can divide by. Required rather than optional: a reply that omits it is a
    # reply that leaves the sizing unresolved, and finding that out at fill time
    # -- when the answer can be asked for again -- beats finding it out in a
    # room register three stages later. `null` is a legitimate value and means
    # "no honest conversion exists"; absent means the schema was not followed.
    "production_units_per_hour",
    # §7.3 -- the physical footprint of the named model. Required rather than
    # optional for the same reason the conversion is: the rooms are sized from
    # these, and a reply that omits them leaves a room sized from an estimate
    # of a machine nobody measured. `null` is legitimate and means no
    # comparable model's figures exist; absent means the schema was not
    # followed.
    "length_m",
    "width_m",
    "height_m",
    "dimension_source",
    "source_model_reference",
    "service_clearance",
    "throughput_limited",
    # §7's ladder. Required rather than optional because an answer that omits
    # it is an answer whose evidence nobody can audit -- and finding that out at
    # fill time, when the question can be asked again, beats finding it out in a
    # purchase decision.
    "evidence_level",
    "source_title",
    # §15 column 15. A model a manufacturer has discontinued is a model the
    # plant cannot buy, whatever its datasheet says.
    "model_availability",
    # §9's capability side. Required rather than optional for the same reason
    # the evidence level is: a reply that omits them is a reply whose gates
    # nobody can check, and finding that out at fill time -- when the question
    # can be asked again -- beats finding it out in a sterile suite. `unknown`
    # is a legitimate value and is what an unestablished gate says; absent
    # means the schema was not followed. `gate_notes` is deliberately absent
    # from this list: it is commentary on the verdicts, and a researcher with
    # nothing to add should not be forced to invent a sentence.
    "supports_moc",
    "supports_cleaning",
    "supports_sterilisation",
    "supports_barrier",
    "supports_containment",
    "supports_automation",
    "supports_utilities",
    "supports_environment",
    "supports_qualification",
    # `supports_oem_capability` is deliberately absent from this list.
    # `prompt.py` describes it as "answer `unknown` unless you saw one of those
    # indicators", so the field has a working default that faithfully models
    # the guidance -- and the model reads that guidance as licence to omit it
    # entirely, measured over the first real fill of the tracked cache. Making
    # its omission legal is not silence about it: `VendorModel` defaults it to
    # `unknown`, ranking treats unknown as zero for the OEM axis, so an omitted
    # answer becomes the same conservative Option 3 score it would if the
    # researcher had typed `unknown` themselves. The gates below are different
    # -- each one can withhold a machine from the sheet, and a missing gate is
    # a decision nobody made.
)


#: §7's levels that state a fact about something other than the model named.
#: E4 is "Comparable model in same manufacturer/product family" and must say
#: which; E5 is an engineering bound and says so in `dimension_source`, so it is
#: not here -- demanding a reference of an estimate would make the honest answer
#: the unspeakable one.
_DERIVED_LEVELS: Final = ("E4",)

_RATING_CEILING: Final = 5.0

#: How many of one model a plant may need before the model is the wrong answer.
#:
#: §7.4 already asks for this in words -- name the inline/automated system a
#: plant of that size would install rather than more than two or three of a
#: model. Measured against a real refill, the sentence did not hold: the
#: lookup returned a 2.5 m2 pilot lyophilizer for a commercial line and §8
#: correctly divided the demand and asked for 977 of it. A sentence in a
#: prompt is a request. This is the gate.
MAX_UNITS: Final = 3

#: Hours a day the bound assumes -- the whole day, deliberately not §8's
#: operating hours or its OEE derating. Not a second sizing calculation: it
#: asks only whether the named machine *could* meet the demand under the most
#: favourable assumptions available, so it fires on a machine of the wrong
#: size and stays silent on one that is merely tight.
_BOUND_HOURS: Final = Decimal(24)

def scale_refusal(records: list[dict[str, Any]], demand_per_day: Decimal | None) -> str:
    """Why this answer names equipment of the wrong size, or "" where it does not.

    Only rate-limited equipment can be judged this way. Storage, a sampling
    booth or a QC workflow takes one unit whatever the volume, so there is no
    count to reason about -- and a context with no stated demand is not judged
    at all, because the gate needs a number to compare against and inventing one
    to reject by would be worse than letting the answer through.
    """
    if demand_per_day is None or demand_per_day <= 0:
        return ""
    for record in records:
        if not record.get("throughput_limited"):
            continue
        rate = record.get("production_units_per_hour") or record.get(
            "rated_throughput_per_hour"
        )
        if rate is None:
            continue
        try:
            per_day = Decimal(str(rate)) * _BOUND_HOURS
        except (ArithmeticError, ValueError):
            continue
        if per_day <= 0:
            continue
        units = int(-(-demand_per_day // per_day))
        if units > MAX_UNITS:
            name = record.get("equipment_model_name", "the model named")
            return (
                f"{name!r} is rated at {rate} units an hour. Meeting the stated "
                f"{demand_per_day:,.0f} units a day would take {units} of them even "
                f"running {_BOUND_HOURS} hours with no derating, so it is equipment "
                f"of the wrong scale for this line rather than a sizing question."
            )
    return ""


def parse(reply: str) -> list[dict[str, Any]]:
    """§7.3 -- read the reply as two ranked records, or refuse it.

    Parsed defensively per §7.4: a fenced block is unwrapped and leading prose
    is trimmed to the first bracket, because those are the two ways a model
    ordinarily decorates JSON. Anything past that is malformed and retried.
    """
    text = reply.strip()
    if text.startswith("```"):
        text = text.split("```")[1] if "```" in text[3:] else text[3:]
        text = text.removeprefix("json").strip()
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end < start:
        msg = "no JSON array in the reply"
        raise ValueError(msg)
    models = json.loads(text[start : end + 1])

    # §7: "shortlist no more than four technically plausible manufacturer/model
    # families". Two is the floor because §13 wants competing solutions and one
    # is not a comparison; four is `budgets.SHORTLIST`, and §8 forbids
    # researching "merely to increase citation count" past it.
    #
    # Exactly two was the rule until Stage C5, and it is why a blocked
    # candidate left an empty Choice: with no spare, a gate the researcher
    # answered `unknown` emptied the slot outright.
    if not isinstance(models, list) or not len(CHOICES) <= len(models) <= SHORTLIST:
        msg = (
            f"expected {len(CHOICES)} to {SHORTLIST} ranked models, got "
            f"{len(models) if isinstance(models, list) else type(models).__name__}"
        )
        raise ValueError(msg)
    for record in models:
        missing = [field for field in REQUIRED_FIELDS if field not in record]
        if missing:
            msg = f"model record is missing {', '.join(missing)}"
            raise ValueError(msg)
        if not 0 <= float(record["market_rating"]) <= _RATING_CEILING:
            msg = f"market_rating {record['market_rating']} is outside 0.0-5.0"
            raise ValueError(msg)
        if record["throughput_limited"] and not record["rated_throughput_per_hour"]:
            msg = "throughput_limited is true but no rate was given"
            raise ValueError(msg)
        basis = str(record.get("cost_basis", "")).strip().casefold()
        stated_url = record.get("price_source_url")
        cited = "" if stated_url is None else str(stated_url).strip()
        if basis in SOURCED_BASES and not cited:
            msg = (
                f"cost_basis {basis!r} claims a published figure but names no "
                "price_source_url; §7 forbids presenting an estimate as a price"
            )
            raise ValueError(msg)
        level = str(record["evidence_level"]).strip()
        if level not in LEVELS:
            msg = f"evidence level {level!r} is not one of §7's {', '.join(LEVELS)}"
            raise ValueError(msg)
        if may_state_exact_model(level) and not record.get("source_url"):
            msg = (
                "E1 states exact model evidence but names no source; §7 calls a "
                "result that only identifies a source discovery evidence, which "
                "cannot verify an exact specification"
            )
            raise ValueError(msg)
        if level in _DERIVED_LEVELS and not str(
            record.get("source_model_reference", "")
        ).strip():
            msg = (
                f"{level} is derived evidence and names nothing it was derived "
                "from; §7 forbids presenting family-level or comparable data as "
                "an exact manufacturer specification"
            )
            raise ValueError(msg)
    if sorted(int(record["rank"]) for record in models) != list(
        range(1, len(models) + 1)
    ):
        msg = f"the {len(models)} records are not ranked 1..{len(models)}"
        raise ValueError(msg)
    return sorted(models, key=lambda record: int(record["rank"]))
