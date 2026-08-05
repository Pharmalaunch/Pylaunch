"""Equipment tiers and cost ranking (Step 1 §7).

The option number a row carries is a *price* rank, not an automation rank, and
everything downstream reads it as the design tier. Getting the order wrong would
silently sell a customer the wrong facility, so what is proved here is that the
ranking follows cost, that it says so when cost and automation disagree, and
that the same volume always ranks the same way.

The tracked 147-row matrix is the reference: it holds a tier label and a unit
count for every drug, operation and option, and those figures were produced by
this script rather than by this implementation.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from pharma_layout.matrix.tiers import TIERS, inversion_note, rank

_HOURS = 16
#: A rate-limited category and a batch-sized one, for the two code paths.
_FILLING = "Powder Filling Line"
_VESSEL = "Compounding Vessel"


class TestTheRankingFollowsCost:
    def test_the_three_options_come_back_cheapest_first(self) -> None:
        priced = rank(_FILLING, Decimal(33333), _HOURS)
        assert [entry.option for entry in priced] == [
            "3 - Lowest-cost",
            "2 - Budget",
            "1 - Premium",
        ]
        prices = [entry.price for entry in priced]
        assert prices == sorted(prices)

    def test_option_three_never_costs_more_than_option_one(self) -> None:
        """§7 guarantees 3 <= 2 <= 1 for every drug, and §10(g) gates on it.
        The guarantee only holds because the label follows the price."""
        for volume in (Decimal(1), Decimal(5000), Decimal(33333), Decimal(2_000_000)):
            priced = rank(_FILLING, volume, _HOURS)
            by_option = {entry.option: entry.price for entry in priced}
            assert by_option["3 - Lowest-cost"] <= by_option["2 - Budget"]
            assert by_option["2 - Budget"] <= by_option["1 - Premium"]

    def test_price_is_the_index_times_the_unit_count(self) -> None:
        for entry in rank(_FILLING, Decimal(33333), _HOURS):
            assert entry.price == entry.tier.index * entry.units

    def test_the_cost_index_is_the_fixed_hundred_forty_ten(self) -> None:
        assert [tier.index for tier in TIERS] == [100, 40, 10]


class TestTheInversionIsNamedRatherThanHidden:
    def test_a_manual_tier_can_outrank_a_semi_automated_one_on_price(self) -> None:
        """The case §7 anticipates: manual runs slower, so it takes five units
        to do what one semi-automated line does, and five cheap units cost more
        than one middling one. On the tracked matrix this is the filling line."""
        priced = rank(_FILLING, Decimal(33333), _HOURS)
        order = [entry.tier.key for entry in priced]
        assert order == ["semi", "manual", "full"], order
        assert dict(zip(order, (e.units for e in priced), strict=True))["manual"] > 1

    def test_an_inverted_ranking_carries_a_note_and_a_plain_one_does_not(self) -> None:
        assert inversion_note(rank(_FILLING, Decimal(33333), _HOURS))
        assert not inversion_note(rank(_FILLING, Decimal(1), _HOURS))

    def test_the_note_never_claims_the_label_was_changed(self) -> None:
        """§7 forbids relabelling to make automation match the option number."""
        note = inversion_note(rank(_FILLING, Decimal(33333), _HOURS))
        assert "cost-based" in note.lower()
        assert "stands" in note


class TestUnitCounts:
    def test_units_cover_the_daily_volume_at_the_tier_rate(self) -> None:
        for entry in rank(_FILLING, Decimal(33333), _HOURS):
            if not entry.rate_limited:
                continue
            hourly = int(entry.capacity.split()[0].replace(",", ""))
            assert entry.units * hourly * _HOURS >= 33333

    def test_a_tiny_volume_still_buys_one_machine(self) -> None:
        """§7's floor: the step exists, so at least one unit does too."""
        assert all(entry.units == 1 for entry in rank(_FILLING, Decimal("0.5"), _HOURS))

    def test_batch_sized_equipment_is_one_unit_at_any_volume(self) -> None:
        """A compounding vessel is sized to the batch, not to an hourly rate,
        so dividing a daily volume by a throughput would size it to nothing."""
        for volume in (Decimal(1), Decimal(10_000_000)):
            priced = rank(_VESSEL, volume, _HOURS)
            assert {entry.units for entry in priced} == {1}
            assert all(not entry.rate_limited for entry in priced)
            assert all("Batch-sized" in entry.capacity for entry in priced)

    def test_batch_sized_equipment_still_ranks_by_automation_cost(self) -> None:
        """With one unit each, the index alone decides, so the ranking is the
        plain automation order and no inversion note is due."""
        priced = rank(_VESSEL, Decimal(50_000), _HOURS)
        assert [entry.tier.key for entry in priced] == ["manual", "semi", "full"]
        assert not inversion_note(priced)


class TestDeterminism:
    def test_the_same_volume_always_ranks_the_same_way(self) -> None:
        first = rank(_FILLING, Decimal(33333), _HOURS)
        second = rank(_FILLING, Decimal(33333), _HOURS)
        assert [(e.option, e.tier.key, e.units, e.price) for e in first] == [
            (e.option, e.tier.key, e.units, e.price) for e in second
        ]

    def test_an_unknown_category_is_batch_sized_rather_than_a_crash(self) -> None:
        """A category the rate table has never seen still has to produce three
        priced options -- Step 1 must never skip an operation (§4)."""
        priced = rank("Some Machine Nobody Has Listed", Decimal(9999), _HOURS)
        assert len(priced) == 3
        assert all(entry.units == 1 for entry in priced)

    @pytest.mark.parametrize("hours", [1, 8, 16, 24])
    def test_more_operating_hours_never_needs_more_machines(self, hours: int) -> None:
        counts = {
            entry.tier.key: entry.units for entry in rank(_FILLING, Decimal(33333), hours)
        }
        longer = {
            entry.tier.key: entry.units for entry in rank(_FILLING, Decimal(33333), hours + 1)
        }
        assert all(longer[key] <= counts[key] for key in counts)
