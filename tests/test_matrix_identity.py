"""Plant-level requirement identity (Step 2 §1-§4).

Nothing here reads a workbook. The unit under test is the derivation, so the
rows are tuples built in the test -- which is what lets a grouping rule be
tested against a case the tracked portfolio does not happen to contain.
"""

from __future__ import annotations

from pharma_layout.matrix.identity import source_record_ids


class TestSourceRecordIds:
    def test_one_id_per_row_in_source_order(self) -> None:
        """§1 numbers every nonblank source row exactly once, in the order it
        was read. The order is the traceability: Tab 1 cites these, and a
        reader checking a citation counts down Tab 2."""
        ids = source_record_ids([("a",), ("b",), ("c",)])
        assert ids == ("SR-000001", "SR-000002", "SR-000003")

    def test_ids_are_unique_across_a_realistic_row_count(self) -> None:
        ids = source_record_ids([(n,) for n in range(147)])
        assert len(set(ids)) == 147
        assert ids[-1] == "SR-000147"

    def test_six_digits_survive_a_portfolio_larger_than_this_one(self) -> None:
        """§0 states 1 to 300+ products. Six digits is chosen so the id does not
        change width partway down a large portfolio, which would sort wrongly
        as text."""
        ids = source_record_ids([(n,) for n in range(1000)])
        assert ids[999] == "SR-001000"
