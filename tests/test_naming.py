"""What each artifact is called on disk."""

from __future__ import annotations

import pytest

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
