"""Where a bound revision lives, and what makes it the same revision twice.

The store is content-addressed, so the question "is this the script we ran
under?" is answered by a digest rather than by a filename and a memory.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from pharma_layout.errors import InstructionError
from pharma_layout.instructions import store as store_mod
from pharma_layout.instructions.store import InstructionStore

REPO = Path(__file__).resolve().parents[2]
STEP3 = REPO / "docs" / "scripts" / "step-3-vendor-listing.docx"
AT = dt.datetime(2026, 8, 25, 9, 30, tzinfo=dt.UTC)


@pytest.fixture
def store(tmp_path: Path) -> InstructionStore:
    return InstructionStore(tmp_path)


class TestBindingIsContentAddressed:
    def test_the_same_bytes_twice_are_one_revision(self, store: InstructionStore) -> None:
        data = STEP3.read_bytes()
        first = store.bind("step-3", data, filename="a.docx", at=AT)
        second = store.bind("step-3", data, filename="renamed.docx", at=AT)
        assert first.revision == second.revision
        assert len(store.revisions("step-3")) == 1

    def test_different_bytes_are_different_revisions(self, store: InstructionStore) -> None:
        first = store.bind("step-3", STEP3.read_bytes(), filename="a.docx", at=AT)
        edited = STEP3.read_bytes() + b"\x00"
        second = store.bind("step-3", edited, filename="a.docx", at=AT)
        assert first.revision != second.revision
        assert len(store.revisions("step-3")) == 2

    def test_binding_moves_the_pointer(self, store: InstructionStore) -> None:
        store.bind("step-3", STEP3.read_bytes(), filename="a.docx", at=AT)
        second = store.bind("step-3", STEP3.read_bytes() + b"\x00", filename="a.docx", at=AT)
        assert store.bound("step-3").revision == second.revision


class TestTheFallback:
    def test_an_unbound_slot_resolves_to_the_packaged_extraction(
        self, store: InstructionStore
    ) -> None:
        """A fresh install reports the committed revision, never 'unknown'."""
        bound = store.bound("step-3")
        assert bound.source == "packaged"
        assert bound.markdown.startswith("<!--")

    def test_a_session_with_no_instructions_tree_still_answers(self, tmp_path: Path) -> None:
        """Nothing is created on read. An old session directory keeps working."""
        fresh = InstructionStore(tmp_path / "never-used")
        assert fresh.bound("step-5").source == "packaged"
        assert not (tmp_path / "never-used").exists()

    def test_step_four_is_honestly_unbound(self, store: InstructionStore) -> None:
        """No script is committed for the SOP set, and the store says so."""
        bound = store.bound("step-4")
        assert bound.source == "unbound"
        assert bound.revision == ""
        assert bound.markdown == ""


class TestReverting:
    def test_a_previous_revision_can_be_bound_again(self, store: InstructionStore) -> None:
        """A bad upload must not require finding the old file again."""
        first = store.bind("step-3", STEP3.read_bytes(), filename="a.docx", at=AT)
        store.bind("step-3", STEP3.read_bytes() + b"\x00", filename="b.docx", at=AT)
        store.rebind("step-3", first.revision)
        assert store.bound("step-3").revision == first.revision

    def test_reverting_to_a_revision_that_was_never_bound_is_refused(
        self, store: InstructionStore
    ) -> None:
        with pytest.raises(InstructionError) as caught:
            store.rebind("step-3", "deadbeefcafe")
        assert "deadbeefcafe" in str(caught.value)


class TestWhatIsRecorded:
    def test_the_revision_carries_what_a_reviewer_needs(self, store: InstructionStore) -> None:
        record = store.bind("step-3", STEP3.read_bytes(), filename="Step 3 latest.docx", at=AT)
        assert record.slot_id == "step-3"
        assert record.filename == "Step 3 latest.docx"
        assert record.bytes == STEP3.stat().st_size
        assert record.bound_at == AT
        assert record.sha256.startswith(record.revision)
        assert record.sections > 0

    def test_an_upload_for_another_slot_is_recorded_not_refused(
        self, store: InstructionStore
    ) -> None:
        """The author may retitle. The store notices; it does not argue."""
        record = store.bind("step-5", STEP3.read_bytes(), filename="oops.docx", at=AT)
        assert record.looks_like == "step-3"
        assert store.bound("step-5").revision == record.revision


class TestTheStoreHasNoClock:
    def test_the_timestamp_is_an_argument(self) -> None:
        """§1c bans a wall-clock dependency; the guard bans a clock in a stage."""
        source = (
            Path(store_mod.__file__).read_text(encoding="utf-8")
        )
        for banned in ("datetime.now", "datetime.utcnow", "time.time", "time.now"):
            assert banned not in source, banned
