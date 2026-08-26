"""A multi-value cell is split on the set §18 names, not on one character.

The utilities column of a real matrix reads
``Electrical 415 V/3-ph; HEPA-filtered HVAC (Grade A/B); WFI; clean steam``.
The configured separator was the comma alone and the schema capped it at one
character, so that cell came back as a single opaque token -- 65 records
produced six distinct "utilities", each of them a whole sentence. Nothing
downstream could resolve a utility class from that, which is why the bottom
utility row was a fixed list of three.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.pipeline import RunContext, generate
from pharma_layout.text import split_tokens

FIXTURE = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"
REAL = "Electrical 415 V/3-ph; oil-free compressed air ISO 8573-1 (0.22 um, filtered); vacuum"


class TestTheDelimiterIsASet:
    def test_a_single_character_behaves_as_it_always_did(self) -> None:
        assert split_tokens("a, b, c", ",") == ("a", "b", "c")

    def test_the_spec_set_splits_a_real_cell(self) -> None:
        assert split_tokens(REAL, ";|\n,") == (
            "Electrical 415 V/3-ph",
            "oil-free compressed air ISO 8573-1 (0.22 um, filtered)",
            "vacuum",
        )

    def test_a_comma_inside_brackets_is_still_protected(self) -> None:
        """The reason paren-awareness exists, and widening must not lose it."""
        assert split_tokens("a (x, y); b", ";|\n,") == ("a (x, y)", "b")

    def test_a_newline_separates(self) -> None:
        assert split_tokens("a\nb", ";|\n,") == ("a", "b")

    def test_a_vertical_bar_separates(self) -> None:
        assert split_tokens("a|b", ";|\n,") == ("a", "b")

    def test_it_works_with_paren_awareness_off_too(self) -> None:
        assert split_tokens("a;b,c", ";|\n,", paren_aware=False) == ("a", "b", "c")


class TestTheConfiguredSet:
    def test_the_pack_carries_the_spec_set(self) -> None:
        assert set(load_config().text("ingest.utility_split.delimiter")) == set(";|\n,")

    def test_the_schema_no_longer_caps_it_at_one_character(self) -> None:
        config = load_config(set_overrides=['ingest.utility_split.delimiter=";,"'])
        assert config.text("ingest.utility_split.delimiter") == ";,"


class TestWhatItUnblocks:
    def test_a_real_matrix_now_yields_resolvable_utility_tokens(
        self, tmp_path: Path
    ) -> None:
        """Six sentences became twenty-odd names §8m can classify."""
        if not FIXTURE.is_file():
            pytest.skip(f"{FIXTURE.name} is not tracked here")
        result = generate(FIXTURE, RunContext.build(load_config(), tmp_path, option="1"))
        tokens = {u for r in result.model.records for u in r.utilities}
        assert len(tokens) > 15
        # The real claim is that the split happened: no token still carries a
        # separator inside it. A length threshold would have been arbitrary --
        # "oil-free compressed air ISO 8573-1 Class 1.2.1 (0.22 um point-of-use
        # filtered)" is a legitimate 78-character utility name.
        assert not [t for t in tokens if ";" in t or "|" in t]
        assert "WFI" in tokens
