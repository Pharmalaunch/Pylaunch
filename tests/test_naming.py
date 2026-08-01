"""What each artifact is called on disk."""

from __future__ import annotations

import pytest

from pharma_layout.config.controls import split_settings, uppercase_keys
from pharma_layout.config.loader import load_config
from pharma_layout.naming import artifact_name, name_token


def cfg(**over: str):
    return load_config(set_overrides=[f"{k}={v}" for k, v in over.items()])


class TestNameToken:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Arvind Pharma Ltd", "ARVIND_PHARMA_LTD"),
            ("P Lakshmi", "P_LAKSHMI"),
            ("  spaced  out  ", "SPACED_OUT"),
            ("Acme & Co., Inc.", "ACME_CO_INC"),
            ("Rev-2/B", "REV_2_B"),
            ("A", "A"),
        ],
    )
    def test_punctuation_becomes_one_separator(self, raw: str, expected: str) -> None:
        assert name_token(raw) == expected

    @pytest.mark.parametrize("raw", [None, "", "   ", "---", "&&&"])
    def test_nothing_in_gives_nothing_out(self, raw: object) -> None:
        """An absent field must vanish rather than leave a gap in the name."""
        assert name_token(raw) == ""


class TestArtifactName:
    def test_the_documented_shape(self) -> None:
        config = cfg(**{"project.client": '"Arvind"', "project.drawn_by": '"PL"'})
        assert artifact_name(config, "model", ".json") == "MODEL_ARVIND_PL(A).json"
        assert artifact_name(config, "validation", ".json") == "VALIDATION_ARVIND_PL(A).json"
        assert artifact_name(config, "file2", ".svg") == "FLOOR_PLAN_ARVIND_PL(A).svg"

    def test_an_empty_field_is_skipped_not_left_as_a_gap(self) -> None:
        config = cfg(**{"project.client": "null", "project.drawn_by": '"PL"'})
        assert artifact_name(config, "model", ".json") == "MODEL_PL(A).json"

    def test_every_field_empty_still_names_the_file(self) -> None:
        """A run before the project section is filled in must still produce one."""
        config = cfg(**{"project.client": "null", "project.drawn_by": '""'})
        assert artifact_name(config, "model", ".json") == "MODEL(A).json"

    def test_no_revision_leaves_the_brackets_off(self) -> None:
        config = cfg(
            **{"project.client": '"Arvind"', "project.drawn_by": '""', "project.revision": '""'}
        )
        assert artifact_name(config, "model", ".json") == "MODEL_ARVIND.json"

    def test_the_extension_always_survives(self) -> None:
        """The web app lists artifacts by suffix and finds the drawing by `.svg`."""
        config = cfg(**{"project.client": "null", "project.drawn_by": '""'})
        for kind, suffix in (("model", ".json"), ("validation", ".json"), ("file2", ".svg")):
            assert artifact_name(config, kind, suffix).endswith(suffix)

    def test_an_unknown_kind_is_refused(self) -> None:
        with pytest.raises(KeyError):
            artifact_name(load_config(), "file7", ".pdf")


class TestSettingsTakeCapitals:
    """The sheet is set in capitals, so the form that fills it is too.

    A value typed in lower case was displayed in upper everywhere it appeared --
    title block, register, and now the filename -- while `model.json` and the
    config digest kept what was typed. The form and the values disagreed about
    what the project is called.
    """

    def test_project_text_fields_are_marked_for_capitals(self) -> None:
        keys = uppercase_keys(load_config())
        assert "project.client" in keys
        assert "project.drawn_by" in keys
        assert "project.revision" in keys

    def test_a_choice_or_a_number_is_not(self) -> None:
        """Only free text. Uppercasing an enum value would stop it matching."""
        keys = uppercase_keys(load_config())
        assert "card.height_mode" not in keys
        assert "layout.units_per_metre" not in keys
        assert "dimensions.honour_stated_quantity" not in keys

    def test_a_pack_written_as_typed_leaves_them_alone(self) -> None:
        relaxed = load_config(set_overrides=['format.text_case="as_written"'])
        assert uppercase_keys(relaxed) == frozenset()

    def test_the_server_cases_what_the_page_sends(self) -> None:
        """The page cases as you type; this is what makes it a rule.

        A value can arrive from something other than the page, and the two must
        not store different things.
        """
        _, values = split_settings(
            {"project.client": "arvind pharma", "project.drawn_by": "p lakshmi"},
            uppercase=uppercase_keys(load_config()),
        )
        assert values == {"project.client": "ARVIND PHARMA", "project.drawn_by": "P LAKSHMI"}

    def test_without_the_set_nothing_is_cased(self) -> None:
        _, values = split_settings({"project.client": "arvind"})
        assert values == {"project.client": "arvind"}

    def test_a_lower_case_client_still_names_the_file_in_capitals(self) -> None:
        """End to end: what is typed, what is stored, what is written."""
        _, values = split_settings(
            {"project.client": "arvind"}, uppercase=uppercase_keys(load_config())
        )
        client = values["project.client"]
        config = cfg(**{"project.client": f'"{client}"', "project.drawn_by": '"PL"'})
        assert config.text("project.client") == "ARVIND"
        assert artifact_name(config, "model", ".json") == "MODEL_ARVIND_PL(A).json"
