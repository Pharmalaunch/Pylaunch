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
rooms and the same drawing, run after run. A cache key the cache does not hold
is reported by name rather than guessed at.

**Two cache keys live in this module.** `legacy_keys_in`/`_legacy_key` fold
the same five drug-level fields the superseded `Context`/`cache_key` always
did, for `build_vendor_list` and `vendor.overlay`, which still read a
`Combined` row. `demands_for`, `scales_for` and `missing_contexts` read §6's
Research Cluster instead (`vendor.clusters`), which is what the live Vendor
Options path keys `VendorCache` on -- see `options.cluster_for`.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import MatrixError
from pharma_layout.matrix.combine import DELIMITER, Combined
from pharma_layout.model.lineid import LINE_ID_HEADER
from pharma_layout.report.xlsx import Sheet, serialize_workbook, workbook_of
from pharma_layout.vendor.clusters import Cluster, cluster_of, clusters_in
from pharma_layout.vendor.model import (
    DEFAULT_OEE,
    DEFAULT_OPERATING_HOURS,
    DEFAULT_WORKING_DAYS,
    LOOKUP_FAILED,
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
    units_required,
)

# `VendorModel`, `VendorCache`, `Sizing`, `units_required`, the three planning
# defaults, `LOOKUP_FAILED` and the seven model-field cell formatters live in
# `vendor.model` and are re-exported (or, for the formatters, just imported for
# local use) here. The move was forced by the 500-line rule -- this file was
# 832 -- and the re-export is so the modules importing these names from here do
# not all have to move for a reason that is about this file's length.

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import PlantSource, Requirement

__all__ = [
    "COLUMNS",
    "DEFAULT_OEE",
    "DEFAULT_OPERATING_HOURS",
    "DEFAULT_WORKING_DAYS",
    "LOOKUP_FAILED",
    "SPEC_COLUMNS",
    "Sizing",
    "VendorCache",
    "VendorModel",
    "build_vendor_list",
    "cache_template",
    "demands_for",
    "legacy_keys_in",
    "missing_contexts",
    "scales_for",
    "units_required",
]

#: The *research* target for Options 1 and 2: how many ranked models a cluster is
#: asked for. **Not the emitted count** -- §13 makes two a ceiling conditioned on
#: verification, and `options.choices_for` decides how many Choices a row
#: actually states.
#:
#: Option 3's target is `option3.DEPTH`, which is three: §2A asks that tier to
#: "retain up to three distinct reputable-OEM candidates". `option3.slots_for`
#: is what reconciles the two, and `missing_contexts` reports an Option 3
#: cluster answered only to two as still incomplete -- which is true, and is
#: what a `--fill` needs to know.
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
    # station's "0.01 mg readability" became a throughput, a skid rated in
    # litres qualified on the word "vials" from the far end of its own
    # sentence, and a palletizer's cases per hour was divided into a demand
    # counted in vials -- three different wrong parses of a number this file
    # could just have carried.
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

#: The columns the pre-cluster cache key is built from -- what
#: `legacy_keys_in`/`_legacy_key` still fold for `build_vendor_list` and
#: `vendor.overlay`.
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


def _legacy_key(row: tuple[object, ...], index: dict[str, int]) -> str:
    """The pre-cluster cache key one combined row keys under.

    Reproduces the fold the superseded `cache_key` performed over five
    drug-level fields, one of which is Dosage Form -- so `build_vendor_list`
    and `vendor.overlay`, which still read a `Combined` row rather than a plant
    `Requirement`, keep reading exactly the cache entries they always have.
    They cannot compute §6's cluster instead: its seven axes reach Tab 1
    through `matrix.plant.plant_register`, not through the combined tab.
    """
    parts = tuple(_cell(row, index, column) for column in _KEY_FIELDS)
    return "|".join(part.split(DELIMITER)[0].strip().casefold() for part in parts)


def legacy_keys_in(result: Combined) -> list[str]:
    """Every distinct pre-cluster key the combined tab asks for, in order.

    What the superseded `contexts_in` returned as `Context` objects, now the
    bare string `VendorCache` is keyed on -- kept for `build_vendor_list` and
    `vendor.overlay`; see `_legacy_key`.
    """
    index = {name: position for position, name in enumerate(result.columns)}
    if any(column not in index for column in _KEY_FIELDS):
        missing = [column for column in _KEY_FIELDS if column not in index]
        raise MatrixError(
            "E-MTX-030",
            f"The combined tab has no {', '.join(missing)} column.",
            remediation="The pre-cluster cache key is built from these five "
            "columns; without them a lookup cannot be keyed or reused.",
        )
    seen: dict[str, None] = {}
    for row in result.combined_rows:
        seen.setdefault(_legacy_key(row, index), None)
    return list(seen)


def missing_contexts(source: PlantSource, cache: VendorCache) -> list[Cluster]:
    """§6 clusters the cache cannot answer -- named, never quietly defaulted.

    Takes the plant register rather than the combined tab: §6's cluster key is
    a Tab 1 fact, and the same one the live Vendor Options path fills and
    reads by (`options.cluster_for`).

    **A carried candidate is not an answer.** Stage C5's migration copies a
    pre-C5 entry forward with `supports_automation` forced to `unknown` and
    `automation_stated` stamped `False`, so §9's gate withholds the row rather
    than passing on a verdict nobody gave. Its plan said `--fill` would then
    "top up only what is flagged" -- and it did not, because the flag was
    written and nothing read it. A rank existed, so the cluster looked answered,
    and the one field that made the entry unusable was the one field no fill
    would re-ask. Reading the flag here is what makes `--fill` able to repair a
    migrated cache instead of `--refresh` replacing it wholesale.

    **§2A's third Option 3 candidate does not make a two-answer cluster
    missing.** §2A's depth rule is a ceiling with its own floor -- "retain up to
    three ... when they add genuine decision value", and "[s]top at fewer
    candidates when evidence is insufficient or the additional candidate adds no
    material value". A cluster holding two *can* be answered, so counting it as
    unanswered would show work outstanding on a complete cache for ever and
    re-ask every Option 3 cluster on every run. `PROMPT` already asks for three
    or four and `reply.parse` accepts up to `SHORTLIST`, so a third arrives on
    its own the next time a cluster is filled, and `option3.slots_for` emits it.
    """
    found: list[Cluster] = []
    for key, members in clusters_in(source).items():
        answered = [cache.ranked(key, choice) for choice in CHOICES]
        if not all(model is not None and model.automation_stated for model in answered):
            found.append(cluster_of(members[0]))
    return found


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
    fabricated: a key the cache cannot answer writes the calculated fields,
    leaves the sourced ones blank and says so in Notes (§7.5).
    """
    index = {name: position for position, name in enumerate(result.columns)}
    volumes = _volumes(result)
    rows: list[dict[str, object]] = []
    flags: list[str] = []

    for row in result.combined_rows:
        key = _legacy_key(row, index)
        operation = _cell(row, index, "Manufacturing Operation")
        demand, unmatched = demand_for(row, index, volumes, working_days=working_days)
        flags.extend(
            f"No annual production found for {drug!r} at {operation!r}; "
            "it contributed nothing to the demand this machine is sized against."
            for drug in unmatched
        )
        for choice in CHOICES:
            model = cache.ranked(key, choice)
            sizing = units_required(
                demand, model, config=config, oee=oee, operating_hours=operating_hours
            )
            if model is None:
                flags.append(f"{LOOKUP_FAILED}: no cached model for {key}.")
            elif sizing.unit_mismatch:
                flags.append(
                    f"{operation!r} choice {choice} is rated in "
                    f"{sizing.unit_mismatch!r}, which is not what the demand is counted "
                    "in (§8.5). Its count is unresolved rather than divided across "
                    "units."
                )
            elif sizing.units == 0:
                flags.append(
                    f"{operation!r} choice {choice} is rate-limited but states no "
                    "throughput, so its count is unresolved rather than guessed at."
                )
            rows.append(_record(row, index, model=model, sizing=sizing, choice=choice))
    return rows, flags


def _record(
    row: tuple[object, ...],
    index: dict[str, int],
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
        "Manufacturing Process Name": _cell(row, index, "Manufacturing Operation"),
        "Equipment Model Name": model.model if model else "",
        "Equipment Manufacturer": model.manufacturer if model else "",
        "Equipment Cost (INR)": model.cost_inr if model else "",
        "Equipment Cost Range (INR)": _cost_range(model),
        "Cost Basis": model.cost_basis if model else "",
        "Market Rating": float(model.market_rating) if model else "",
        "Equipment Capacity": model.capacity_display if model else "",
        "Number of Equipment Required": sizing.units if sizing.units else "",
        "Equipment Category": _cell(row, index, "Equipment Category"),
        "Equipment Function": _cell(row, index, "Equipment Function"),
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


def cache_template(clusters: list[Cluster]) -> str:
    """A fillable skeleton naming every §6 cluster, in §7.3's shape.

    Emitted rather than an empty file so whoever fills it answers exactly the
    questions the run asks, in the key it will look them up by.
    """
    skeleton: dict[str, dict[str, Any]] = {
        cluster.key: {
            "source": "unfilled",
            "fetched": None,
            "asked": {
                "equipment_category": cluster.category,
                "sterile_boundary": cluster.sterile,
                "product_contact": cluster.contact,
                "cleaning": cluster.cleaning,
                "containment": cluster.containment,
                "utilities": cluster.utilities,
                "cleanroom": cluster.cleanroom,
            },
            "models": [],
        }
        for cluster in clusters
    }
    return json.dumps(skeleton, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _requirement_demand(
    source: PlantSource, requirement: Requirement, *, working_days: int
) -> Decimal:
    """§8.1 to §8.3's daily volume for one requirement, its own citations.

    Where `demand_for` sums a combined row's delimited drug members against a
    volumes table, this sums one requirement's cited Source Record IDs
    directly -- already the plant register's own record of a shared machine's
    members, so there is no volumes table to build first.
    """
    at = {name: n for n, name in enumerate(source.source_columns)}
    if "Annual Production" not in at:
        return Decimal(0)
    position = at["Annual Production"]
    total = Decimal(0)
    for sid in requirement.source_record_ids:
        row = source.by_record.get(sid)
        if row is None or position >= len(row) or not row[position]:
            continue
        try:
            total += Decimal(row[position]) / Decimal(working_days)
        except (ArithmeticError, ValueError):
            continue
    return total


def demands_for(
    source: PlantSource, *, working_days: int = DEFAULT_WORKING_DAYS
) -> dict[str, Decimal]:
    """The busiest daily volume each §6 cluster has to carry.

    The largest across a cluster's member requirements, not the sum: a
    Research Cluster can gather requirements that are genuinely different
    machines sharing one compatibility signature, and the shortlist it fills
    has to be plausible against the busiest one, not against an aggregate
    none of them individually faces.
    """
    largest: dict[str, Decimal] = {}
    for key, members in clusters_in(source).items():
        for requirement in members:
            demand = _requirement_demand(source, requirement, working_days=working_days)
            largest[key] = max(largest.get(key, Decimal(0)), demand)
    return largest


def scales_for(
    source: PlantSource, *, working_days: int = DEFAULT_WORKING_DAYS
) -> dict[str, str]:
    """One scale sentence per §6 cluster, for the lookup prompt.

    Derived from the same demand `demands_for` sizes against, so the question
    and the arithmetic applied to its answer cannot disagree.
    """
    largest = demands_for(source, working_days=working_days)
    return {
        key: (
            f"commercial line, about {int(demand):,} units per day "
            f"({int(demand * working_days):,} per year)"
            if demand
            else "not stated"
        )
        for key, demand in largest.items()
    }
