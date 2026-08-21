"""Step 3 §7.3 -- the ranked model and the frozen cache that holds it.

Moved out of `vendors.py`, which the 500-line rule put over budget the moment
this module's six evidence fields were added to it. `Sizing` and
`units_required` come with it too: both exist only to read a model's
throughput, so they belong beside the model rather than in the file that
assembles the vendor list. The same was true of the seven `_dimension` /
`_cost_range` / `_dimension_source` / `_notes` / `_rate_limited` / `_converted`
/ `_throughput` cell formatters and the two sentinels they read
(`LOOKUP_FAILED`, `DIMENSIONS_UNAVAILABLE`): each one exists only to turn one
`VendorModel | None`'s fields into a display value, and moving them here was
what took `vendors.py` under the line limit once the six evidence fields
alone did not.

Nothing here reaches the network -- `VendorCache.load` reads a file on disk and
never performs the lookup it holds the answer to.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.throughput import is_comparable
from pharma_layout.vendor.evidence import STATUSES, UNSTATED

__all__ = [
    "DEFAULT_OEE",
    "DEFAULT_OPERATING_HOURS",
    "DEFAULT_WORKING_DAYS",
    "DIMENSIONS_UNAVAILABLE",
    "LOOKUP_FAILED",
    "SUPPORT_UNKNOWN",
    "SUPPORT_VALUES",
    "Sizing",
    "VendorCache",
    "VendorModel",
    "units_required",
]

#: §9's three verdicts, for the capability side of each hard gate. `unknown` is
#: not a failure state: §9 names HARD_GATE_UNRESOLVED as an outcome distinct
#: from rejection, so a researcher that could not establish a gate says so and
#: the row is withheld rather than reported non-compliant.
SUPPORT_VALUES: Final[tuple[str, ...]] = ("supported", "not_supported", "unknown")
SUPPORT_UNKNOWN: Final = "unknown"

#: §6 -- the three planning parameters, with the defaults §6 states. Prompted or
#: configured per run, and recorded in the output so any count can be re-derived.
DEFAULT_OEE: Final = Decimal("0.80")
DEFAULT_WORKING_DAYS: Final = 300
DEFAULT_OPERATING_HOURS: Final = 16

#: §7.5 -- what a row says when the lookup produced nothing, so an absence is
#: visible in the file rather than inferred from a blank.
LOOKUP_FAILED: Final = "AI_LOOKUP_FAILED"

#: §7.3 / §10 -- what a row says where the lookup could give no footprint, and
#: therefore where the room falls back to the category estimate. Spelled the
#: same in Dimension Source and in Notes so a reader filtering on either finds
#: the same rows.
DIMENSIONS_UNAVAILABLE: Final = "unavailable"


@dataclass(frozen=True, slots=True)
class VendorModel:
    """One ranked model, in §7.3's shape."""

    rank: int
    model: str
    manufacturer: str
    cost_inr: int
    market_rating: Decimal
    capacity_display: str
    throughput_per_hour: Decimal | None
    throughput_unit: str | None
    #: The same machine's rate expressed in the unit the *demand* is counted in.
    #: A dryer's nameplate is kilograms an hour and a pump's is litres an hour;
    #: neither can be divided into a demand in vials, and §8.5 says flag rather
    #: than divide. This is the conversion, asked of the lookup because the
    #: batch size, fill volume or units-per-case it needs is a fact about the
    #: operation rather than something this package can derive.
    #:
    #: ``None`` where the lookup could not convert honestly, which leaves the
    #: count unresolved and reported -- the correct outcome, and better than the
    #: number a guess would produce.
    production_per_hour: Decimal | None
    throughput_limited: bool
    #: §7.3 -- the physical footprint of *this specific model*, in metres.
    #: These are what the rooms are sized from where they exist: a model number
    #: on a datasheet has a length, and the category table this package used
    #: before was an engineering estimate standing in for one. All three are
    #: ``None`` together, and only when the lookup could find no comparable
    #: model either -- which is what ``dimension_source`` then says.
    length_m: Decimal | None = None
    width_m: Decimal | None = None
    height_m: Decimal | None = None
    #: Where the three figures came from: a manufacturer datasheet, a
    #: comparable model, a professional estimate, or unavailable. It decides
    #: whether the room is sized from the model or from the fallback table, so
    #: it is data rather than commentary.
    dimension_source: str = ""
    #: The model the dimensions actually describe -- the same model where its
    #: specs were known, otherwise the comparable one whose figures were used.
    #: Without it "comparable model" names no comparison.
    source_model_reference: str = ""
    #: Operating and maintenance space around the machine, as the lookup states
    #: it: "1.0 m all sides", or a per-face breakdown. Prose rather than a
    #: number because that is how clearances are published.
    service_clearance: str = ""
    #: Where the cost came from, in the same spirit as :attr:`dimension_source`.
    #:
    #: **Nothing published states the purchase price of pharmaceutical capital
    #: equipment.** It is quoted against a configuration and negotiated, so the
    #: lookup is asked for a professional estimate and returns one. Before this
    #: field a round-number guess was displayed with exactly the authority of a
    #: measured dimension, and a reader had no way to tell the two apart.
    #:
    #: Defaulted so a cache written before the field still loads: the tracked
    #: one holds ninety-four expensively-bought contexts, and requiring this
    #: would have thrown them away to gain a label.
    cost_basis: str = "unstated"
    #: The band around :attr:`cost_inr`, where the lookup could give one.
    #:
    #: §15 of Step 3 names the column "Indicative Equipment Cost INR / Range" --
    #: indicative, and a range. The point value stays beside it because Module
    #: 12's equipment line and the options report sum it and a total needs one
    #: number per row; the band is what a reader needs to judge whether that
    #: total is worth trusting.
    cost_low_inr: int | None = None
    cost_high_inr: int | None = None
    #: §15 column 38. Asked for by `filler.PROMPT`, required by
    #: `filler.REQUIRED_FIELDS`, recorded in the cache -- and dropped here until
    #: now, because there was no field to put it in.
    source_url: str = ""
    source_title: str = ""
    source_domain: str = ""
    #: §7's ladder. `UNSTATED` where the answering model was never asked, which
    #: is every entry written before this stage.
    evidence_level: str = UNSTATED
    #: §1A's permission status of the route that fetched it.
    source_status: str = "OK"
    #: §15 column 13.
    model_availability: str = ""
    #: §9's eleven gates need a capability to compare each demand against, and
    #: before Stage C3 the cache carried none: Tab 1 says what the requirement
    #: demands, and nothing said what the candidate supports. Each is one of
    #: `SUPPORT_VALUES`, judged by the researcher against the cluster's own GMP
    #: axes -- which the prompt states, because §6's key is built from exactly
    #: those seven.
    #:
    #: Defaulted so the tracked cache's ninety-four entries still load, for the
    #: same reason `evidence_level` defaults to `UNSTATED`: they were bought
    #: before the question existed and must not be given an answer they never
    #: gave.
    supports_moc: str = SUPPORT_UNKNOWN
    supports_cleaning: str = SUPPORT_UNKNOWN
    supports_sterilisation: str = SUPPORT_UNKNOWN
    supports_barrier: str = SUPPORT_UNKNOWN
    supports_containment: str = SUPPORT_UNKNOWN
    supports_automation: str = SUPPORT_UNKNOWN
    supports_utilities: str = SUPPORT_UNKNOWN
    supports_environment: str = SUPPORT_UNKNOWN
    supports_qualification: str = SUPPORT_UNKNOWN
    #: What the verdicts rest on, in the researcher's own words. Prose, because
    #: a gate that is `not_supported` is a purchasing decision and the reader
    #: needs the reason, not only the verdict.
    gate_notes: str = ""
    #: Whether the question this answer came from stated an automation
    #: architecture. `False` on every record carried across Stage C5's
    #: seven-axis migration, and on anything written before it -- such a record
    #: is a candidate for each automation level its old cluster spanned and an
    #: answer to none, which is why `migrate` also forces `supports_automation`
    #: to `unknown` on it.
    automation_stated: bool = False

    @property
    def has_dimensions(self) -> bool:
        """Whether this model states its own footprint.

        The question every room-sizing decision asks first: use the model's
        figures, or fall back to the category estimate. All three or none --
        a length without a width sizes nothing.
        """
        return None not in (self.length_m, self.width_m, self.height_m)

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> VendorModel:
        rate = raw.get("rated_throughput_per_hour")
        return cls(
            rank=int(raw["rank"]),
            model=str(raw["equipment_model_name"]),
            manufacturer=str(raw["manufacturer"]),
            cost_inr=int(raw["approx_cost_inr"]),
            cost_basis=_text_or_empty(raw.get("cost_basis")) or "unstated",
            cost_low_inr=_int_or_none(raw.get("cost_low_inr")),
            cost_high_inr=_int_or_none(raw.get("cost_high_inr")),
            market_rating=Decimal(str(raw["market_rating"])),
            capacity_display=str(raw["rated_capacity_display"]),
            throughput_per_hour=None if rate is None else Decimal(str(rate)),
            throughput_unit=raw.get("throughput_unit"),
            production_per_hour=(
                None
                if (native := raw.get("production_units_per_hour")) is None
                else Decimal(str(native))
            ),
            throughput_limited=bool(raw["throughput_limited"]),
            length_m=_decimal_or_none(raw.get("length_m")),
            width_m=_decimal_or_none(raw.get("width_m")),
            height_m=_decimal_or_none(raw.get("height_m")),
            dimension_source=_text_or_empty(raw.get("dimension_source")),
            source_model_reference=_text_or_empty(raw.get("source_model_reference")),
            service_clearance=_text_or_empty(raw.get("service_clearance")),
            source_url=_text_or_empty(raw.get("source_url")),
            source_title=_text_or_empty(raw.get("source_title")),
            source_domain=_text_or_empty(raw.get("source_domain")),
            evidence_level=_text_or_empty(raw.get("evidence_level")) or UNSTATED,
            source_status=_text_or_empty(raw.get("source_status")) or STATUSES[0],
            model_availability=_text_or_empty(raw.get("model_availability")),
            supports_moc=_support(raw.get("supports_moc")),
            supports_cleaning=_support(raw.get("supports_cleaning")),
            supports_sterilisation=_support(raw.get("supports_sterilisation")),
            supports_barrier=_support(raw.get("supports_barrier")),
            supports_containment=_support(raw.get("supports_containment")),
            supports_automation=_support(raw.get("supports_automation")),
            supports_utilities=_support(raw.get("supports_utilities")),
            supports_environment=_support(raw.get("supports_environment")),
            supports_qualification=_support(raw.get("supports_qualification")),
            gate_notes=_text_or_empty(raw.get("gate_notes")),
            automation_stated=bool(raw.get("automation_stated", False)),
        )


def _support(raw: object) -> str:
    """One §9 gate verdict, or `unknown` for anything outside `SUPPORT_VALUES`.

    Narrowing rather than accepting. A reply that answers "yes" has not answered
    the question §9 asks, and reading it as support is how a hard gate passes on
    a word nobody defined. `unknown` is the safe reading because it withholds
    release rather than granting it -- and because §9 names the unresolved
    outcome itself, saying so costs the candidate nothing it had earned.
    """
    text = "" if raw is None else str(raw).strip().casefold().replace(" ", "_")
    return text if text in SUPPORT_VALUES else SUPPORT_UNKNOWN


def _text_or_empty(raw: object) -> str:
    """A packed string field, or "" where the lookup had none to give.

    Not `str(x or "")`: that idiom reads a pandas NaN as the literal string
    "nan", which is what silently discarded a third of a column upstream of
    this one. This value comes from JSON rather than pandas and carries no
    NaN, but the guard in `tests/test_static_guards.py` matches the syntax
    rather than the source, and a reader should not have to know today's
    data source to tell a safe use from an unsafe one.
    """
    return "" if raw is None else str(raw)


def _int_or_none(raw: object) -> int | None:
    """A whole-rupee bound, or ``None`` where the lookup gave none.

    Not ``int(x or 0)``: a missing bound and a bound of zero are different
    facts, and a zero would be summed into a total as though somebody had
    priced the machine at nothing.
    """
    if raw is None or raw == "":
        return None
    try:
        return int(float(str(raw).replace(",", "")))
    except (TypeError, ValueError):
        return None


def _decimal_or_none(raw: object) -> Decimal | None:
    """A packed dimension, or ``None`` where the lookup had none to give.

    ``None`` is a legitimate answer -- §7.3 returns nulls where no comparable
    model's figures exist -- and it means the room falls back to the category
    estimate rather than being sized against a zero.
    """
    if raw is None or raw == "":
        return None
    try:
        return Decimal(str(raw))
    except (TypeError, ValueError, ArithmeticError):
        return None


@dataclass(slots=True)
class VendorCache:
    """The frozen lookup, read from disk and never written to by a run."""

    entries: dict[str, list[VendorModel]] = field(default_factory=dict)
    source: Path | None = None

    @classmethod
    def load(cls, path: Path | None) -> VendorCache:
        if path is None or not path.is_file():
            return cls(source=path)
        raw = json.loads(path.read_text("utf-8"))
        entries: dict[str, list[VendorModel]] = {}
        for key, record in raw.items():
            models = record.get("models", record) if isinstance(record, dict) else record
            entries[key] = [VendorModel.from_json(model) for model in models]
        return cls(entries=entries, source=path)

    def ranked(self, key: str, choice: int) -> VendorModel | None:
        """The model ranked ``choice`` under ``key`` -- §6's cluster key now,
        wherever this is read from the live Vendor Options path.

        A plain string rather than a `Context`: the type that used to key this
        method was five drug-level fields folded together, one of which was
        Dosage Form; §6 replaced it with the Research Cluster's seven
        compatibility axes, and nothing about this method cared which shape of
        key it was ever given, only that the same one is used to write and to
        read.
        """
        models = self.entries.get(key, [])
        return next((model for model in models if model.rank == choice), None)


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


def _dimension(model: VendorModel | None, field_name: str) -> object:
    """One footprint figure, or blank where the lookup had none.

    Blank rather than zero: §10 allows a blank only where the source says
    "unavailable", and a zero would size a room against a machine with no
    width.
    """
    if model is None:
        return ""
    value: Decimal | None = getattr(model, field_name)
    return float(value) if value is not None else ""


def _cost_range(model: VendorModel | None) -> str:
    """The band as text, or empty where the lookup gave no bounds.

    Written as one cell rather than two columns because it is read, not summed:
    the number a spreadsheet adds up is `Equipment Cost (INR)`, and a reader
    comparing tiers wants the spread beside it rather than two more numeric
    columns to mistake for one.
    """
    if model is None or model.cost_low_inr is None or model.cost_high_inr is None:
        return ""
    return f"{model.cost_low_inr:,} - {model.cost_high_inr:,}"


def _dimension_source(model: VendorModel | None) -> str:
    """§7.3's basis for the three figures, never left to be inferred.

    A blank dimension with a blank source is indistinguishable from a column
    nobody filled in, so a model that gave no figures says ``unavailable``
    rather than nothing -- which is also what §10 validates against.
    """
    if model is None:
        return ""
    if model.dimension_source:
        return model.dimension_source
    return "" if model.has_dimensions else DIMENSIONS_UNAVAILABLE


def _notes(model: VendorModel | None) -> str:
    """§7.5 / §10 -- what this row could not answer, in the file rather than out."""
    if model is None:
        return LOOKUP_FAILED
    if not model.has_dimensions:
        return DIMENSIONS_UNAVAILABLE
    return ""


def _rate_limited(model: VendorModel | None) -> str:
    """Whether daily production volume decides how many of these a plant buys.

    "Yes", "No", or blank where no model was cached at all -- three states, not
    two. A blank read as "No" would silently exempt an unanswered context from
    the sizing formula, which is the opposite of what an unanswered context
    should do.
    """
    if model is None:
        return ""
    return "Yes" if model.throughput_limited else "No"


def _converted(model: VendorModel | None) -> object:
    """The rate in the demand's own unit, or blank where none was supplied.

    Blank, not zero, for the reason the nameplate rate is: a machine with no
    stated conversion is not a machine that yields nothing an hour.
    """
    if model is None or model.production_per_hour is None:
        return ""
    return model.production_per_hour


def _throughput(model: VendorModel | None) -> object:
    """The rated hour as a number, or blank where the lookup states none.

    Blank rather than zero: a machine with no stated rate is not a machine that
    makes nothing an hour, and a consumer dividing a day's demand by zero would
    find that out the hard way.
    """
    if model is None or model.throughput_per_hour is None:
        return ""
    return model.throughput_per_hour
