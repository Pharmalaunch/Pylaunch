"""What the two Step 4 deliverables read: options consolidated, products resolved.

One model over the two inputs, built once per run. The Consolidated Options
Report reads all three tiers of it; the SOP set reads one and says which on its
title page.

**Consolidation is the §0.2 grouping, reused.** An equipment line is a signature
-- one machine at one capacity -- with every drug that uses it attached, found in
a single pass. The Options Report's "Products Served" column and Part III's
changeover table are two views of the same graph, which is why they cannot
disagree about who shares what.

**The rate is read, not parsed.** The vendor cache records a throughput as three
typed fields -- rate-limited or not, a number, and a unit -- and they now travel
in the Vendor List as columns. Nothing here reads the capacity display, which is
prose for a human. Three attempts to recover the rate from that prose each
produced a number that looked like an answer, and none of them was a parsing bug
that better parsing would have fixed: the value was known one stage upstream and
was being discarded. A unit that does not count what the demand counts is Step 3
§8.5's mismatch, flagged rather than divided by.

**Quantity comes from the Vendor List, and it is per choice.** The matrix's own
"Number of Equipment Required" is Step 1's placeholder, written before any model
was known; Stage 5's §8 formula then divides the real demand by the real rated
hour and supersedes it. Reading the placeholder understated a stoppering line at
one unit where the sizing had bought two -- which understates the CAPEX, the
footprint and the headcount together, and reported the line at 174% of a
capacity it was never asked to have. It is per choice because the two ranked
models have different rated hours, so they need different counts to meet the
same demand.

**Within one choice, the count is the largest stated and not the sum.** Stage 5
summed the daily demand of every drug on a machine before dividing by its rate,
so the count on each row is already the count for the group. Adding them sizes
the plant against the same demand twice -- the defect that put an extra 1.1 bn
rupees into the planning package's equipment line before the Vendor List's own
total contradicted it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.model.throughput import is_comparable
from pharma_layout.text import parse_quantity
from pharma_layout.tiers.maco import MacoResult, build_maco
from pharma_layout.tiers.sharing import Cluster, build_clusters
from pharma_layout.tiers.source import Row, Source, VendorRow

__all__ = [
    "Line",
    "OptionPlan",
    "Product",
    "TierModel",
    "build_tier_model",
]

_ZERO: Final = Decimal(0)
_HUNDRED: Final = Decimal(100)
#: Section letters run A, B, C... and then AA, AB for a matrix past 26 drugs.
_ALPHABET: Final = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def section_letter(index: int) -> str:
    """The Section letter for the nth drug, in order of first appearance."""
    if index < len(_ALPHABET):
        return _ALPHABET[index]
    first, second = divmod(index - len(_ALPHABET), len(_ALPHABET))
    return _ALPHABET[first] + _ALPHABET[second]


@dataclass(frozen=True, slots=True)
class Product:
    """One drug, its Section, and the volumes the plant is sized against."""

    section: str
    name: str
    ingredient: str
    strength: str
    dosage_form: str
    annual: Decimal | None
    monthly: Decimal | None
    daily: Decimal | None
    batch_size: Decimal | None

    @property
    def batches_per_year(self) -> Decimal | None:
        """How many batches a year the recommended size implies."""
        if self.annual is None or self.batch_size is None or self.batch_size <= 0:
            return None
        return self.annual / self.batch_size


@dataclass(frozen=True, slots=True)
class Line:
    """One consolidated equipment line: a machine, and everyone who uses it."""

    cluster: Cluster
    operation: str
    category: str
    name: str
    capacity: str
    #: Step 1's placeholder count, kept only so the two can be compared. Nothing
    #: reads it for a figure; :meth:`qty_for` is the sized answer.
    matrix_qty: int
    automation: str
    primary_choice: str
    rows: tuple[Row, ...]
    choices: tuple[tuple[str, VendorRow | None], ...]
    footprint_each_m2: Decimal
    utilisation: tuple[tuple[str, Decimal | None], ...]

    @property
    def drugs(self) -> tuple[str, ...]:
        return self.cluster.drugs

    def vendor(self, choice: str) -> VendorRow | None:
        return next((v for c, v in self.choices if c == choice), None)

    def qty_for(self, choice: str) -> int:
        """Stage 5's sized count for this choice, or the matrix's if it has none."""
        vendor = self.vendor(choice)
        return vendor.qty if vendor is not None and vendor.qty > 0 else self.matrix_qty

    @property
    def qty(self) -> int:
        return self.qty_for(self.primary_choice)

    @property
    def footprint_m2(self) -> Decimal:
        return self.footprint_each_m2 * Decimal(self.qty)

    @property
    def utilisation_percent(self) -> Decimal | None:
        return self.utilisation_for(self.primary_choice)

    def utilisation_for(self, choice: str) -> Decimal | None:
        return next((v for c, v in self.utilisation if c == choice), None)

    def cost(self, choice: str) -> Decimal | None:
        vendor = self.vendor(choice)
        if vendor is None or vendor.cost is None:
            return None
        return vendor.cost * Decimal(self.qty_for(choice))

    def products_served(self, limit: int) -> str:
        """§0.10 -- names up to the limit, a count and a pointer beyond it."""
        if len(self.drugs) <= limit:
            return "; ".join(self.drugs)
        return f"{len(self.drugs)} products — see the Drug Utilization Index"


@dataclass(frozen=True, slots=True)
class OptionPlan:
    """One option tier, consolidated: its lines, its clusters, its figures."""

    option: str
    rows: tuple[Row, ...]
    lines: tuple[Line, ...]
    clusters: tuple[Cluster, ...]
    maco: tuple[MacoResult, ...]
    config: ResolvedConfig

    # ---------------------------------------------------------- §1.3 criteria

    @property
    def tier_label(self) -> str:
        """The vendor tier, from the option's own name: "1 - Premium" -> Premium."""
        _, _, label = self.option.partition("-")
        return label.strip() or self.option

    @property
    def automation_levels(self) -> tuple[str, ...]:
        """Every automation tier present, most-used first.

        Tiers are labelled by *cost*, not by automation -- Step 1 §7 ranks the
        three options cheapest-first and lets a mix land in more than one -- so
        two options can hold the same set of tiers and differ entirely in how
        much of each. A bare set said "Manual; Semi-Automated" for both the
        Budget and the Lowest-cost option and distinguished nothing.
        """
        counts: dict[str, int] = {}
        for line in self.lines:
            if line.automation:
                counts[line.automation] = counts.get(line.automation, 0) + 1
        return tuple(
            f"{level} ({counts[level]} line(s))"
            for level in sorted(counts, key=lambda name: (-counts[name], name))
        )

    @property
    def units(self) -> int:
        """Physical machines, after consolidation."""
        return sum(line.qty for line in self.lines)

    @property
    def lyophilizer_bays(self) -> int:
        words = [str(w).casefold() for w in self.config.seq("sop.lyophilizer_keywords")]
        return sum(
            line.qty
            for line in self.lines
            if any(word in f"{line.name} {line.category}".casefold() for word in words)
        )

    @property
    def footprint_m2(self) -> Decimal:
        """Machine footprint grossed up by the partition and technical allowances.

        The same two fractions the area programme applies, so this figure and
        the planning package's are the same quantity computed the same way --
        smaller, because it counts machines rather than rooms, and the report
        says so rather than letting a reader read it as a building area.
        """
        bare = sum((line.footprint_m2 for line in self.lines), _ZERO)
        wall = self.config.decimal("programme.wall_partition_fraction")
        technical = self.config.decimal("programme.technical_space_fraction")
        return bare * (Decimal(1) + wall + technical)

    @property
    def headcount(self) -> Decimal:
        table = self.config.mapping("sop.operators_per_machine")
        default = self.config.decimal("sop.operators_default")
        total = _ZERO
        for line in self.lines:
            factor = table.get(line.automation)
            per = default if factor is None else Decimal(str(factor))
            total += per * Decimal(line.qty)
        return total

    @property
    def bottleneck(self) -> tuple[Line | None, Decimal | None]:
        """The busiest rate-limited machine, and how hard it is driven."""
        rated = [line for line in self.lines if line.utilisation_percent is not None]
        if not rated:
            return (None, None)
        worst = max(rated, key=lambda line: (line.utilisation_percent or _ZERO, line.name))
        return (worst, worst.utilisation_percent)

    def capex(self, choice: str) -> Decimal:
        return sum(
            (cost for line in self.lines if (cost := line.cost(choice)) is not None), _ZERO
        )

    def unpriced(self, choice: str) -> tuple[Line, ...]:
        return tuple(line for line in self.lines if line.cost(choice) is None)

    @property
    def compliance_floor(self) -> str:
        levels = " ".join(self.automation_levels).casefold()
        if "fully automated" in levels:
            key = "automated"
        elif "manual" in levels and "plc" not in levels:
            key = "manual"
        else:
            key = "assisted"
        return self.config.text(f"sop.compliance_floor.{key}")


@dataclass(frozen=True, slots=True)
class TierModel:
    """Both deliverables' single source."""

    source: Source
    config: ResolvedConfig
    products: tuple[Product, ...]
    plans: tuple[OptionPlan, ...]
    working_days: int
    operating_hours: int
    oee: Decimal
    _sections: dict[str, str] = field(
        default_factory=dict, compare=False, repr=False, hash=False
    )

    def plan_for(self, option: str) -> OptionPlan:
        wanted = option.strip().casefold()
        match = next((p for p in self.plans if p.option.strip().casefold() == wanted), None)
        if match is None:
            raise KeyError(option)
        return match

    @property
    def sections(self) -> Mapping[str, str]:
        """Drug name to Section letter."""
        if not self._sections:
            self._sections.update({p.name: p.section for p in self.products})
        return self._sections

    def product(self, name: str) -> Product:
        return next(p for p in self.products if p.name == name)

    def verdict_for(self, plan: OptionPlan, choice: str) -> str:
        """§1.3's overall verdict, ranked on computed cost rather than on a name.

        Step 1 §7 allows an option to price out of order -- enough manual units
        can cost more than the automated line they undercut -- and when that
        happens the label stands. So the verdict follows the CAPEX this run
        actually produced, and an option named Premium that prices cheapest gets
        the cheapest tier's verdict.
        """
        ranked = sorted(self.plans, key=lambda p: (p.capex(choice), p.option), reverse=True)
        position = ranked.index(plan)
        if position == 0:
            key = "highest"
        elif position == len(ranked) - 1:
            key = "lowest"
        else:
            key = "middle"
        return self.config.text(f"sop.verdicts.{key}")


def build_tier_model(
    source: Source,
    config: ResolvedConfig,
    *,
    working_days: int,
    operating_hours: int,
    oee: Decimal,
) -> TierModel:
    """Consolidate every option tier once, and resolve every product."""
    products = tuple(
        _product(name, index, source) for index, name in enumerate(source.drugs)
    )
    sections = {p.name: p.section for p in products}
    plans = tuple(
        _option_plan(source, config, option, sections,
                     operating_hours=operating_hours, oee=oee)
        for option in source.options
    )
    return TierModel(
        source=source,
        config=config,
        products=products,
        plans=plans,
        working_days=working_days,
        operating_hours=operating_hours,
        oee=oee,
    )


def _product(name: str, index: int, source: Source) -> Product:
    rows = [row for row in source.rows if row.drug == name]
    stated = next((r for r in rows if r.annual.strip()), rows[0])
    return Product(
        section=section_letter(index),
        name=name,
        ingredient=stated.ingredient,
        strength=stated.strength,
        dosage_form=stated.dosage_form,
        annual=parse_quantity(stated.annual),
        monthly=parse_quantity(stated.monthly),
        daily=parse_quantity(stated.daily),
        batch_size=parse_quantity(stated.batch_size),
    )


def _option_plan(
    source: Source,
    config: ResolvedConfig,
    option: str,
    sections: Mapping[str, str],
    *,
    operating_hours: int,
    oee: Decimal,
) -> OptionPlan:
    clusters = build_clusters(source, option, dict(sections))
    rows = source.for_option(option)
    by_signature: dict[tuple[str, str], list[Row]] = {}
    for row in rows:
        if row.equipment_name.strip():
            by_signature.setdefault(row.signature, []).append(row)

    choices = source.choices() or ("1",)
    lines = tuple(
        _line(cluster, by_signature.get(_key(cluster), []), source, config, choices,
              operating_hours=operating_hours, oee=oee)
        for cluster in clusters
    )
    return OptionPlan(
        option=option,
        rows=rows,
        lines=lines,
        clusters=clusters,
        maco=build_maco(source, option, clusters),
        config=config,
    )


def _key(cluster: Cluster) -> tuple[str, str]:
    return (cluster.equipment_name.strip().casefold(), cluster.capacity.strip().casefold())


def _line(
    cluster: Cluster,
    rows: Sequence[Row],
    source: Source,
    config: ResolvedConfig,
    choices: Sequence[str],
    *,
    operating_hours: int,
    oee: Decimal,
) -> Line:
    first = rows[0]
    matrix_qty = max((row.qty for row in rows), default=1)
    vendor_choices = tuple((choice, source.vendor_for(first, choice)) for choice in choices)
    primary = choices[0]

    def sized(choice: str) -> int:
        vendor = next((v for c, v in vendor_choices if c == choice), None)
        return vendor.qty if vendor is not None and vendor.qty > 0 else matrix_qty

    return Line(
        cluster=cluster,
        operation=first.operation,
        category=first.equipment_category,
        name=first.equipment_name,
        capacity=first.equipment_capacity,
        matrix_qty=matrix_qty,
        automation=first.automation,
        primary_choice=primary,
        rows=tuple(rows),
        choices=vendor_choices,
        footprint_each_m2=_footprint(first.equipment_category, config),
        utilisation=tuple(
            (
                choice,
                _utilisation(
                    rows,
                    vendor_choices,
                    config=config,
                    operating_hours=operating_hours,
                    oee=oee,
                    qty=sized(choice),
                    choice=choice,
                ),
            )
            for choice in choices
        ),
    )


def _footprint(category: str, config: ResolvedConfig) -> Decimal:
    """The machine's floor area, from the packaged table the rooms are sized from."""
    table = config.mapping("dimensions.equipment_footprint")
    dims = table.get(category.strip().casefold())
    if dims is None:
        dims = config.seq("dimensions.equipment_footprint_fallback")
    length, width = (Decimal(str(value)) for value in tuple(dims)[:2])
    return length * width


def _utilisation(
    rows: Sequence[Row],
    choices: Sequence[tuple[str, VendorRow | None]],
    *,
    config: ResolvedConfig,
    operating_hours: int,
    oee: Decimal,
    qty: int,
    choice: str,
) -> Decimal | None:
    """How hard the line is driven, as a percentage of what it can make.

    Combined daily demand across every drug on the machine, over the output of
    ``qty`` units across the operating day at the run's OEE. Three things have to
    hold, and all three are read rather than inferred: the lookup has to say the
    machine is production-rate-limited, its stated unit has to count what the
    demand counts, and the demand has to be stated. Any of them missing returns
    ``None``, and the comparison table says "not derivable" rather than printing
    a percentage of an unknown.
    """
    vendor = next((v for c, v in choices if c == choice), None)
    rated = (
        vendor.rated_throughput
        if vendor is not None
        and vendor.is_rate_limited
        and is_comparable(vendor.throughput_unit, config)
        else None
    )
    demand = sum(
        (value for row in rows if (value := parse_quantity(row.daily)) is not None), _ZERO
    )
    if rated is None or rated <= 0 or demand <= 0 or qty <= 0:
        return None
    capacity = rated * Decimal(operating_hours) * oee * Decimal(qty)
    if capacity <= 0:
        return None
    return demand / capacity * _HUNDRED
