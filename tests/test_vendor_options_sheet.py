"""Step 3 §15 -- the customer-facing output workbook's columns and row grain.

The check that matters is against the committed script's own table. A list of
forty-two names typed into a test agrees with a list of forty-two names typed
into the code for exactly as long as nobody revises the specification.
"""

from __future__ import annotations

import re
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED, cluster_for, option_rows
from pharma_layout.vendor.vendors import CHOICES, VendorCache, VendorModel


def _text(cell: object) -> str:
    return "" if cell is None else str(cell).strip()


_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


def _spec_columns() -> list[str]:
    """§15's table, read out of the committed script.

    The table is two column-pairs wide -- `| 1 | Sequence Number | 2 |
    Equipment Requirement ID |` -- so the pairs are flattened and sorted by
    their stated number rather than by the order they appear on the page.
    """
    body = Path("docs/scripts/step-3-vendor-listing.md").read_text()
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
    def test_it_is_section_fifteens_forty_two_in_order(self) -> None:
        table = _spec_columns()
        assert len(table) == 42, len(table)
        assert list(OPTION_COLUMNS) == table

    def test_it_carries_the_status_flags_column_the_reference_dropped(self) -> None:
        """The supplied reference output stops at 41. §15's table does not, and
        `Status / Flags` is where every unresolved fact is named."""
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

    def test_the_columns_this_stage_cannot_decide_say_so(self, source) -> None:
        """Not blank, and not invented. C4 makes the remaining judgements; until
        then the cell names itself as open."""
        rows = option_rows(source, VendorCache(), config=None)
        for column in ("Evidence Confidence", "Facility Use Status"):
            at = OPTION_COLUMNS.index(column)
            assert all(str(row[at]) == UNRESOLVED for row in rows)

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

    def test_evidence_confidence_states_the_level(self, source) -> None:
        key = cluster_for(source, source.requirements[0])
        rows = option_rows(source, self._cache(key), config=None)
        at = OPTION_COLUMNS.index("Evidence Confidence")
        assert any(str(row[at]) == "E1" for row in rows)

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
