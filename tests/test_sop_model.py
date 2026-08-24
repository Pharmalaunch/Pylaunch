"""Reading Step 4's two inputs, and the two things it computes from them.

Every failure this module can have is a number that looks reasonable. A capacity
string read as an hourly rate reports a filtration skid at 260% of a capacity it
never had; a line quantity taken from the wrong column understates the CAPEX,
the footprint and the headcount together; a worst-case product picked without
its comparison data is a cleaning limit nobody can challenge. None of it raises,
so all of it is tested.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.build import build, read_drugs
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.matrix.workbook import write_matrix
from pharma_layout.model.throughput import (
    AGGREGATE,
    BULK,
    PRODUCTION,
    UNKNOWN,
    classify_unit,
    is_comparable,
)
from pharma_layout.model.vendorjoin import JoinAmbiguous
from pharma_layout.plan.model import parse_quantity
from pharma_layout.tiers.maco import BATCH, PDE, build_maco
from pharma_layout.tiers.model import build_tier_model, section_letter
from pharma_layout.tiers.sharing import build_clusters, shared_only
from pharma_layout.tiers.source import read_source
from pharma_layout.vendor.release import write_vendor_release
from pharma_layout.vendor.vendors import VendorCache


@pytest.fixture(scope="module")
def config():
    return load_config()


@pytest.fixture(scope="module")
def inputs(drugs_list: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """The Step 2 workbook and a Vendor List built from an empty cache.

    An empty cache is deliberate here: it exercises the path where no model was
    ever looked up, which is the one that must not silently invent a rate.
    """
    tmp = tmp_path_factory.mktemp("sop")
    flat = write_matrix(build(read_drugs(drugs_list)), tmp / "em1.xlsx")
    two_tab = write_release(combine(flat), tmp / "em2.xlsx").path
    vendor = write_vendor_release(
        two_tab, VendorCache(), tmp / "vendors.xlsx", config=load_config()
    ).path
    return two_tab, vendor


@pytest.fixture(scope="module")
def source(inputs: tuple[Path, Path]):
    return read_source(*inputs)


@pytest.fixture(scope="module")
def model(source, config):
    return build_tier_model(
        source, config, working_days=300, operating_hours=16, oee=Decimal("0.80")
    )


class TestReadingBothInputs:
    def test_all_three_option_tiers_are_read(self, source) -> None:
        """Every earlier stage refused a stacked matrix without --option. The
        Options Report exists to compare the three, so here reading all of them
        is the requirement rather than the oversight."""
        assert len(source.options) == 3
        assert source.options == tuple(sorted(source.options))

    def test_sections_are_lettered_by_first_appearance_not_alphabetically(
        self, source
    ) -> None:
        """§0.1 letters Sections by order of first appearance, so Section A is
        whichever drug the matrix names first. Sorting would silently renumber
        every Section the day a drug is renamed."""
        assert source.drugs == tuple(
            dict.fromkeys(row.drug for row in source.rows if row.drug)
        )

    def test_the_section_letters_survive_past_the_alphabet(self) -> None:
        """A 200-drug matrix is the stated scale. Section 27 must be a letter
        pair, not a crash or a repeat of Section A."""
        assert section_letter(0) == "A"
        assert section_letter(25) == "Z"
        assert section_letter(26) == "AA"
        assert len({section_letter(n) for n in range(200)}) == 200

    def test_a_blank_cell_is_absent_and_never_the_word_none(self, source) -> None:
        """openpyxl hands back None for an empty cell and str() turns it into a
        four-letter word that reads as a value somebody supplied."""
        assert not any(row.notes == "None" for row in source.rows)
        assert not any(row.equipment_capacity == "None" for row in source.rows)


class TestTheUnitComparisonIsDataNotParsing:
    """The vendor cache records the rate as a number and the unit as a string.
    Three attempts to recover them from the capacity prose each produced a
    number that looked like an answer, so nothing recovers them any more: the
    columns carry them and this classifies the unit's own value.
    """

    @pytest.mark.parametrize(
        ("unit", "expected"),
        [
            ("vials", PRODUCTION),
            ("units", PRODUCTION),
            ("Vials", PRODUCTION),
            ("liters", BULK),
            ("L", BULK),
            ("kg", BULK),
            ("cases", AGGREGATE),
            ("cartons", AGGREGATE),
        ],
    )
    def test_the_caches_own_vocabulary_classifies(
        self, config, unit: str, expected: str
    ) -> None:
        """Every value throughput_unit actually takes across the tracked 188
        records, and the class each falls into."""
        assert classify_unit(unit, config) == expected

    @pytest.mark.parametrize("unit", ["vials", "units"])
    def test_only_a_production_unit_may_be_divided_into_the_demand(
        self, config, unit: str
    ) -> None:
        assert is_comparable(unit, config)

    @pytest.mark.parametrize("unit", ["liters", "L", "kg", "cases", "cartons"])
    def test_a_bulk_or_aggregate_rate_is_flagged_not_divided(
        self, config, unit: str
    ) -> None:
        """Step 3 §8.5. A litres-per-hour skid and a palletizer's cases per hour
        are both real rates on a basis the demand does not share; one of them
        reported 260% and the other 178% before this was a data comparison."""
        assert not is_comparable(unit, config)

    @pytest.mark.parametrize("unit", [None, "", "   "])
    def test_an_absent_unit_is_never_comparable(self, config, unit: str | None) -> None:
        """The weighing station case: no unit, so nothing to compare. Reading a
        number out of "0.01 mg readability" reported 39,062,500%."""
        assert classify_unit(unit, config) == UNKNOWN
        assert not is_comparable(unit, config)

    def test_an_unrecognised_unit_is_reported_rather_than_assumed(self, config) -> None:
        """A unit the lookup starts producing tomorrow is a question. Answering
        it by dividing is how the first three of these got in."""
        assert classify_unit("furlongs", config) == UNKNOWN
        assert not is_comparable("furlongs", config)

    def test_nothing_reads_the_capacity_prose_for_a_number(self) -> None:
        """The structural half of the fix. A consumer that parses the display
        text has recovered a value that was already known one stage upstream,
        and can recover it wrongly."""
        import re  # noqa: PLC0415

        pattern = re.compile(r"parse_quantity\([^)]*capacity")
        for path in Path("src/pharma_layout").rglob("*.py"):
            assert not pattern.search(path.read_text(encoding="utf-8")), path


class TestTheQuantityComesFromTheSizing:
    def test_a_line_prefers_the_vendor_lists_count_over_the_matrix_placeholder(
        self, model
    ) -> None:
        """The matrix's "Number of Equipment Required" is Step 1's placeholder,
        written before any model was known; Step 3's §8 formula supersedes it.
        Reading the placeholder understated a stoppering line at one unit where
        the sizing had bought two, which understates cost, floor space and
        headcount together."""
        for plan in model.plans:
            for line in plan.lines:
                vendor = line.vendor(line.primary_choice)
                if vendor is not None and vendor.qty > 0:
                    assert line.qty == vendor.qty

    def test_the_count_can_differ_between_the_two_ranked_choices(self, model) -> None:
        """Two models with different rated hours need different counts to meet
        one demand, so a quantity that was not per choice would price one of
        them against the other's machine count."""
        for plan in model.plans:
            for line in plan.lines:
                for choice, _ in line.choices:
                    assert line.qty_for(choice) >= 1

    def test_cost_multiplies_that_choices_own_count(self, model) -> None:
        for plan in model.plans:
            for line in plan.lines:
                for choice, vendor in line.choices:
                    if vendor is not None and vendor.cost is not None:
                        assert line.cost(choice) == vendor.cost * Decimal(line.qty_for(choice))


class TestSharingIsGroupedNotPaired:
    def test_a_cluster_needs_two_distinct_drugs_not_two_rows(self, source, model) -> None:
        """One drug using the same machine at three steps is one drug's machine.
        Putting it in the changeover table asks an operator to clear a line
        between a batch and itself."""
        clusters = build_clusters(source, source.options[0], dict(model.sections))
        for cluster in shared_only(clusters):
            assert len(cluster.drugs) > 1

    def test_every_step_of_the_option_lands_in_exactly_one_cluster(
        self, source, model
    ) -> None:
        option = source.options[0]
        clusters = build_clusters(source, option, dict(model.sections))
        placed = sum(len(cluster.usages) for cluster in clusters)
        named = sum(1 for row in source.for_option(option) if row.equipment_name.strip())
        assert placed == named

    def test_a_usage_cites_its_section_and_step(self, source, model) -> None:
        clusters = build_clusters(source, source.options[0], dict(model.sections))
        letters = set(model.sections.values())
        for cluster in clusters:
            for usage in cluster.usages:
                assert usage.section in letters
                assert usage.reference.startswith(usage.section)


class TestMacoShowsItsWorking:
    def test_every_shared_cluster_gets_one_governing_result(self, source, model) -> None:
        option = source.options[0]
        clusters = build_clusters(source, option, dict(model.sections))
        results = build_maco(source, option, clusters)
        assert len(results) == len(shared_only(clusters))

    def test_no_pde_in_the_inputs_means_no_pde_is_invented(self, source, model) -> None:
        """A milligram figure printed as a PDE would be handed to somebody
        entitled to assume it came from toxicological data. None of the three
        inputs carries one, so the ladder falls through and says so."""
        option = source.options[0]
        results = build_maco(source, option, build_clusters(source, option, dict(model.sections)))
        assert results
        assert all(result.selection.criterion != PDE for result in results)
        assert all(not result.is_derivable for result in results)
        assert all(result.governing_limit == "To be confirmed" for result in results)

    def test_the_pick_carries_the_comparison_that_made_it(self, source, model) -> None:
        """§0.3 -- never present a worst-case pick without the comparison data
        behind it, so QA can challenge the criterion rather than the verdict."""
        option = source.options[0]
        results = build_maco(source, option, build_clusters(source, option, dict(model.sections)))
        for result in results:
            assert result.selection.candidates
            assert len(result.selection.candidates) == len(result.cluster.drugs)
            for candidate in result.selection.candidates:
                assert candidate.value_on(result.selection.criterion)

    def test_the_smallest_batch_brackets_when_nothing_better_is_stated(
        self, source, model
    ) -> None:
        option = source.options[0]
        results = build_maco(source, option, build_clusters(source, option, dict(model.sections)))
        for result in results:
            if result.selection.criterion != BATCH:
                continue
            sized = [c for c in result.selection.candidates if c.batch_size is not None]
            assert result.selection.worst_case is not None
            assert result.selection.worst_case.batch_size == min(c.batch_size for c in sized)

    def test_a_product_does_not_contaminate_itself(self, source, model) -> None:
        option = source.options[0]
        results = build_maco(source, option, build_clusters(source, option, dict(model.sections)))
        for result in results:
            if result.next_product is not None and result.selection.worst_case is not None:
                assert result.next_product.drug != result.selection.worst_case.drug


class TestTheComparisonCriteria:
    def test_less_automation_needs_more_machines_and_more_people(self, model) -> None:
        """Not a law of nature, but it is what these three tiers mean, and a
        table that reported the opposite would be reporting a defect."""
        premium = model.plans[0]
        lowest = model.plans[-1]
        assert lowest.units >= premium.units
        assert lowest.headcount > premium.headcount

    def test_the_verdict_follows_the_cost_this_run_produced(self, model) -> None:
        """Step 1 §7 lets an option price out of order -- enough manual units
        cost more than the automated line they undercut -- and says the label
        stands. So the verdict follows the computed CAPEX, not the name."""
        ranked = sorted(model.plans, key=lambda p: (p.capex("1"), p.option), reverse=True)
        assert model.verdict_for(ranked[0], "1") == model.config.text("sop.verdicts.highest")
        assert model.verdict_for(ranked[-1], "1") == model.config.text("sop.verdicts.lowest")

    def test_an_unrated_line_is_not_derivable_rather_than_zero(self, model) -> None:
        """A percentage of an unknown is worse than an absence: somebody sizes
        plant against it."""
        for plan in model.plans:
            for line in plan.lines:
                vendor = line.vendor(line.primary_choice)
                if vendor is None or not vendor.is_rate_limited:
                    assert line.utilisation_percent is None


class TestTheTierModelJoinsWithoutADrugName:
    """The options report compares three tiers of machine. A Vendor List that no
    longer names drugs must still reach the machines it prices.

    §4.3 puts no drug on a Vendor List row -- a row there is a machine, and the
    same machine serving three products carries none of their names -- so what
    identifies it is the line identity Step 2 stamps and Step 3 copies. Every
    member of a shared machine recomputes that identity and arrives at the one
    row pricing the machine they share, which a sequence number cannot do: §6.3
    gives a combined row its *first* member's.
    """

    def test_a_revised_vendor_list_reaches_its_lines(self, source) -> None:
        assert source.vendors, "the tier model read no vendor rows"
        assert source.choices() == ("1", "2")
        unpriced = [
            (row.index, choice)
            for row in source.rows
            for choice in source.choices()
            if source.vendor_for(row, choice) is None
        ]
        assert not unpriced, f"{len(unpriced)} record(s) found no vendor row: {unpriced[:5]}"

    def test_every_member_of_a_shared_machine_reaches_the_same_row(self, source) -> None:
        """The defect this replaces, stated as the case that exposed it.

        A machine two drugs share is one combined line carrying the first
        member's sequence number, so the second member asked about a line the
        Vendor List never wrote down and was reported as unpriced -- a machine
        with a model and a price on one row of the report and blanks on the
        next.
        """
        members: dict[tuple[str, ...], list] = {}
        for row in source.rows:
            members.setdefault(
                (row.option, row.stage, row.operation, row.equipment_category,
                 row.equipment_name),
                [],
            ).append(row)
        shared = [rows for rows in members.values() if len({r.sequence for r in rows}) > 1]
        assert shared, "the fixture holds no shared machine whose members differ on sequence"
        for rows in shared:
            priced = {source.vendor_for(row, "1") for row in rows}
            assert None not in priced
            assert len(priced) == 1, "one machine, two prices"

    def test_a_half_priced_line_is_refused_and_not_read_as_an_absence(
        self, inputs: tuple[Path, Path], tmp_path: Path
    ) -> None:
        """A file missing one of §5's two ranked records is a broken file.

        Reported as "no vendor row for this line" it would read as a machine
        nobody priced, which is an ordinary state of affairs with a different
        fix. The refusal has to travel out of the reader intact, carrying the
        path of the file it is about -- the join is handed rows and knows no
        filename.
        """
        two_tab, vendor = inputs
        short = tmp_path / "half.xlsx"
        book = load_workbook(vendor)
        book.worksheets[0].delete_rows(book.worksheets[0].max_row)
        book.save(short)
        with pytest.raises(JoinAmbiguous) as refusal:
            read_source(two_tab, short)
        assert refusal.value.code == "E-JOIN-010"
        assert refusal.value.context["vendor list"] == str(short)

    def test_a_stray_rank_outside_the_three_the_join_accepts_is_refused(
        self, inputs: tuple[Path, Path], tmp_path: Path
    ) -> None:
        """`choices()` reads every row of the file, so what guards it is the join.

        The options report prints one CAPEX column per rank `choices()` names.
        A row appended to the Vendor List stating a fourth one would add a
        column comparing nothing -- and while §5 writes two and §2A allows a
        third for Option 3, four is still outside the ranks the join accepts.
        """
        two_tab, vendor = inputs
        strayed = tmp_path / "stray.xlsx"
        book = load_workbook(vendor)
        sheet = book.worksheets[0]
        headers = [cell.value for cell in sheet[1]]
        last = dict(zip(headers, [cell.value for cell in sheet[sheet.max_row]], strict=True))
        last["Choice"] = 4
        sheet.append([last.get(header, "") for header in headers])
        book.save(strayed)
        with pytest.raises(JoinAmbiguous) as refusal:
            read_source(two_tab, strayed)
        assert refusal.value.code == "E-JOIN-005"


class TestAgainstAVendorListWithRealFigures:
    """The empty-cache fixture above exercises the absent path; this one the
    present path, with figures chosen so each of the three fixed defects would
    show as a wrong number rather than as an exception.
    """

    @pytest.fixture
    def sized(self, inputs: tuple[Path, Path], config, tmp_path: Path):
        two_tab, _ = inputs
        rows = _vendor_rows(two_tab, "1 - Premium")
        path = _write_rows(rows, tmp_path / "priced.xlsx")
        source = read_source(two_tab, path)
        return build_tier_model(
            source, config, working_days=300, operating_hours=16, oee=Decimal("0.80")
        )

    def test_the_line_takes_the_sized_count_not_the_placeholder(self, sized) -> None:
        plan = sized.plan_for("1 - Premium")
        assert all(line.matrix_qty == 1 for line in plan.lines)
        assert plan.units > len(plan.lines), "every line was sized to three units"

    def test_the_two_choices_carry_different_counts_and_different_costs(
        self, sized
    ) -> None:
        plan = sized.plan_for("1 - Premium")
        assert plan.capex("1") != plan.capex("2")
        for line in plan.lines:
            assert line.qty_for("1") == 3
            assert line.qty_for("2") == 2
            assert line.cost("1") == Decimal(1_000_000) * 3
            assert line.cost("2") == Decimal(400_000) * 2

    def test_a_sampling_instrument_is_not_sized_against_production(self, sized) -> None:
        """Choice 2 states the same vials-per-hour rate as choice 1 but is
        marked as not production-rate-limited. Its utilisation must be absent:
        an AQL rate divided into a day's output is the arithmetic that once
        asked for eighty-two machines."""
        plan = sized.plan_for("1 - Premium")
        for line in plan.lines:
            assert line.utilisation_for("1") is not None
            assert line.utilisation_for("2") is None

    def test_the_utilisation_uses_that_choices_own_count(self, sized) -> None:
        plan = sized.plan_for("1 - Premium")
        for line in plan.lines:
            demand = sum(
                (value for row in line.rows if (value := _daily(row)) is not None), Decimal(0)
            )
            expected = demand / (Decimal(500) * 16 * Decimal("0.80") * 3) * 100
            assert line.utilisation_for("1") == expected


def _daily(row) -> Decimal | None:
    return parse_quantity(row.daily)


def _vendor_rows(two_tab: Path, option: str) -> list[dict[str, object]]:
    """Two ranked choices per requirement, with figures chosen to be unmistakable.

    Choice 1: 500 vials/hour, three units, a million rupees each, rate-limited.
    Choice 2: the same stated rate, two units, four hundred thousand each, and
    explicitly *not* rate-limited -- a sampling instrument whose hour is
    measured against a sample rather than against output.

    The rate and unit are written as their own columns, which is the whole
    point: the capacity display beside them is prose, and nothing reads it.

    Per *requirement* and not per record, because §15's output is a list of
    machines: several master records share one requirement and would otherwise
    price it several times over. §18's key is what every one of those records
    matches back on -- through the Source Record ID §8 gave it.

    Every requirement of every option, not only the option under test: §16's A1
    wants each one represented, and `assert_vendor_list` refuses a file short of
    that before any of these assertions get a chance to run.
    """
    del option
    built: list[dict[str, object]] = []
    for requirement in read_plant(two_tab).requirements:
        for choice, qty, cost, limited in (("1", 3, 1_000_000, "Yes"), ("2", 2, 400_000, "No")):
            built.append(
                {
                    "Sequence Number": requirement.sequence,
                    "Equipment Requirement ID": requirement.rid,
                    "Option": requirement.option,
                    "Configuration Variant": requirement.variant,
                    "Choice": choice,
                    "Manufacturing Process(es) Served": requirement.processes,
                    "Equipment Model Name": f"Model-{choice}",
                    "Equipment Manufacturer": f"Maker-{choice}",
                    "Indicative Equipment Cost INR / Range": cost,
                    "Market Rating": 4.5,
                    "Equipment Capacity": "500 vials/hour",
                    "Rated Throughput (per hour)": 500,
                    "Throughput Unit": "vials",
                    "Number of Equipment Required": qty,
                    "Equipment Category": requirement.category,
                    "Equipment Function": requirement.function,
                    "Rate Limited": limited,
                    "Secondary Source / Notes": "",
                }
            )
    return built


def _write_rows(rows: list[dict[str, object]], path: Path) -> Path:
    """Hand-built vendor rows as a Vendor Options sheet.

    Its own writer rather than `write_vendor_release`, because the point of
    these rows is figures the cache does not hold -- a release built from an
    empty cache would state `UNRESOLVED` everywhere and assert nothing.
    """
    from openpyxl import Workbook  # noqa: PLC0415

    columns = list(dict.fromkeys(name for row in rows for name in row))
    book = Workbook()
    sheet = book.active
    sheet.title = "Vendor Options"
    sheet.append(columns)
    for row in rows:
        sheet.append([row.get(name, "") for name in columns])
    book.create_sheet("Run Summary").append(["Item", "Value"])
    book.save(path)
    book.close()
    return path
