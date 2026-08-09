"""Step 6 §21 -- the determinism contract's fixed lookup tables.

§21 is the reason the planning package is reproducible at all. Every
engineering parameter the input does not state -- an air-change rate, a wall
finish, a utility load, a cost rate, a schedule duration -- comes from one of
these tables, keyed to grade, room role or equipment category. §1.2 puts it as a
prohibition and a requirement in the same sentence: *hardcoding a project-specific
value is prohibited; applying a fixed rule keyed to a role, grade, tag or pattern
is required.*

So this module holds no values. It holds the *readings* of them: which key a room
resolves to, what a rate means once it has been multiplied by something, and how
a range in the published table becomes the single design figure a load
calculation can use. The numbers themselves are in the lookup pack, declared
once and registered in the assumption ledger, where a reviewer can see all of
them together and change one without touching code.

**Keyword tables iterate in declared order, not sorted.** §1.2 requires sorted
iteration wherever order would otherwise be incidental. Here it is not
incidental: a room called *Inspection Airlock* is an inspection room before it is
a corridor, and alphabetical order would say the opposite. The same reading
:meth:`ResolvedConfig.rules` takes -- order is semantic, first match wins -- and
the order is fixed in a file, so nothing about it varies between runs.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any, Final

from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.errors import ReportError
from pharma_layout.model.enums import ZoneClass
from pharma_layout.plan.constants import (
    Air,
    Band,
    ClauseRow,
    Environment,
    Filtration,
    Finishes,
    HvacItem,
    HvacOption,
    Lighting,
    Phase,
    Risk,
    RosterRow,
    Staffing,
    UtilityColumn,
)

__all__ = ["PlanningTables"]

#: The §21b and §21c classes a room falls back to when no keyword matches. Named
#: here rather than passed in, because a fallback chosen per call site is a
#: fallback that can differ between two documents describing the same room.
_DEFAULT_ENVIRONMENT: Final = "unclassified"
_CLASSIFIED_ENVIRONMENT: Final = "classified"
_DEFAULT_LIGHTING: Final = "process"


def _decimal(value: object, path: str) -> Decimal:
    """A packed number as :class:`~decimal.Decimal`.

    The pack is parsed with ``parse_float=Decimal``, so a float here means the
    value reached this module by some other route -- and a float in a cost
    build-up or an air volume is the reproducibility hole the whole Decimal
    discipline exists to close.
    """
    if isinstance(value, bool) or not isinstance(value, int | Decimal):
        raise ReportError(
            "E-RPT-010",
            f"`{path}` should be a number, got {type(value).__name__}.",
            remediation=f"Set `{path}` to a JSON number in the lookup pack.",
            context={"path": path, "value": str(value)},
        )
    return Decimal(value) if isinstance(value, int) else value


class PlanningTables:
    """§21, read once from the pack and answered by key.

    Constructed per run rather than per module: twelve documents asking the same
    table twelve times must get twelve identical answers, and the cheapest way
    to guarantee that is for there to be one table.
    """

    def __init__(self, config: ResolvedConfig) -> None:
        self._config = config
        self._air = config.mapping("planning.air")
        self._environment = config.mapping("planning.environment")
        self._environment_keywords = config.mapping("planning.environment_keywords")
        self._lighting = config.mapping("planning.lighting")
        self._lighting_keywords = config.mapping("planning.lighting_keywords")
        self._finishes = config.mapping("planning.finishes")
        self._filtration = config.mapping("planning.filtration")
        self._utility_factors = config.mapping("planning.utility_factors")
        self._utility_keywords = config.mapping("planning.utility_factor_keywords")
        self._utility_labels = config.mapping("planning.utility_factor_labels")
        self._clause_map = config.mapping("planning.clause_map")
        self._occupancy = config.mapping("planning.occupancy")
        self._cost = config.mapping("planning.cost")

    # ------------------------------------------------------------- §0, §1.1

    @property
    def disclaimer(self) -> str:
        return self._config.text("planning.disclaimer")

    @property
    def scope_statement(self) -> str:
        return self._config.text("planning.scope_statement")

    @property
    def standards(self) -> tuple[str, ...]:
        return tuple(str(item) for item in self._config.seq("planning.standards"))

    # ------------------------------------------------------------------ §21a

    def air(self, zone_class: ZoneClass) -> Air:
        row = self._row(self._air, zone_class.name, "planning.air")
        return Air(
            airflow=str(row["airflow"]),
            design_ach=int(_decimal(row["design_ach"], "planning.air.design_ach")),
            ach_basis=str(row["ach_basis"]),
            recovery_minutes=int(
                _decimal(row["recovery_minutes"], "planning.air.recovery_minutes")
            ),
        )

    @property
    def grade_a_velocity(self) -> Decimal:
        return self._config.decimal("planning.grade_a_velocity_mps")

    # ------------------------------------------------------------------ §21b

    def environment_class(self, room_name: str, zone_class: ZoneClass) -> str:
        """Which §21b row a room takes.

        Name first, then grade. A cold room is a cold room whether or not it is
        classified, and a dispensing booth's humidity band is what makes it a
        dispensing booth -- both are stated by the room's own name, which is the
        more specific fact. Only when the name says nothing does the grade
        decide.
        """
        matched = _first_keyword_match(room_name, self._environment_keywords)
        if matched is not None:
            return matched
        return _CLASSIFIED_ENVIRONMENT if zone_class.is_classified else _DEFAULT_ENVIRONMENT

    def environment(self, key: str) -> Environment:
        row = self._row(self._environment, key, "planning.environment")
        return Environment(
            stated_temperature=str(row["temperature"]),
            design_temperature_c=_decimal(
                row["design_temperature_c"], "planning.environment.design_temperature_c"
            ),
            stated_humidity=str(row["humidity"]),
            design_humidity_pct=_decimal(
                row["design_humidity_pct"], "planning.environment.design_humidity_pct"
            ),
        )

    # ------------------------------------------------------------------ §21c

    def lighting(self, room_name: str) -> Lighting:
        key = _first_keyword_match(room_name, self._lighting_keywords) or _DEFAULT_LIGHTING
        row = self._row(self._lighting, key, "planning.lighting")
        return Lighting(
            design_lux=int(_decimal(row["design_lux"], "planning.lighting.design_lux")),
            stated=str(row["stated"]),
        )

    # ------------------------------------------------------------ §21d, §21e

    def finishes(self, zone_class: ZoneClass) -> Finishes:
        row = self._row(self._finishes, zone_class.name, "planning.finishes")
        return Finishes(
            floor=str(row["floor"]), walls=str(row["walls"]), ceiling=str(row["ceiling"])
        )

    def filtration(self, zone_class: ZoneClass) -> Filtration:
        row = self._row(self._filtration, zone_class.name, "planning.filtration")
        return Filtration(terminal=str(row["terminal"]), prefilter=str(row["prefilter"]))

    # ------------------------------------------------------------------ §21f

    def cascade(self, key: str) -> str:
        return self._config.text(f"planning.cascade.{key}")

    def cascade_pa(self, *, containment: bool) -> Decimal:
        """The design differential across one boundary, signed by direction."""
        path = "containment_design_pa" if containment else "design_pa"
        return self._config.decimal(f"planning.cascade.{path}")

    def cascade_range(self, *, containment: bool) -> tuple[Decimal, Decimal]:
        prefix = "containment_" if containment else ""
        return (
            self._config.decimal(f"planning.cascade.{prefix}minimum_pa"),
            self._config.decimal(f"planning.cascade.{prefix}maximum_pa"),
        )

    # ------------------------------------------------------------------ §21g

    @property
    def utility_columns(self) -> tuple[UtilityColumn, ...]:
        return tuple(
            UtilityColumn(id=str(item["id"]), label=str(item["label"]), unit=str(item["unit"]))
            for item in self._config.seq("planning.utility_columns")
        )

    def utility_class(self, *text: str | None) -> str:
        """The §21g row an equipment record takes.

        Every scrap of text the record offers is searched, category first,
        because the table is keyed by category class and a matrix that spells a
        category loosely often names the machine precisely.
        """
        for candidate in text:
            matched = _first_keyword_match(candidate or "", self._utility_keywords)
            if matched is not None:
                return matched
        return self._config.text("planning.utility_default_class")

    def utility_label(self, utility_class: str) -> str:
        return str(self._row(self._utility_labels, utility_class, "planning.utility_factor_labels"))

    def utility_factor(self, utility_class: str, column_id: str) -> Decimal:
        """One per-machine load, or zero where the class draws none.

        Zero rather than absent: §21g leaves a cell blank where the class does
        not use that utility, and a blank that read as "unknown" would put a gap
        into a column that sums.
        """
        row = self._row(self._utility_factors, utility_class, "planning.utility_factors")
        if column_id not in row:
            return Decimal(0)
        return _decimal(row[column_id], f"planning.utility_factors.{utility_class}.{column_id}")

    @property
    def diversity(self) -> Decimal:
        return self._config.decimal("planning.utility_diversity")

    @property
    def room_height(self) -> Decimal:
        return self._config.decimal("planning.room_height_m")

    @property
    def cooling_per_sqm(self) -> Decimal:
        return self._config.decimal("planning.hvac_cooling_kw_per_sqm")

    @property
    def chilled_per_cooling(self) -> Decimal:
        return self._config.decimal("planning.chilled_water_kw_per_cooling_kw")

    @property
    def exhaust_fraction(self) -> Decimal:
        return self._config.decimal("planning.exhaust_fraction_of_supply")

    def capacity_band(self, utilisation_percent: Decimal | None) -> Band:
        """§21g's band for a machine driven to this fraction of its rating.

        ``None`` -- no rated throughput in the Vendor List -- takes the nominal
        band, because the factor is already the figure for a machine doing its
        job and scaling it without evidence would be inventing one.
        """
        bands = self._config.seq("planning.capacity_bands")
        for item in bands:
            ceiling = item["upto_percent"]
            if utilisation_percent is None:
                if ceiling is not None and _decimal(ceiling, "upto_percent") == Decimal(100):
                    return _band(item)
                continue
            if ceiling is None or utilisation_percent <= _decimal(ceiling, "upto_percent"):
                return _band(item)
        return _band(bands[-1])

    # ------------------------------------------------------------------ §21h

    def building_rate(self, zone_class: ZoneClass) -> Decimal:
        rates = self._config.mapping("planning.cost.building_rate_per_sqm")
        return _decimal(
            self._row(rates, zone_class.name, "planning.cost.building_rate_per_sqm"),
            "planning.cost.building_rate_per_sqm",
        )

    def cost_fraction(self, key: str) -> Decimal:
        return self._config.decimal(f"planning.cost.{key}")

    @property
    def site_development_rate(self) -> Decimal:
        return self._config.decimal("planning.cost.site_development_per_sqm")

    @property
    def currency(self) -> str:
        return self._config.text("planning.cost.currency")

    @property
    def currency_note(self) -> str:
        return self._config.text("planning.cost.currency_note")

    # ------------------------------------------------------------ §21i, §21j

    @property
    def schedule(self) -> tuple[Phase, ...]:
        return tuple(
            Phase(
                name=str(item["phase"]),
                weeks=int(_decimal(item["weeks"], "planning.schedule.weeks")),
                start_week=int(_decimal(item["start_week"], "planning.schedule.start_week")),
                overlap=str(item["overlap"]),
            )
            for item in self._config.seq("planning.schedule")
        )

    @property
    def risks(self) -> tuple[Risk, ...]:
        return tuple(
            Risk(
                risk=str(item["risk"]),
                category=str(item["category"]),
                score=str(item["score"]),
                mitigation=str(item["mitigation"]),
                owner=str(item["owner"]),
            )
            for item in self._config.seq("planning.risks")
        )

    # ------------------------------------------------------------ §21k, §21l

    def hbel(self, key: str) -> str:
        return self._config.text(f"planning.hbel.{key}")

    @property
    def worst_case_criteria(self) -> tuple[str, ...]:
        return tuple(str(item) for item in self._config.seq("planning.hbel.worst_case_criteria"))

    @property
    def clause_rows(self) -> tuple[ClauseRow, ...]:
        """§11's eighteen requirement areas, in the order the matrix prints them."""
        return tuple(
            ClauseRow(
                area=str(area),
                anchor=str(row["anchor"]),
                schedule_m=str(row["schedule_m"]),
                cfr_211=str(row["cfr_211"]),
                eu_gmp=str(row["eu_gmp"]),
                who_pics=str(row["who_pics"]),
                ich=str(row["ich"]),
            )
            for area, row in self._clause_map.items()
        )

    def provision_for(self, area: str) -> str:
        return str(
            self._row(
                self._config.mapping("planning.requirement_area_provisions"),
                area,
                "planning.requirement_area_provisions",
            )
        )

    def status_label(self, key: str) -> str:
        return self._config.text(f"planning.status_labels.{key}")

    # ----------------------------------------------------- §14, §15, §18, §19

    def occupancy(self, room_kind: str) -> int:
        return int(_decimal(self._row(self._occupancy, room_kind, "planning.occupancy"),
                            "planning.occupancy"))

    @property
    def adjacency_codes(self) -> tuple[tuple[str, str], ...]:
        codes = self._config.mapping("planning.adjacency_codes")
        return tuple((str(code), str(text)) for code, text in codes.items())

    @property
    def adjacency_none(self) -> str:
        return self._config.text("planning.adjacency_none_symbol")

    @property
    def ccs_elements(self) -> tuple[str, ...]:
        return tuple(str(item) for item in self._config.seq("planning.ccs_elements"))

    @property
    def vmp_activities(self) -> tuple[str, ...]:
        return tuple(str(item) for item in self._config.seq("planning.vmp_activities"))

    # ------------------------------------------------------------------ §21m

    @property
    def staffing(self) -> Staffing:
        row = self._config.mapping("planning.staffing")
        return Staffing(
            working_days=int(_decimal(row["working_days"], "planning.staffing.working_days")),
            shifts_per_day=int(
                _decimal(row["shifts_per_day"], "planning.staffing.shifts_per_day")
            ),
            hours_per_shift=int(
                _decimal(row["hours_per_shift"], "planning.staffing.hours_per_shift")
            ),
            days_per_week=int(_decimal(row["days_per_week"], "planning.staffing.days_per_week")),
            public_holidays=int(
                _decimal(row["public_holidays"], "planning.staffing.public_holidays")
            ),
            earned_leave=int(_decimal(row["earned_leave"], "planning.staffing.earned_leave")),
            casual_leave=int(_decimal(row["casual_leave"], "planning.staffing.casual_leave")),
            sick_leave=int(_decimal(row["sick_leave"], "planning.staffing.sick_leave")),
            absenteeism_pct=_decimal(row["absenteeism_pct"], "planning.staffing.absenteeism_pct"),
        )

    @property
    def roster(self) -> tuple[RosterRow, ...]:
        return tuple(
            RosterRow(
                role=str(item["role"]),
                qualification=str(item["qualification"]),
                area=str(item["area"]),
                shifts=int(_decimal(item["shifts"], "planning.roster.shifts")),
                per_shift=int(_decimal(item["per_shift"], "planning.roster.per_shift")),
                total=int(_decimal(item["total"], "planning.roster.total")),
                code=str(item["code"]),
            )
            for item in self._config.seq("planning.roster")
        )

    @property
    def personnel_common_codes(self) -> tuple[str, ...]:
        return tuple(str(item) for item in self._config.seq("planning.personnel_common_codes"))

    @property
    def personnel_role_rules(self) -> tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]:
        """Ordered list of (keywords, codes) rules; first keyword-match wins.

        ``codes`` may contain the sentinel ``operator_by_grade``, which the
        matrix builder replaces with ``P-OPR-A`` (aseptic grades) or ``P-OPR-C``
        (non-aseptic) so a single rule covers both sides of the plant.
        """
        rules: list[tuple[tuple[str, ...], tuple[str, ...]]] = []
        for item in self._config.seq("planning.personnel_role_rules"):
            keywords = tuple(str(w).casefold() for w in item["keywords"])
            codes = tuple(str(c) for c in item["codes"])
            rules.append((keywords, codes))
        return tuple(rules)

    @property
    def personnel_entry_label(self) -> str:
        return self._config.text("planning.personnel_entry_label")

    # ------------------------------------------------------------------ §21n

    def hvac_spec_for(self, zone_class: ZoneClass, room_name: str) -> tuple[str, str]:
        """Which (spec_key, spec_text) an HVAC-options row uses for this room.

        A gowning / airlock room takes the ``AIRLOCK`` spec whatever its grade,
        because the spec column reads as a specification for the airflow into
        an airlock, not the grade it opens onto. Everything else keys off the
        room's own grade.
        """
        keywords = self._config.seq("planning.hvac_options.airlock_keywords")
        folded = room_name.casefold()
        if any(str(word).casefold() in folded for word in keywords):
            key = "AIRLOCK"
        else:
            key = zone_class.name
        spec = self._config.mapping("planning.hvac_options.spec_by_key")
        return key, str(self._row(spec, key, "planning.hvac_options.spec_by_key"))

    def hvac_items_for(self, key: str) -> tuple[HvacItem, ...]:
        """The HVAC line items an HVAC-spec key requires, three options each."""
        items_by_key = self._config.mapping("planning.hvac_options.items_by_key")
        ids = self._row(items_by_key, key, "planning.hvac_options.items_by_key")
        catalog = self._config.mapping("planning.hvac_options.items")
        built: list[HvacItem] = []
        for item_id in ids:
            record = self._row(catalog, str(item_id), "planning.hvac_options.items")
            options = tuple(
                HvacOption(
                    rank=rank,
                    model=str(opt["model"]),
                    manufacturer=str(opt["manufacturer"]),
                    cost_inr=_decimal(opt["cost_inr"], "planning.hvac_options.items.cost_inr"),
                    rating=str(opt["rating"]),
                )
                for rank, opt in enumerate(record["options"], start=1)
            )
            built.append(
                HvacItem(
                    key=str(item_id),
                    required=str(record["required"]),
                    options=options,
                )
            )
        return tuple(built)

    # ------------------------------------------------------------- diagrams

    def diagram_number(self, key: str) -> Decimal:
        return self._config.decimal(f"planning.diagram.{key}")

    def grade_colour(self, zone_class: ZoneClass) -> str:
        palette = self._config.mapping("planning.diagram.grade_palette")
        return str(self._row(palette, zone_class.name, "planning.diagram.grade_palette"))

    # ------------------------------------------------------------- internals

    @staticmethod
    def _row(table: Mapping[str, Any], key: str, path: str) -> Any:
        try:
            return table[key]
        except KeyError:
            raise ReportError(
                "E-RPT-011",
                f"`{path}` has no row for {key!r}.",
                remediation=f"Add a {key!r} row to `{path}`. Every key the model can produce "
                "needs one, or the document would silently omit the value.",
                context={"path": path, "key": key, "available": ", ".join(sorted(table))},
            ) from None


def _band(item: Mapping[str, Any]) -> Band:
    return Band(
        id=str(item["id"]),
        label=str(item["label"]),
        factor=_decimal(item["factor"], "planning.capacity_bands.factor"),
    )


def _first_keyword_match(text: str, table: Mapping[str, Any]) -> str | None:
    """The first class in ``table`` any of whose keywords appears in ``text``."""
    folded = text.casefold()
    if not folded:
        return None
    for key, keywords in table.items():
        if isinstance(keywords, Sequence) and any(
            str(word).casefold() in folded for word in keywords
        ):
            return str(key)
    return None
