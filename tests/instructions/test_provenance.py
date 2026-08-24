"""Which instruction revision a run executed under, recorded where it can be checked.

§1f makes the specification version part of every output's identity block. The
half of that this delivers is the version: an artifact that cannot name the
document it came from cannot be checked against that document afterwards.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.instructions.store import InstructionStore

REPO = Path(__file__).resolve().parents[2]
STEP5 = REPO / "docs" / "scripts" / "step-5-facility-generator.docx"
AT = dt.datetime(2026, 8, 25, 9, 30, tzinfo=dt.UTC)


class TestTheStamp:
    def test_an_unbound_slot_records_nothing(self, tmp_path: Path) -> None:
        """Running on the committed extraction is the ordinary case.

        `meta.spec_version` already identifies it, so a digest here would be
        noise. A value in this field means one thing: somebody bound a document
        on this machine and this artifact came from it.
        """
        assert InstructionStore(tmp_path).stamp("step-5") == ""

    def test_a_bound_slot_records_its_revision(self, tmp_path: Path) -> None:
        store = InstructionStore(tmp_path)
        record = store.bind("step-5", STEP5.read_bytes(), filename="s5.docx", at=AT)
        assert store.stamp("step-5") == record.revision

    def test_reverting_moves_the_stamp_back(self, tmp_path: Path) -> None:
        store = InstructionStore(tmp_path)
        first = store.bind("step-5", STEP5.read_bytes(), filename="a.docx", at=AT)
        store.bind("step-5", STEP5.read_bytes() + b"\x00", filename="b.docx", at=AT)
        store.rebind("step-5", first.revision)
        assert store.stamp("step-5") == first.revision


class TestItReachesTheConfig:
    def test_the_default_is_empty(self) -> None:
        assert load_config().text("meta.instruction_revision") == ""

    def test_an_override_is_carried(self) -> None:
        config = load_config(set_overrides=['meta.instruction_revision="abc123def456"'])
        assert config.text("meta.instruction_revision") == "abc123def456"

    def test_a_changed_instruction_changes_the_config_digest(self) -> None:
        """Which is what makes an artifact drawn under the old one detectable.

        `lookup_digest` on the model is this digest, so a package produced under
        a superseded script no longer matches the configuration in force.
        """
        plain = load_config()
        bound = load_config(set_overrides=['meta.instruction_revision="abc123def456"'])
        assert plain.digest() != bound.digest()

    def test_the_schema_refuses_a_non_string(self) -> None:
        from pharma_layout.errors import ConfigError  # noqa: PLC0415

        with pytest.raises(ConfigError):
            load_config(set_overrides=["meta.instruction_revision=7"])


class TestItReachesTheModel:
    def test_the_field_is_on_the_model_and_in_its_summary(self) -> None:
        from pharma_layout.model.fdm import FacilityDataModel  # noqa: PLC0415

        assert "instruction_revision" in FacilityDataModel.__dataclass_fields__

    def test_derive_stamps_it_from_the_configuration(self) -> None:
        source = (
            REPO / "src" / "pharma_layout" / "derive" / "facility.py"
        ).read_text(encoding="utf-8")
        assert 'instruction_revision=config.text("meta.instruction_revision")' in source
