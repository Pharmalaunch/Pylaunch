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
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import MatrixError
from pharma_layout.matrix.combine import DELIMITER, Combined
from pharma_layout.model.lineid import LINE_ID_HEADER
from pharma_layout.report.xlsx import Sheet, serialize_workbook, workbook_of

# `Context`, `VendorModel`, `VendorCache`, `Sizing`, `units_required`,
# `cache_key`, the three planning defaults, `LOOKUP_FAILED` and the seven
# model-field cell formatters live in `vendor.model` and are re-exported (or,
# for the formatters, just imported for local use) here. The move was forced
# by the 500-line rule -- this file was 832 -- and the re-export is so the
# eleven modules importing these names from here do not all have to move for
# a reason that is about this file's length.
from pharma_layout.vendor.model import (
    DEFAULT_OEE,
    DEFAULT_OPERATING_HOURS,
    DEFAULT_WORKING_DAYS,
    LOOKUP_FAILED,
    Context,
    Sizing,
    VendorCache,
    VendorModel,
    _converted,
    _cost_range,
    _dimension,
    _dimension_source,
    _notes,
    _rate_limited,
    _throughput,
    cache_key,
    units_required,
)

__all__ = [
    "COLUMNS",
    "DEFAULT_OEE",
    "DEFAULT_OPERATING_HOURS",
    "DEFAULT_WORKING_DAYS",
    "LOOKUP_FAILED",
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

#: The columns §7.2's cache key is built from.
_KEY_FIELDS: Final = (
    "Equipment Category",
    "Manufacturing Operation",
    "Equipment Function",
    "Dosage Form",
    "Option (1/2/3)",
)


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
