"""§8e's mandated order, and the step this build skipped.

    resolve and lock each physical equipment unit first; normalize units;
    reconcile quantity at plant level; preserve every positive non-zero vendor
    dimension exactly; construct the physical body ... then solve room geometry.
                                                                         -- §8e

The reconciliation never existed, so each half of the pipeline did its own. The
sizer deduplicated a room's records by category and footprint, per §8b -- "where
a single plant equipment requirement legitimately serves several source records,
streams or products, it is installed once and its room is designed once, at the
plant-level installed quantity". The placer modelled one body per record, per
§16a -- "for quantities greater than one, model every physical unit".

Both are the spec. Neither is all of it, and with no step between them they
disagreed by six: `R-18` on the supplied matrix was sized for one machine and
had six drawn in it, which is a 7.5 m arrangement in a 3.4 m room.

**Quantity reconciles to the maximum, not the sum.** Two rows asking for one
filler each, one per stream, are answered by one filler -- that is what sharing
a room *means*, and the sharing policy has already tested the criterion that
allows it (§8b's "the sharing drugs do not require concurrent production;
campaign scheduling is feasible"). Summing would install a second machine that
no input asked for and that the sharing decision has already ruled unnecessary.
"""

from __future__ import annotations

from decimal import Decimal

from pharma_layout.derive.reconcile import Requirement, reconcile


def req(sid: str, category: str, length: str, width: str, qty: int = 1) -> Requirement:
    return Requirement(
        sid=sid,
        category=category,
        length=Decimal(length),
        width=Decimal(width),
        qty=qty,
    )


class TestOneMachinePerRequirement:
    def test_two_rows_for_the_same_machine_become_one(self) -> None:
        out = reconcile((req("S1", "Filler", "3", "2"), req("S2", "Filler", "3", "2")))
        assert len(out) == 1

    def test_and_it_carries_both_source_rows(self) -> None:
        """A machine answering two rows must say so, or the register loses the
        link between a requirement and the thing that satisfies it."""
        out = reconcile((req("S1", "Filler", "3", "2"), req("S2", "Filler", "3", "2")))
        assert out[0].sids == ("S1", "S2")

    def test_rows_stating_different_sizes_are_different_machines(self) -> None:
        """"Recorded twice" is a claim that two rows describe one machine, and
        two rows stating different sizes refute it."""
        out = reconcile((req("S1", "Filler", "3", "2"), req("S2", "Filler", "9", "4")))
        assert len(out) == 2

    def test_a_different_category_is_a_different_machine(self) -> None:
        out = reconcile((req("S1", "Filler", "3", "2"), req("S2", "Capper", "3", "2")))
        assert len(out) == 2


class TestThePlantLevelQuantity:
    def test_it_is_the_largest_a_row_asks_for_not_the_total(self) -> None:
        out = reconcile(
            (req("S1", "Filler", "3", "2", qty=1), req("S2", "Filler", "3", "2", qty=3))
        )
        assert out[0].qty == 3

    def test_a_single_row_keeps_its_own_quantity(self) -> None:
        out = reconcile((req("S1", "Filler", "3", "2", qty=4),))
        assert out[0].qty == 4


class TestItIsDeterministic:
    def test_input_order_does_not_reach_the_output(self) -> None:
        a = reconcile((req("S2", "Filler", "3", "2"), req("S1", "Capper", "1", "1")))
        b = reconcile((req("S1", "Capper", "1", "1"), req("S2", "Filler", "3", "2")))
        assert a == b

    def test_the_lead_row_is_the_lowest_source_id(self) -> None:
        out = reconcile((req("S9", "Filler", "3", "2"), req("S2", "Filler", "3", "2")))
        assert out[0].sid == "S2"
