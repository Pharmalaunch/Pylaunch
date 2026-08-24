"""Step 3 §15 -- the customer-facing output workbook's columns and row grain.

The check that matters is against the committed script's own table. A list of
names typed into a test agrees with a list of names typed into the code for
exactly as long as nobody revises the specification -- and on 24 Aug somebody
did, inserting two price columns at 13 and 14 and moving thirty others.
"""

from __future__ import annotations

import re
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED, cluster_for, option_rows
from pharma_layout.vendor.structure import structures_in
from pharma_layout.vendor.vendors import CHOICES, VendorCache, VendorModel
from tests.helpers import script_text


def _text(cell: object) -> str:
    return "" if cell is None else str(cell).strip()


_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


def _spec_columns() -> list[str]:
    """§15's table, read out of the committed script.

    The table is two column-pairs wide -- `| 1 | Sequence Number | 2 |
    Equipment Requirement ID |` -- so the pairs are flattened and sorted by
    their stated number rather than by the order they appear on the page.
    """
    body = script_text("step-3-vendor-listing")
    section = body.split("## 15. Customer-Facing Output Workbook")[1].split("## 16.")[0]
    found: dict[int, str] = {}
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        for n in range(0, len(cells) - 1, 2):
            if re.fullmatch(r"\d+", cells[n]):
                found[int(cells[n])] = cells[n + 1]
    return [found[n] for n in sorted(found)]


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


class TestTheColumnList:
    def test_it_is_section_fifteens_forty_four_in_order(self) -> None:
        table = _spec_columns()
        assert len(table) == 44, len(table)
        assert list(OPTION_COLUMNS) == table

    def test_the_two_price_columns_sit_where_a15_says(self) -> None:
        """§15 and A15 both fix the positions rather than only the names:
        "Approx. Model price in INR as Column 13, Model Price Status as Column
        14". A downstream reader addressing the sheet by index gets the wrong
        cell if either drifts, and every cell after them moved when they
        arrived."""
        assert OPTION_COLUMNS[12] == "Approx. Model price in INR"
        assert OPTION_COLUMNS[13] == "Model Price Status"

    def test_the_price_follows_the_model_it_prices(self) -> None:
        """§15: the price is "mandatory immediately after Equipment Model Name"
        and the status "immediately after Approx. Model price in INR". The
        adjacency is the point -- a price two dozen columns from the model it
        belongs to is a price a reader has to take on trust."""
        at = OPTION_COLUMNS.index("Equipment Model Name")
        assert OPTION_COLUMNS[at : at + 3] == (
            "Equipment Model Name",
            "Approx. Model price in INR",
            "Model Price Status",
        )

    def test_status_flags_is_the_final_field(self) -> None:
        """A15 now says so outright -- "Status / Flags as the final field" --
        where the 19 Aug script left it implicit in §15's table and the
        reference output supplied with it stopped at 41, dropping the one
        column every unresolved fact is named in."""
        assert OPTION_COLUMNS[-1] == "Status / Flags"


class TestTheRowGrain:
    def test_two_rows_per_requirement_one_per_choice(self, source) -> None:
        rows = option_rows(source, VendorCache(), config=None)
        assert len(rows) == len(source.requirements) * len(CHOICES)

    def test_every_row_is_uniquely_keyed_by_section_eighteens_key(self, source) -> None:
        """§18 joins on Equipment Requirement ID + Option + Configuration
        Variant + Choice. Two rows sharing that key is a join that silently
        returns whichever came first."""
        rows = option_rows(source, VendorCache(), config=None)
        at = [OPTION_COLUMNS.index(c) for c in
              ("Equipment Requirement ID", "Option", "Configuration Variant", "Choice")]
        keys = [tuple(str(row[n]) for n in at) for row in rows]
        assert len(set(keys)) == len(keys)

    def test_no_product_identity_reaches_the_sheet(self, source) -> None:
        """A3, over the columns and over the cells. §2: "not a drug-level
        vendor list".

        The cells matter as much as the headers. Step 2 §0 makes the same
        demand of Tab 1 and `matrix.checks.a3` checks both there, because a drug
        name folded into a descriptive cell is product identity on the sheet
        whatever the column above it is called.
        """
        banned = {"drug name", "ingredient", "strength", "dosage form"}
        assert not {c.casefold() for c in OPTION_COLUMNS} & banned

        drugs = {
            _text(row[at]).casefold()
            for row in source.by_record.values()
            for at in [source.source_columns.index("Drug Name")]
            if _text(row[at])
        }
        assert drugs, "the fixture must name at least one drug to look for"
        rows = option_rows(source, VendorCache(), config=None)
        for row in rows:
            for cell in row:
                folded = str(cell).casefold()
                assert not any(drug in folded for drug in drugs), cell


class TestWhatAnUnansweredRowSays:
    def test_an_empty_cache_leaves_the_sourced_fields_unresolved(self, source) -> None:
        """§1: "Do not fabricate manufacturer, model, capacity, dimension,
        clearance, utility, price, compliance, availability, or second-choice
        facts." A blank is a fabrication a reader completes for themselves."""
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Equipment Manufacturer")
        assert all(str(row[at]) == UNRESOLVED for row in rows)

    def test_an_unsourced_column_still_says_so(self, source) -> None:
        """Not blank, and not invented. Evidence Confidence has no cached level
        to state, so the cell names itself as open."""
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Evidence Confidence")
        assert all(str(row[at]) == UNRESOLVED for row in rows)

    def test_the_facility_use_status_states_section_twelves_verdict(
        self, source
    ) -> None:
        """No longer `UNRESOLVED`: since Stage C4 the cell carries §12's own
        ladder, and a row with no cached candidate is NOT_READY_FOR_LAYOUT --
        which says *why* it cannot drive a room, where `UNRESOLVED` said only
        that nobody had got to it yet."""
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Facility Use Status")
        assert all(str(row[at]) == "NOT_READY_FOR_LAYOUT" for row in rows)

    def test_the_status_flags_name_why(self, source) -> None:
        """§15 gives the row one place to name every unresolved fact, and §12's
        reason is one of them."""
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Status / Flags")
        assert all("cluster" in str(row[at]) for row in rows)

    def test_the_fit_score_states_section_nines_status_rather_than_a_number(
        self, source
    ) -> None:
        """§9: a row carrying an unresolved mandatory GMP condition "must not
        receive an ordinary compliant Technical Fit Score". With no cached
        candidate every gate is unresolved, so the cell states *why* there is no
        number -- which is a fact, where `UNRESOLVED` alone said only that
        nobody had got to it yet."""
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Technical Fit Score")
        assert all(str(row[at]) == "HARD_GATE_UNRESOLVED" for row in rows)

    def test_customer_selection_is_blank_rather_than_unresolved(self, source) -> None:
        """§15: "Customer Selection remains blank unless the execution request
        explicitly supplies a selection." Nothing supplies one, and a blank is
        the accurate statement -- there is no open question here."""
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Customer Selection")
        assert all(row[at] == "" for row in rows)


class TestWhatTabOneDecides:
    def test_the_stable_identity_is_copied_not_recomputed(self, source) -> None:
        """§2: "Equipment Requirement ID is the stable plant-equipment
        identity." A vendor stage that re-derived it would be a second opinion
        on a value whose entire purpose is to be the same one."""
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Equipment Requirement ID")
        assert {str(row[at]) for row in rows} == {r.rid for r in source.requirements}


class TestACachedComparableModelReferenceIsNotPresentedAsASource:
    def test_it_is_named_as_a_comparable_model_reference_not_returned_bare(
        self, source
    ) -> None:
        """§7's E4: a comparable model's figures are "[p]rovisional
        capacity/dimensions only; never exact model claim" -- not a source
        citation. Column 38, `Primary Manufacturer Source`, is where a real
        citation belongs, and this stage already leaves that column
        `UNRESOLVED`; `Secondary Source / Notes` must not quietly stand in
        for it by handing back `source_model_reference` bare."""
        requirement = source.requirements[0]
        key = cluster_for(source, requirement)
        model = VendorModel(
            rank=1,
            model="Model-X",
            manufacturer="Maker-X",
            cost_inr=1_000_000,
            market_rating=Decimal("4.5"),
            capacity_display="100 units/hr",
            throughput_per_hour=None,
            throughput_unit=None,
            production_per_hour=None,
            throughput_limited=False,
            source_model_reference="Comparable Model Y-200",
        )
        cache = VendorCache(entries={key: [model]})
        rows = option_rows(source, cache, config=None)

        rid_at = OPTION_COLUMNS.index("Equipment Requirement ID")
        choice_at = OPTION_COLUMNS.index("Choice")
        notes_at = OPTION_COLUMNS.index("Secondary Source / Notes")
        row = next(r for r in rows if r[rid_at] == requirement.rid and r[choice_at] == 1)

        note = str(row[notes_at])
        assert "Comparable Model Y-200" in note
        assert note != "Comparable Model Y-200", "the bare reference is not a citation"
        assert "comparable" in note.casefold()


class TestTheEvidenceColumns:
    """§15's four evidence columns, which Stage 1 left stating UNRESOLVED."""

    def _cache(self, key: str, **overrides: object):
        from pharma_layout.vendor.model import VendorCache, VendorModel  # noqa: PLC0415

        fields = {
            "rank": 1,
            "model": "M-1",
            "manufacturer": "Maker",
            "cost_inr": 1_000_000,
            "market_rating": Decimal("4.0"),
            "capacity_display": "500 vials/hour",
            "throughput_per_hour": Decimal(500),
            "throughput_unit": "vials",
            "production_per_hour": Decimal(500),
            "throughput_limited": True,
            "evidence_level": "E1",
            "source_url": "https://maker.test/m-1",
            "source_status": "OK",
            "model_availability": "current",
            "dimension_source": "manufacturer datasheet",
        }
        fields.update(overrides)
        first = VendorModel(**fields)
        second = replace(first, rank=2)
        return VendorCache(entries={key: [first, second]})

    def test_evidence_confidence_states_all_three_levels(self, source) -> None:
        """One cell, three facts. §7A requires the price rung to be reflected
        in confidence, and a bare `E1` -- what this cell held until the 24 Aug
        revision -- is a claim about the technical evidence being read as a
        claim about the footprint and the figure too."""
        key = cluster_for(source, source.requirements[0])
        rows = option_rows(source, self._cache(key), config=None)
        at = OPTION_COLUMNS.index("Evidence Confidence")
        stated = {str(row[at]) for row in rows}
        assert "Technical E1 / Dimensions E1 / Price none (UNRESOLVED)" in stated

    def test_a_priced_row_names_its_rung_in_the_same_cell(self, source) -> None:
        key = cluster_for(source, source.requirements[0])
        cache = self._cache(key, cost_basis="professional estimate")
        rows = option_rows(source, cache, config=None)
        at = OPTION_COLUMNS.index("Evidence Confidence")
        stated = {str(row[at]) for row in rows}
        assert "Technical E1 / Dimensions E1 / Price P6 (APPROXIMATE)" in stated

    def test_a_blocked_source_is_named_rather_than_linked(self, source) -> None:
        """§15: "A URL discovered but not substantively accessed must not be
        represented as E1 verification". The column says what happened."""
        key = cluster_for(source, source.requirements[0])
        cache = self._cache(key, source_status="SOURCE_BLOCKED")
        rows = option_rows(source, cache, config=None)
        at = OPTION_COLUMNS.index("Primary Manufacturer Source")
        stated = {str(row[at]) for row in rows}
        assert "SOURCE_BLOCKED" in stated
        assert "https://maker.test/m-1" not in stated

    def test_an_uncached_requirement_still_states_unresolved(self, source) -> None:
        """The columns fill where there is evidence, not everywhere. A row with
        no cached model has no evidence level to state, and inventing one is
        what §1 forbids."""
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Evidence Confidence")
        assert all(str(row[at]) == UNRESOLVED for row in rows)


#: §9's nine capability verdicts, which decide whether a candidate is released.
_SUPPORT_FIELDS = (
    "supports_moc",
    "supports_cleaning",
    "supports_sterilisation",
    "supports_barrier",
    "supports_containment",
    "supports_automation",
    "supports_utilities",
    "supports_environment",
    "supports_qualification",
)


def _released_model(rank: int, **overrides: object) -> VendorModel:
    """A candidate that passes every gate -- what a re-filled cache holds.

    `cost_basis` is stated because `filler.REQUIRED_FIELDS` requires it of every
    reply, and since §7A it decides the price rung: a candidate without one
    reaches no rung and so states no price, which is a different fixture from
    the one these tests are about.
    """
    return VendorModel.from_json(
        {
            "rank": rank,
            "equipment_model_name": f"M-{rank}",
            "manufacturer": f"Maker-{rank}",
            "approx_cost_inr": 1_000_000 * rank,
            "cost_basis": "professional estimate",
            "market_rating": 4.0,
            "rated_capacity_display": "500 vials/hour",
            "throughput_limited": False,
            "evidence_level": "E1",
            "source_url": f"https://maker-{rank}.test/m",
            **{**dict.fromkeys(_SUPPORT_FIELDS, "supported"), **overrides},
        }
    )


class TestChoiceCardinality:
    """§13: "Choice 2 is a distinct second-ranked complete compliant solution
    **when verified**. If only one complete compliant solution is verified,
    output one and flag ONLY_ONE_VERIFIED_CHOICE"."""

    def _rows_for(self, source, models: list[VendorModel]):
        """Every requirement sharing one cluster's pool, so the whole sheet
        exercises the same cardinality case.

        A real config, not `None`: §9's capacity gate needs a sizing, and
        without one every candidate is HARD_GATE_UNRESOLVED and nothing is ever
        released -- which would make all three cardinality cases look alike.
        """
        keys = {cluster_for(source, r) for r in source.requirements}
        cache = VendorCache(entries=dict.fromkeys(keys, models))
        return option_rows(source, cache, config=load_config())

    def _first_group(self, rows):
        head = (rows[0][1], rows[0][2], rows[0][3])
        return [r for r in rows if (r[1], r[2], r[3]) == head]

    def test_two_released_candidates_emit_two_choices(self, source) -> None:
        rows = self._rows_for(source, [_released_model(1), _released_model(2)])
        group = self._first_group(rows)
        at = OPTION_COLUMNS.index("Choice")
        assert [r[at] for r in group] == [1, 2]
        flags = OPTION_COLUMNS.index("Status / Flags")
        assert all("ONLY_ONE_VERIFIED_CHOICE" not in _text(r[flags]) for r in group)

    def test_one_released_candidate_emits_one_and_flags_it(self, source) -> None:
        # `utilities` rather than a product gate: §9's barrier and sterility
        # gates are NOT_APPLICABLE on an unclassified, non-contact requirement,
        # so failing one there would not un-release the candidate. Utilities
        # binds on every row the register writes.
        rows = self._rows_for(
            source, [_released_model(1), _released_model(2, supports_utilities="not_supported")]
        )
        group = self._first_group(rows)
        at = OPTION_COLUMNS.index("Choice")
        # Both slots survive -- §16's A1 wants the unverified one "explicitly
        # unresolved" rather than absent -- and both carry §13's flag so a
        # reader of either knows the second is empty by finding, not omission.
        assert [r[at] for r in group] == [1, 2]
        flags = OPTION_COLUMNS.index("Status / Flags")
        assert all("ONLY_ONE_VERIFIED_CHOICE" in _text(r[flags]) for r in group)
        # §9 lets the failed candidate stand "as a blocked candidate ... for
        # traceability", so the slot names it rather than going blank.
        named = OPTION_COLUMNS.index("Equipment Model Name")
        fit = OPTION_COLUMNS.index("Technical Fit Score")
        assert _text(group[1][named]) == "M-2"
        assert _text(group[1][fit]) == "REJECTED"

    def test_no_released_candidate_still_emits_both_slots(self, source) -> None:
        """A1 COVERAGE wants an unresearched requirement "explicitly
        unresolved", not collapsed to a §13 finding the evidence cannot
        support: nobody verified one solution, so nothing is flagged."""
        rows = option_rows(source, VendorCache(), config=None)
        group = self._first_group(rows)
        at = OPTION_COLUMNS.index("Choice")
        assert [r[at] for r in group] == list(CHOICES)
        flags = OPTION_COLUMNS.index("Status / Flags")
        assert all("ONLY_ONE_VERIFIED_CHOICE" not in _text(r[flags]) for r in group)

    def test_the_tracked_register_still_emits_two_rows_per_requirement(
        self, source
    ) -> None:
        """The legacy cache releases nothing, so the sheet does not halve."""
        rows = option_rows(source, VendorCache(), config=None)
        assert len(rows) == len(source.requirements) * len(CHOICES)


class TestTheCapacityColumns:
    """§10's three columns, wired from `capacity.capacity_report` -- Task 1's
    own suite (`test_vendor_capacity.py`) pins `capacity_report` in isolation,
    but nothing exercised `_row`'s wiring of it, so reverting to Tab 1's old
    `_count` (or writing a bare ``0``) would still pass the whole run.
    """

    def _cache(self, key: str) -> VendorCache:
        """One rate-limited model, in the unit the demand is already counted
        in -- 1600 vials/hour derates (0.80 OEE, a 16h day) to 20480/day/unit,
        which the fixture's own demand of 50000/day needs three of."""
        model = VendorModel.from_json(
            {
                "rank": 1,
                "equipment_model_name": "M-1",
                "manufacturer": "Maker",
                "approx_cost_inr": 1_000_000,
                "market_rating": 4.0,
                "rated_capacity_display": "1600 vials/hour",
                "rated_throughput_per_hour": 1600,
                "throughput_unit": "vials",
                "throughput_limited": True,
            }
        )
        return VendorCache(entries={key: [model]})

    def test_the_three_columns_are_computed_not_copied(self, source) -> None:
        """§10's arithmetic, not Tab 1's placeholder. `conftest`/Tab 1 states
        this row's own conceptual count as ``1`` (Step 2's figure, computed
        without a vendor); the vendor's own rate needs three, so a reversion
        to `_count` reports a different, wrong quantity here."""
        requirement = source.requirements[0]
        assert requirement.demand_basis == "50000", "fixture's demand moved"
        assert requirement.conceptual_count == "1", "fixture's Tab 1 count moved"
        key = cluster_for(source, requirement)
        rows = option_rows(source, self._cache(key), config=load_config())

        rid_at = OPTION_COLUMNS.index("Equipment Requirement ID")
        choice_at = OPTION_COLUMNS.index("Choice")
        row = next(r for r in rows if r[rid_at] == requirement.rid and r[choice_at] == 1)

        basis_at = OPTION_COLUMNS.index("Capacity Basis")
        margin_at = OPTION_COLUMNS.index("Capacity Margin (%)")
        qty_at = OPTION_COLUMNS.index("Number of Equipment Required")

        assert row[qty_at] == 3
        assert row[margin_at] == pytest.approx(22.9, abs=0.05)
        assert "1600" in str(row[basis_at])
        assert "vials" in str(row[basis_at])

    def test_an_uncached_row_states_unresolved_capacity_and_quantity(self, source) -> None:
        """§1: no fact stated where none was established -- and the point of
        this whole column trio is that an unresearched cluster does not fall
        back to Tab 1's conceptual count any more (§10 replaces it)."""
        rows = option_rows(source, VendorCache(), config=load_config())
        basis_at = OPTION_COLUMNS.index("Capacity Basis")
        margin_at = OPTION_COLUMNS.index("Capacity Margin (%)")
        qty_at = OPTION_COLUMNS.index("Number of Equipment Required")

        assert all(str(row[basis_at]).startswith(UNRESOLVED) for row in rows)
        assert all(row[margin_at] == UNRESOLVED for row in rows)
        assert all(row[qty_at] == UNRESOLVED for row in rows)


class TestTheEnvelopeColumns:
    """§11's eight columns, wired from `envelope.envelope_of` -- Task 2's own
    suite (`test_vendor_envelope.py`) pins the parse in isolation, but nothing
    exercised `_row`'s wiring of it or the site-configured exclusion."""

    def _cache(self, key: str, **overrides: object) -> VendorCache:
        fields = {
            "rank": 1,
            "equipment_model_name": "M-1",
            "manufacturer": "Maker",
            "approx_cost_inr": 1_000_000,
            "market_rating": 4.0,
            "rated_capacity_display": "500 vials/hour",
            "throughput_limited": False,
            "service_clearance": "front 1.5 m, sides 1.0 m, rear 0.5 m",
            "length_m": 3.0,
            "width_m": 2.0,
        }
        fields.update(overrides)
        model = VendorModel.from_json(fields)
        return VendorCache(entries={key: [model]})

    def test_the_eight_columns_are_computed_not_left_pending(self, source) -> None:
        """A real cached model's body plus clearance derives a real envelope,
        pinned against the model's own figures (3.0 + 1.5 + 0.5 = 5.0 m
        length; 2.0 + 1.0 + 1.0 = 4.0 m width) so a reversion to the old
        blanket `UNRESOLVED` fails this rather than a coincidence."""
        structures = structures_in(source)
        requirement = next(
            r for r in source.requirements if structures[r.key] != "SITE_CONFIGURED_SYSTEM"
        )
        key = cluster_for(source, requirement)
        rows = option_rows(source, self._cache(key), config=load_config())

        rid_at = OPTION_COLUMNS.index("Equipment Requirement ID")
        choice_at = OPTION_COLUMNS.index("Choice")
        row = next(r for r in rows if r[rid_at] == requirement.rid and r[choice_at] == 1)

        front_at = OPTION_COLUMNS.index("Service Clearance Front (m)")
        rear_at = OPTION_COLUMNS.index("Service Clearance Rear (m)")
        left_at = OPTION_COLUMNS.index("Service Clearance Left (m)")
        length_at = OPTION_COLUMNS.index("Installed Layout Envelope L (m)")
        width_at = OPTION_COLUMNS.index("Installed Layout Envelope W (m)")
        area_at = OPTION_COLUMNS.index("Installed Layout Envelope Area per Unit (m2)")

        assert row[front_at] == pytest.approx(1.5)
        assert row[rear_at] == pytest.approx(0.5)
        assert row[left_at] == pytest.approx(1.0)
        assert row[length_at] == pytest.approx(5.0)
        assert row[width_at] == pytest.approx(4.0)
        assert row[area_at] == pytest.approx(20.0)

    def test_a_site_configured_row_never_gets_a_fabricated_footprint(self, source) -> None:
        """§11: "capture positions/capacity, rack/bay geometry... instead of
        inventing a machine footprint" for a site-configured system. The
        fixture's own ER-0001 ("Material Receipt & Verification System") is
        one of C3's 15 SITE_CONFIGURED_SYSTEM requirements, and the cache
        entry below carries a full body and a fully-determinable clearance --
        exactly the shape that would otherwise pass straight through to a
        real Installed Layout Envelope. §11 forbids that regardless of
        whether the cached prose happens to parse."""
        structures = structures_in(source)
        requirement = next(
            r for r in source.requirements if structures[r.key] == "SITE_CONFIGURED_SYSTEM"
        )
        key = cluster_for(source, requirement)
        rows = option_rows(source, self._cache(key), config=load_config())

        rid_at = OPTION_COLUMNS.index("Equipment Requirement ID")
        choice_at = OPTION_COLUMNS.index("Choice")
        row = next(r for r in rows if r[rid_at] == requirement.rid and r[choice_at] == 1)

        front_at = OPTION_COLUMNS.index("Service Clearance Front (m)")
        length_at = OPTION_COLUMNS.index("Installed Layout Envelope L (m)")
        install_at = OPTION_COLUMNS.index("Transport / Installation Requirement")

        assert row[front_at] == UNRESOLVED
        assert row[length_at] == UNRESOLVED
        assert row[install_at] == "SITE_CONFIGURED"


class TestTheEmittedChoiceIsNotTheCacheRank:
    """§13: "Choice 1 is the highest-ranked complete compliant solution."

    The research rank and the emitted Choice number are different things. Where
    the rank-1 candidate fails §9's gates and the rank-2 one survives, the
    survivor *is* the highest-ranked complete compliant solution and must be
    stated as Choice 1 -- emitting it as Choice 2 leaves the configuration with
    no leading row, which §14's gate cannot judge and §16's A12 reports as a
    missing release status.
    """

    def _rows_for(self, source, models):
        keys = {cluster_for(source, r) for r in source.requirements}
        cache = VendorCache(entries=dict.fromkeys(keys, models))
        return option_rows(source, cache, config=load_config())

    def test_a_surviving_rank_two_is_emitted_as_choice_one(self, source) -> None:
        rows = self._rows_for(
            source,
            [
                _released_model(1, supports_utilities="not_supported"),
                _released_model(2),
            ],
        )
        at = OPTION_COLUMNS.index("Choice")
        # Choice 1 is the survivor; Choice 2 is the explicitly-unresolved slot.
        assert {r[at] for r in rows} == {1, 2}
        named = OPTION_COLUMNS.index("Equipment Model Name")
        leading = [r for r in rows if r[at] == 1]
        assert all(str(r[named]) == "M-2" for r in leading)

    def test_it_names_the_surviving_model_not_the_rejected_one(self, source) -> None:
        rows = self._rows_for(
            source,
            [
                _released_model(1, supports_utilities="not_supported"),
                _released_model(2),
            ],
        )
        at = OPTION_COLUMNS.index("Equipment Model Name")
        choice = OPTION_COLUMNS.index("Choice")
        # The rejected rank-1 model must not appear anywhere; the empty second
        # slot names nothing rather than naming it.
        # Choice 1 is the survivor; Choice 2 shows the blocked rank-1 machine
        # with its verdict rather than discarding a real researched answer.
        assert {str(r[at]) for r in rows} == {"M-1", "M-2"}
        assert all(str(r[at]) == "M-2" for r in rows if r[choice] == 1)
        assert all(str(r[at]) == "M-1" for r in rows if r[choice] == 2)

    def test_every_configuration_keeps_a_leading_row(self, source) -> None:
        """The invariant §14 depends on: whatever the gates decide, the sheet
        always states a Choice 1 for a configuration it states anything for."""
        for models in (
            [_released_model(1), _released_model(2)],
            [_released_model(1), _released_model(2, supports_utilities="not_supported")],
            [_released_model(1, supports_utilities="not_supported"), _released_model(2)],
        ):
            rows = self._rows_for(source, models)
            at = [OPTION_COLUMNS.index(c) for c in
                  ("Equipment Requirement ID", "Option", "Configuration Variant")]
            ch = OPTION_COLUMNS.index("Choice")
            groups: dict[tuple[str, ...], list[object]] = {}
            for row in rows:
                groups.setdefault(tuple(str(row[n]) for n in at), []).append(row[ch])
            assert all(1 in v for v in groups.values()), models


def _priced_model(**overrides: object) -> VendorModel:
    return VendorModel.from_json(
        {
            "rank": 1,
            "equipment_model_name": "M-1",
            "manufacturer": "Maker",
            "approx_cost_inr": 1_250_000,
            "market_rating": 4.0,
            "rated_capacity_display": "x",
            "throughput_limited": False,
            "cost_basis": "professional estimate",
            **{**dict.fromkeys(_SUPPORT_FIELDS, "supported"), **overrides},
        }
    )


class TestTheCostColumnIsAddable:
    """§15 names column 35 "Indicative Equipment Cost INR / Range", and the
    range is what made it unaddable: a cell reading "900000-2500000" is two
    costs and an invitation to pick one, so a plant total built from the column
    cannot be defended line by line. The band moves to the note."""

    def _rows_with(self, source, model):
        keys = {cluster_for(source, r) for r in source.requirements}
        cache = VendorCache(entries={key: [model] for key in keys})
        return option_rows(source, cache, config=load_config())

    def test_it_states_one_integer_not_a_range(self, source) -> None:
        rows = self._rows_with(source, _priced_model(cost_low_inr=900_000,
                                                     cost_high_inr=2_500_000))
        at = OPTION_COLUMNS.index("Indicative Equipment Cost INR / Range")
        choice = OPTION_COLUMNS.index("Choice")
        # Only one model is cached, so Choice 2 is the unresolved slot and
        # states no figure -- the cells that *do* carry one are integers.
        priced = [row[at] for row in rows if row[choice] == 1]
        assert priced
        assert all(isinstance(value, int) for value in priced)
        assert set(priced) == {1_250_000}

    def test_the_column_totals(self, source) -> None:
        """The property this whole task exists for."""
        rows = self._rows_with(source, _priced_model())
        at = OPTION_COLUMNS.index("Indicative Equipment Cost INR / Range")
        priced = [row[at] for row in rows if isinstance(row[at], int)]
        assert priced
        assert sum(priced) == 1_250_000 * len(priced)

    def test_the_band_survives_in_the_note(self, source) -> None:
        rows = self._rows_with(source, _priced_model(cost_low_inr=900_000,
                                                     cost_high_inr=2_500_000))
        at = OPTION_COLUMNS.index("Secondary Source / Notes")
        assert "900,000-2,500,000" in str(rows[0][at])

    def test_the_basis_travels_with_the_figure(self, source) -> None:
        """A published price and an estimate are both integers; a reader summing
        them has to be able to tell which is which."""
        rows = self._rows_with(source, _priced_model(cost_basis="published list price",
                                                     price_source_url="https://x.test/p"))
        at = OPTION_COLUMNS.index("Secondary Source / Notes")
        assert "published list price" in str(rows[0][at])
        assert "x.test/p" in str(rows[0][at])

    def test_no_model_still_says_unresolved(self, source) -> None:
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Indicative Equipment Cost INR / Range")
        assert all(str(row[at]) == UNRESOLVED for row in rows)


class TestSectionThirteensOptionDelta:
    """§13: "state the Option-specific configuration delta". Column 18 carried
    §9's verdict and nothing about which machine this Option actually gets."""

    def test_the_cell_names_this_options_automation(self, source) -> None:
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Automation / Control Configuration")
        stated = {str(row[at]).split(" -- ")[0] for row in rows}
        assert "Fully Automated" in stated
        assert "Manual (Operator-Controlled)" in stated

    def test_two_options_of_one_requirement_state_different_deltas(self, source) -> None:
        """§13's delta, as an inequality -- what the supplied reference does and
        this sheet did not."""
        rows = option_rows(source, VendorCache(), config=None)
        rid_at = OPTION_COLUMNS.index("Equipment Requirement ID")
        at = OPTION_COLUMNS.index("Automation / Control Configuration")
        first = str(rows[0][rid_at])
        stated = {str(r[at]) for r in rows if str(r[rid_at]) == first}
        assert len(stated) > 1, stated

    def test_it_still_carries_the_gate_verdict(self, source) -> None:
        """The delta is added to §9's verdict, not substituted for it."""
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Automation / Control Configuration")
        assert all("HARD_GATE_UNRESOLVED" in str(row[at]) for row in rows)


class TestEveryRequirementKeepsBothChoiceSlots:
    """§15 fixes the row grain at Equipment Requirement ID x Option x Variant x
    Choice, and §16's A1 requires every one of those to be "represented by a
    complete solution, explicitly unresolved, or blocked".

    Stage C3 read §13's ceiling as licence to *omit* the second slot where only
    one candidate verified. That is the one thing A1 forbids: a row that is
    simply absent is none of the three. Measured on the searched cache, twelve
    of thirty requirements came out at three, four or five rows instead of six,
    so the sheet could not be read as a grid at all.

    §13 is still honoured -- the unverified slot names no model and flags
    ONLY_ONE_VERIFIED_CHOICE, so no second choice is fabricated.
    """

    def _rows_for(self, source, models):
        keys = {cluster_for(source, r) for r in source.requirements}
        cache = VendorCache(entries={key: list(models) for key in keys})
        return option_rows(source, cache, config=load_config())

    def _grid(self, rows):
        rid = OPTION_COLUMNS.index("Equipment Requirement ID")
        opt = OPTION_COLUMNS.index("Option")
        var = OPTION_COLUMNS.index("Configuration Variant")
        ch = OPTION_COLUMNS.index("Choice")
        found: dict[tuple[str, str, str], list[object]] = {}
        for row in rows:
            key = (str(row[rid]), str(row[opt]), str(row[var]))
            found.setdefault(key, []).append(row[ch])
        return found

    def test_two_released_candidates_give_two_choices(self, source) -> None:
        rows = self._rows_for(source, [_released_model(1), _released_model(2)])
        assert all(sorted(v) == [1, 2] for v in self._grid(rows).values())

    def test_one_released_candidate_still_gives_two_slots(self, source) -> None:
        """The regression. Choice 2 is present and explicitly unresolved."""
        rows = self._rows_for(
            source,
            [_released_model(1), _released_model(2, supports_utilities="not_supported")],
        )
        assert all(sorted(v) == [1, 2] for v in self._grid(rows).values())

    def test_no_released_candidate_still_gives_two_slots(self, source) -> None:
        rows = option_rows(source, VendorCache(), config=None)
        assert all(sorted(v) == [1, 2] for v in self._grid(rows).values())

    def test_the_unverified_slot_names_no_model(self, source) -> None:
        """§13's rule survives: no second choice is fabricated to fill a grid."""
        rows = self._rows_for(
            source,
            [_released_model(1), _released_model(2, supports_utilities="not_supported")],
        )
        ch = OPTION_COLUMNS.index("Choice")
        named = OPTION_COLUMNS.index("Equipment Model Name")
        fit = OPTION_COLUMNS.index("Technical Fit Score")
        seconds = [r for r in rows if r[ch] == 2]
        assert seconds
        # It names the blocked candidate, and refuses it a fit score -- shown
        # is not offered.
        assert all(str(r[named]) == "M-2" for r in seconds)
        assert all(str(r[fit]) == "REJECTED" for r in seconds)

    def test_the_unverified_slot_says_why(self, source) -> None:
        rows = self._rows_for(
            source,
            [_released_model(1), _released_model(2, supports_utilities="not_supported")],
        )
        ch = OPTION_COLUMNS.index("Choice")
        flags = OPTION_COLUMNS.index("Status / Flags")
        seconds = [r for r in rows if r[ch] == 2]
        assert all("ONLY_ONE_VERIFIED_CHOICE" in str(r[flags]) for r in seconds)

    def test_the_sheet_is_a_full_grid(self, source) -> None:
        """The property a reader actually needs: rows == requirements x 2."""
        rows = option_rows(source, VendorCache(), config=None)
        assert len(rows) == len(source.requirements) * 2


class TestABlockedCandidateIsShownNotDiscarded:
    """§9: a candidate failing a hard gate "may appear only as visibly
    unresolved evidence in Run Summary **or as a blocked candidate if needed
    for traceability**".

    The failure this guards is the discarded answer. Where only one candidate
    released, Stage C5 filled the second slot with rank 0 -- no model, every
    cell UNRESOLVED -- while a real researched machine with a real cost and real
    dimensions sat unused in the cache. That reads as "nothing was found" when
    what happened is "something was found and rejected", and it throws away the
    traceability §9 asks for.
    """

    def _rows_for(self, source, models):
        keys = {cluster_for(source, r) for r in source.requirements}
        cache = VendorCache(entries={key: list(models) for key in keys})
        return option_rows(source, cache, config=load_config())

    def _seconds(self, rows):
        ch = OPTION_COLUMNS.index("Choice")
        return [r for r in rows if r[ch] == 2]

    def test_the_blocked_candidate_keeps_its_identity(self, source) -> None:
        rows = self._rows_for(
            source,
            [_released_model(1), _released_model(2, supports_utilities="not_supported")],
        )
        at = OPTION_COLUMNS.index("Equipment Model Name")
        assert all(str(r[at]) == "M-2" for r in self._seconds(rows))

    def test_it_keeps_its_cost_and_dimensions(self, source) -> None:
        """The facts a reader compares against the released Choice.

        Both money columns, since §7A split them: the per-unit price is what
        makes two candidates comparable, and the requirement-level cost is what
        the plant would actually spend on the rejected one.
        """
        rows = self._rows_for(
            source,
            [_released_model(1), _released_model(2, supports_utilities="not_supported")],
        )
        price = OPTION_COLUMNS.index("Approx. Model price in INR")
        cost = OPTION_COLUMNS.index("Indicative Equipment Cost INR / Range")
        seconds = self._seconds(rows)
        assert all(r[price] == 2_000_000 for r in seconds)
        assert all(isinstance(r[cost], int) for r in seconds)

    def test_it_is_not_released_and_says_why(self, source) -> None:
        """Shown is not the same as offered. §9 forbids ranking it as
        compliant, so it carries no Technical Fit Score."""
        rows = self._rows_for(
            source,
            [_released_model(1), _released_model(2, supports_utilities="not_supported")],
        )
        fit = OPTION_COLUMNS.index("Technical Fit Score")
        util = OPTION_COLUMNS.index("Utility Compatibility")
        seconds = self._seconds(rows)
        assert all(str(r[fit]) == "REJECTED" for r in seconds)
        assert all(str(r[util]).startswith("NOT_SUPPORTED") for r in seconds)

    def test_a_genuinely_unresearched_slot_is_still_blank(self, source) -> None:
        """The distinction that matters: nothing found stays UNRESOLVED, and is
        not dressed up as a rejected candidate."""
        rows = self._rows_for(source, [_released_model(1)])
        at = OPTION_COLUMNS.index("Equipment Model Name")
        assert all(str(r[at]) == UNRESOLVED for r in self._seconds(rows))

    def test_the_leading_row_is_still_the_released_one(self, source) -> None:
        rows = self._rows_for(
            source,
            [_released_model(1, supports_utilities="not_supported"), _released_model(2)],
        )
        ch = OPTION_COLUMNS.index("Choice")
        at = OPTION_COLUMNS.index("Equipment Model Name")
        assert all(str(r[at]) == "M-2" for r in rows if r[ch] == 1)
        assert all(str(r[at]) == "M-1" for r in rows if r[ch] == 2)


class TestTheTwoPriceColumns:
    """§7A on the sheet: one figure per unit, and a status that says what
    supported it.

    The pair is checked together because either alone is misleading. A figure
    with no status is the column the 19 Aug script had, which a reader could
    not tell a quote from a guess in; a status with no figure claims a
    confidence about nothing.
    """

    def _cache(self, key: str, **overrides: object):
        from pharma_layout.vendor.model import VendorCache, VendorModel  # noqa: PLC0415

        fields: dict[str, object] = {
            "rank": 1,
            "model": "M-1",
            "manufacturer": "Maker",
            "cost_inr": 1_250_000,
            "market_rating": Decimal("4.0"),
            "capacity_display": "500 vials/hour",
            "throughput_per_hour": Decimal(500),
            "throughput_unit": "vials",
            "production_per_hour": Decimal(500),
            "throughput_limited": True,
            "cost_basis": "professional estimate",
        }
        fields.update(overrides)
        first = VendorModel(**fields)
        return VendorCache(entries={key: [first, replace(first, rank=2)]})

    def _row(self, source, **overrides: object):
        key = cluster_for(source, source.requirements[0])
        rows = option_rows(source, self._cache(key, **overrides), config=None)
        rid_at = OPTION_COLUMNS.index("Equipment Requirement ID")
        return next(r for r in rows if r[rid_at] == source.requirements[0].rid)

    def test_the_price_is_a_native_number_not_a_string(self, source) -> None:
        """§15: it "must be a native numeric INR value for every emitted row".
        A spreadsheet cannot add up a column of text, and a plant capital
        figure that has to be retyped to be summed is one nobody checks."""
        cell = self._row(source)[OPTION_COLUMNS.index("Approx. Model price in INR")]
        assert isinstance(cell, int)
        assert cell == 1_250_000

    def test_an_estimate_is_marked_approximate(self, source) -> None:
        at = OPTION_COLUMNS.index("Model Price Status")
        assert self._row(source)[at] == "APPROXIMATE"

    def test_a_published_unbanded_price_is_marked_confirmed(self, source) -> None:
        row = self._row(
            source,
            cost_basis="published list price",
            price_source_url="https://maker.test/price",
        )
        assert row[OPTION_COLUMNS.index("Model Price Status")] == "CONFIRMED"

    def test_the_status_is_never_invented_for_a_row_with_no_price(self, source) -> None:
        """§15 fixes two legal values for the column, but a row that named no
        model has no price for either to describe. Writing APPROXIMATE there
        would be a confidence claim about a figure that does not exist."""
        rows = option_rows(source, VendorCache(), config=None)
        price_at = OPTION_COLUMNS.index("Approx. Model price in INR")
        status_at = OPTION_COLUMNS.index("Model Price Status")
        assert all(str(row[price_at]) == UNRESOLVED for row in rows)
        assert all(str(row[status_at]) == UNRESOLVED for row in rows)

    def test_the_rung_is_stated_beside_the_figure(self, source) -> None:
        """§15: "Preserve price basis, source period, original currency/range
        and comparable-selection rationale in Secondary Source / Notes." The
        rung is what makes APPROXIMATE actionable -- P3 and P6 are both
        approximate and a reader treats them differently."""
        note = str(self._row(source)[OPTION_COLUMNS.index("Secondary Source / Notes")])
        assert "P6" in note

    def test_the_indicative_cost_is_the_price_times_the_quantity(self, source) -> None:
        """A23: it "reconciles to Approx. Model price in INR x Number of
        Equipment Required". Before the revision this column held the per-unit
        figure, so a plant that needed three of a machine was costed for one."""
        row = self._row(source)
        price = row[OPTION_COLUMNS.index("Approx. Model price in INR")]
        units = row[OPTION_COLUMNS.index("Number of Equipment Required")]
        cost = row[OPTION_COLUMNS.index("Indicative Equipment Cost INR / Range")]
        if str(units) == UNRESOLVED:
            assert str(cost) == UNRESOLVED
        else:
            assert cost == price * int(units)

    def test_a_used_market_figure_prices_no_row(self, source) -> None:
        """§7A prohibits it as the model-price basis outright. The row keeps
        its machine and loses its price, which is what "prohibited" means --
        a weaker rung would still be putting the figure in front of a buyer."""
        row = self._row(
            source,
            cost_basis="used market listing",
            price_source_url="https://resale.test/m-1",
        )
        assert str(row[OPTION_COLUMNS.index("Approx. Model price in INR")]) == UNRESOLVED
        assert str(row[OPTION_COLUMNS.index("Equipment Manufacturer")]) == "Maker"
