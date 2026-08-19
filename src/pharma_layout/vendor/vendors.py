"""Step 3 -- the vendor list and the equipment-count formula.

Two rows per combined-tab row, one per ranked choice, fourteen columns. Half of
each row is copied, half is calculated, and a handful of fields come from a
frozen cache of what the market said.

**The count is the part that has to be right.** §8 sizes a machine against the
summed daily demand of every drug that passes through it, derated for real
output and scaled to a working day. Get the constituent list wrong and a shared
filling line is sized for one drug instead of three; get the derating wrong and
a plant is short a machine on paper it will discover on the floor. So the
arithmetic runs in ``Decimal``, rounds once at the final ceiling, and is spelled
out below rather than folded into a comprehension.

**Nothing here reaches the network.** §7 sources model, manufacturer, cost,
rating and capacity from a lookup; this module reads that lookup from a file on
disk and never performs it. What fills the file is a separate concern -- today a
person or a session, later an API -- and because the generator only ever reads,
the same inputs give the same vendor list, the same machine counts, the same
rooms and the same drawing, run after run. A context the cache does not hold is
reported by name rather than guessed at.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import MatrixError
from pharma_layout.matrix.combine import DELIMITER, Combined
from pharma_layout.model.lineid import LINE_ID_HEADER
from pharma_layout.model.throughput import is_comparable
from pharma_layout.report.xlsx import Sheet, serialize_workbook, workbook_of

__all__ = [
    "COLUMNS",
    "SPEC_COLUMNS",
    "Context",
    "Sizing",
    "VendorCache",
    "VendorModel",
    "build_vendor_list",
    "cache_key",
    "cache_template",
    "demands_for",
    "missing_contexts",
    "scales_for",
    "units_required",
]

#: §6 -- the three planning parameters, with the defaults §6 states. Prompted or
#: configured per run, and recorded in the output so any count can be re-derived.
DEFAULT_OEE: Final = Decimal("0.80")
DEFAULT_WORKING_DAYS: Final = 300
DEFAULT_OPERATING_HOURS: Final = 16

#: §5 -- every input row yields exactly this many output records.
CHOICES: Final = (1, 2)

#: §4.3 -- the output columns a to r, in order, then Notes.
#:
#: **Drug Name and Ingredient are deliberately not here.** §4.3 is explicit that
#: they are read from the matrix to reconstruct a shared row's constituents and
#: to find each one's volume, and are not emitted. A row of this file is a
#: machine, not a drug: the same machine serving three products is one row, and
#: naming one of the three on it would be picking a favourite.
COLUMNS: Final[tuple[str, ...]] = (
    "Sequence Number",
    "Option",
    "Choice",
    "Manufacturing Process Name",
    "Equipment Model Name",
    "Equipment Manufacturer",
    "Equipment Cost (INR)",
    "Market Rating",
    "Equipment Capacity",
    "Number of Equipment Required",
    "Equipment Category",
    "Equipment Function",
    # m to r -- the physical footprint of this specific model, and how much of
    # it is known. Rooms are sized from these where they exist, which is what
    # makes them data rather than description.
    "Equipment Length (m)",
    "Equipment Width (m)",
    "Equipment Height (m)",
    "Dimension Source",
    "Source Model/Reference",
    "Service Clearance",
    # §7.5 / §10 -- required by those sections though absent from Table 3's
    # eighteen: the column an unanswered lookup, an unavailable dimension or an
    # unmatched volume is reported in.
    "Notes",
    # Past r, and deliberately. §4.3 fixes the order of the columns it names
    # and says nothing about carrying more; these four are typed values the
    # cache already holds, and the workbook was writing only the prose of
    # `Equipment Capacity` and throwing them away. A consumer that cannot read
    # them has to recover them from that prose, and two stages did: a weighing
    # station's "0.01 mg readability" became a throughput and reported
    # 39,062,500% utilisation, a skid rated in litres qualified on the word
    # "vials" from the far end of its own sentence, and a palletizer's cases
    # per hour was divided into a demand counted in vials. None of that is a
    # parsing problem. It is a data-loss problem, and this is where the data
    # was being lost -- so a file conforming to Table 3 exactly is read
    # perfectly well, and one written here loses nothing.
    "Equipment Cost Range (INR)",
    "Cost Basis",
    "Rate Limited",
    "Rated Throughput (per hour)",
    "Throughput Unit",
    # The same rate in the unit the demand is counted in. Written beside the
    # nameplate rather than instead of it: a reader checking why a dryer was
    # sized at five needs both the 50 kg/hr it is sold as and the 3,000 units an
    # hour that was divided into the demand, or the figure cannot be argued with.
    "Production Units (per hour)",
    # Past everything §4.3 names and hidden in the written file. The join
    # identity has to sit on the row it identifies; a lookup kept anywhere else
    # breaks the first time somebody sorts this sheet, and breaks silently.
    LINE_ID_HEADER,
)

#: The first eighteen of :data:`COLUMNS` plus Notes -- what §4.3 fixes, and
#: therefore what a replacement of this stage has to produce. The rest is ours.
SPEC_COLUMNS: Final[tuple[str, ...]] = COLUMNS[:19]

#: §7.5 -- what a row says when the lookup produced nothing, so an absence is
#: visible in the file rather than inferred from a blank.
LOOKUP_FAILED: Final = "AI_LOOKUP_FAILED"

#: §7.3 / §10 -- what a row says where the lookup could give no footprint, and
#: therefore where the room falls back to the category estimate. Spelled the
#: same in Dimension Source and in Notes so a reader filtering on either finds
#: the same rows.
DIMENSIONS_UNAVAILABLE: Final = "unavailable"

#: The columns §7.2's cache key is built from.
_KEY_FIELDS: Final = (
    "Equipment Category",
    "Manufacturing Operation",
    "Equipment Function",
    "Dosage Form",
    "Option (1/2/3)",
)


@dataclass(frozen=True, slots=True)
class Context:
    """One distinct manufacturing context -- what a single lookup answers."""

    category: str
    operation: str
    function: str
    dosage_form: str
    option: str

    @property
    def key(self) -> str:
        return cache_key(
            self.category, self.operation, self.function, self.dosage_form, self.option
        )


def cache_key(category: str, operation: str, function: str, dosage_form: str, option: str) -> str:
    """§7.2's key: the five fields that determine the equipment, folded.

    One string rather than a tuple because the cache is a JSON file a person is
    expected to open and correct -- a tuple key would have to be encoded, and an
    encoding is a thing that can be got wrong on the way back in.

    Each part is taken up to its first ``;``. A combined row's dosage form names
    every form its machine serves, so keying on the whole cell would give a
    shared machine a different key from the same machine unshared, and adding a
    third drug would invalidate a cached answer for equipment that had not
    changed -- which is the opposite of what a cache is for. The first member is
    the one the group was keyed from, the same convention §5b uses everywhere
    else.
    """
    parts = (category, operation, function, dosage_form, option)
    return "|".join(part.split(DELIMITER)[0].strip().casefold() for part in parts)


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
        )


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

    def ranked(self, context: Context, choice: int) -> VendorModel | None:
        models = self.entries.get(context.key, [])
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


def _cell(row: tuple[object, ...], index: dict[str, int], column: str) -> str:
    """A row's column as trimmed text.

    Not `str(value or "")`: that renders a pandas NaN as the string "nan",
    which reads downstream as a value somebody supplied. A guard in
    `tests/test_static_guards.py` refuses the idiom outright.
    """
    value = row[index[column]]
    return "" if value is None else str(value).strip()


def _members(cell: object) -> list[str]:
    """A combined cell split back into its members, in member order."""
    text = "" if cell is None else str(cell)
    return [part.strip() for part in text.split(DELIMITER)] if DELIMITER in text else [text.strip()]


Volumes = dict[tuple[str, str, str, str], Decimal]


def _volumes(result: Combined) -> Volumes:
    """§8.2 -- annual production per drug, indexed once from the master tab.

    Built in a single pass and reused for every row, because §11 forbids
    re-scanning per record and a hundred drugs would notice.
    """
    # Indexed against the full copy: production volumes live in columns the
    # combined tab does not carry, and this walks `all_rows`.
    index = {name: position for position, name in enumerate(result.source_columns)}
    needed = ("Drug Name", "Ingredient", "Option (1/2/3)", "Manufacturing Operation")
    if any(column not in index for column in (*needed, "Annual Production")):
        return {}
    table: Volumes = {}
    for row in result.all_rows:
        parts = [_cell(row, index, column).casefold() for column in needed]
        key = (parts[0], parts[1], parts[2], parts[3])
        raw = row[index["Annual Production"]]
        try:
            table.setdefault(key, Decimal(str(raw)))
        except (TypeError, ValueError, ArithmeticError):
            continue
    return table


def demand_for(
    row: tuple[object, ...],
    index: dict[str, int],
    volumes: Volumes,
    *,
    working_days: int,
) -> tuple[Decimal, list[str]]:
    """§8.1 to §8.3 -- the daily volume a shared machine has to carry.

    The constituent list is the combined cells split apart and aligned, so a row
    serving three drugs sums three volumes. Daily volume is derived from annual
    production rather than read from the stored daily column, so the operator's
    chosen working-days figure governs the answer (§8.3).
    """
    drugs = _members(row[index["Drug Name"]])
    ingredients = _members(row[index["Ingredient"]]) if "Ingredient" in index else [""]
    option = _cell(row, index, "Option (1/2/3)").casefold()
    operation = _cell(row, index, "Manufacturing Operation").casefold()

    total = Decimal(0)
    unmatched: list[str] = []
    for position, drug in enumerate(drugs):
        ingredient = ingredients[position] if position < len(ingredients) else ""
        key = (drug.casefold(), ingredient.casefold(), option, operation)
        annual = volumes.get(key)
        if annual is None:
            unmatched.append(drug)
            continue
        total += annual / Decimal(working_days)
    return total, unmatched


def contexts_in(result: Combined) -> list[Context]:
    """Every distinct lookup context the combined tab asks for, in order."""
    index = {name: position for position, name in enumerate(result.columns)}
    if any(column not in index for column in _KEY_FIELDS):
        missing = [column for column in _KEY_FIELDS if column not in index]
        raise MatrixError(
            "E-MTX-030",
            f"The combined tab has no {', '.join(missing)} column.",
            remediation="§7.2's cache key is built from these five columns; without "
            "them a lookup cannot be keyed or reused.",
        )
    seen: dict[str, Context] = {}
    for row in result.combined_rows:
        context = Context(
            category=_cell(row, index, "Equipment Category"),
            operation=_cell(row, index, "Manufacturing Operation"),
            function=_cell(row, index, "Equipment Function"),
            dosage_form=_cell(row, index, "Dosage Form"),
            option=_cell(row, index, "Option (1/2/3)"),
        )
        seen.setdefault(context.key, context)
    return list(seen.values())


def missing_contexts(result: Combined, cache: VendorCache) -> list[Context]:
    """Contexts the cache cannot answer -- named, never quietly defaulted."""
    return [
        context
        for context in contexts_in(result)
        if not all(cache.ranked(context, choice) for choice in CHOICES)
    ]


def build_vendor_list(
    result: Combined,
    cache: VendorCache,
    *,
    config: ResolvedConfig,
    oee: Decimal = DEFAULT_OEE,
    working_days: int = DEFAULT_WORKING_DAYS,
    operating_hours: int = DEFAULT_OPERATING_HOURS,
) -> tuple[list[dict[str, object]], list[str]]:
    """§5 to §9 -- two records per combined row, and every flag they raised.

    Both records of a pair copy the same seven fields and differ only in the
    sourced model, the choice number, and the count -- which differs precisely
    because the two models run at different rates. Nothing is silently
    fabricated: a context the cache cannot answer writes the calculated fields,
    leaves the sourced ones blank and says so in Notes (§7.5).
    """
    index = {name: position for position, name in enumerate(result.columns)}
    volumes = _volumes(result)
    rows: list[dict[str, object]] = []
    flags: list[str] = []

    for row in result.combined_rows:
        context = Context(
            category=_cell(row, index, "Equipment Category"),
            operation=_cell(row, index, "Manufacturing Operation"),
            function=_cell(row, index, "Equipment Function"),
            dosage_form=_cell(row, index, "Dosage Form"),
            option=_cell(row, index, "Option (1/2/3)"),
        )
        demand, unmatched = demand_for(row, index, volumes, working_days=working_days)
        flags.extend(
            f"No annual production found for {drug!r} at {context.operation!r}; "
            "it contributed nothing to the demand this machine is sized against."
            for drug in unmatched
        )
        for choice in CHOICES:
            model = cache.ranked(context, choice)
            sizing = units_required(
                demand, model, config=config, oee=oee, operating_hours=operating_hours
            )
            if model is None:
                flags.append(f"{LOOKUP_FAILED}: no cached model for {context.key}.")
            elif sizing.unit_mismatch:
                flags.append(
                    f"{context.operation!r} choice {choice} is rated in "
                    f"{sizing.unit_mismatch!r}, which is not what the demand is counted "
                    "in (§8.5). Its count is unresolved rather than divided across "
                    "units."
                )
            elif sizing.units == 0:
                flags.append(
                    f"{context.operation!r} choice {choice} is rate-limited but states no "
                    "throughput, so its count is unresolved rather than guessed at."
                )
            rows.append(
                _record(row, index, context, model=model, sizing=sizing, choice=choice)
            )
    return rows, flags


def _record(
    row: tuple[object, ...],
    index: dict[str, int],
    context: Context,
    *,
    model: VendorModel | None,
    sizing: Sizing,
    choice: int,
) -> dict[str, object]:
    """One output record: §4.3's columns a to r, then Notes, then our own.

    A row here is a machine rather than a drug, which is why the drug columns
    are absent: the same machine serving three products is one row, and §4.3
    reads the drug names off the matrix to size it rather than emitting them.
    """
    return {
        "Sequence Number": _cell(row, index, "Process Sequence Number"),
        "Option": _cell(row, index, "Option (1/2/3)"),
        "Choice": choice,
        "Manufacturing Process Name": context.operation,
        "Equipment Model Name": model.model if model else "",
        "Equipment Manufacturer": model.manufacturer if model else "",
        "Equipment Cost (INR)": model.cost_inr if model else "",
        "Equipment Cost Range (INR)": _cost_range(model),
        "Cost Basis": model.cost_basis if model else "",
        "Market Rating": float(model.market_rating) if model else "",
        "Equipment Capacity": model.capacity_display if model else "",
        "Number of Equipment Required": sizing.units if sizing.units else "",
        "Equipment Category": context.category,
        "Equipment Function": context.function,
        "Equipment Length (m)": _dimension(model, "length_m"),
        "Equipment Width (m)": _dimension(model, "width_m"),
        "Equipment Height (m)": _dimension(model, "height_m"),
        "Dimension Source": _dimension_source(model),
        "Source Model/Reference": model.source_model_reference if model else "",
        "Service Clearance": model.service_clearance if model else "",
        "Notes": _notes(model),
        "Rate Limited": _rate_limited(model),
        "Rated Throughput (per hour)": _throughput(model),
        "Throughput Unit": model.throughput_unit if model and model.throughput_unit else "",
        "Production Units (per hour)": _converted(model),
        LINE_ID_HEADER: _cell(row, index, LINE_ID_HEADER),
    }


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


def write_vendor_list(rows: list[dict[str, object]], path: Path) -> Path:
    """Write the vendor list, one worksheet, §4.3's columns in order.

    Notes sits inside :data:`COLUMNS` now rather than being appended here --
    §4.3 puts it after r, before the typed fields this package adds, and
    appending it a second time gave the sheet two columns of that name.
    """
    sheet = Sheet(
        title="Vendor List",
        columns=COLUMNS,
        rows=[[row.get(column, "") for column in COLUMNS] for row in rows],
        hidden=(LINE_ID_HEADER,),
    )
    path.write_bytes(serialize_workbook(workbook_of((sheet,))))
    return path


def cache_template(contexts: list[Context]) -> str:
    """A fillable skeleton naming every context, in §7.3's shape.

    Emitted rather than an empty file so whoever fills it -- a person, a
    session, an API -- answers exactly the questions the run asks, in the key
    the run will look them up by. The alternative is a filler inventing keys
    and a generator finding none of them, with nothing to say why.
    """
    skeleton: dict[str, dict[str, Any]] = {
        context.key: {
            "source": "unfilled",
            "fetched": None,
            "asked": {
                "equipment_category": context.category,
                "manufacturing_operation": context.operation,
                "equipment_function": context.function,
                "dosage_form": context.dosage_form,
                "option_tier": context.option,
            },
            "models": [],
        }
        for context in contexts
    }
    return json.dumps(skeleton, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def demands_for(
    result: Combined, *, working_days: int = DEFAULT_WORKING_DAYS
) -> dict[str, Decimal]:
    """The same figure :func:`scales_for` puts into words, as a number.

    Two forms of one fact, because two readers need it differently: the prompt
    reads a sentence and the scale gate does arithmetic. Derived here rather
    than parsed back out of the sentence -- this package has been bitten four
    times by recovering numbers from prose written for a human, and a test now
    greps to keep it from happening again.
    """
    return _largest_demand(result, working_days=working_days)


def _largest_demand(
    result: Combined, *, working_days: int
) -> dict[str, Decimal]:
    """The busiest daily volume each context has to carry.

    The largest rather than the sum: a context met by several rows is one
    machine serving all of them, and equipment has to carry the busiest line it
    serves rather than the total of lines it might.
    """
    index = {name: position for position, name in enumerate(result.columns)}
    volumes = _volumes(result)
    largest: dict[str, Decimal] = {}
    for row in result.combined_rows:
        context = Context(
            category=_cell(row, index, "Equipment Category"),
            operation=_cell(row, index, "Manufacturing Operation"),
            function=_cell(row, index, "Equipment Function"),
            dosage_form=_cell(row, index, "Dosage Form"),
            option=_cell(row, index, "Option (1/2/3)"),
        )
        demand, _ = demand_for(row, index, volumes, working_days=working_days)
        largest[context.key] = max(largest.get(context.key, Decimal(0)), demand)
    return largest


def scales_for(result: Combined, *, working_days: int = DEFAULT_WORKING_DAYS) -> dict[str, str]:
    """One scale sentence per context, for the lookup prompt.

    Derived from the same demand `build_vendor_list` sizes against, so the
    question asked and the arithmetic applied to the answer cannot disagree
    about how big the plant is. A context met by several rows takes the largest,
    because equipment has to carry the busiest line it serves.
    """
    largest = _largest_demand(result, working_days=working_days)
    return {
        key: (
            f"commercial line, about {int(demand):,} units per day "
            f"({int(demand * working_days):,} per year)"
            if demand
            else "not stated"
        )
        for key, demand in largest.items()
    }
