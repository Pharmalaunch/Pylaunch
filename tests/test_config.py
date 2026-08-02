"""Configuration loading, merging, validation and typed access."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

import pytest

from pharma_layout.config.loader import load_config, parse_set_override
from pharma_layout.config.merge import apply_directives, deep_merge, leaf_paths
from pharma_layout.config.schema import validate_regex
from pharma_layout.errors import ConfigError


@pytest.fixture(scope="module")
def cfg() -> Any:
    return load_config()


# --------------------------------------------------------------------- merge


class TestDeepMerge:
    def test_mappings_merge_key_by_key(self) -> None:
        assert deep_merge({"a": {"x": 1, "y": 2}}, {"a": {"y": 9}}) == {"a": {"x": 1, "y": 9}}

    def test_scalars_replace(self) -> None:
        assert deep_merge({"a": 1}, {"a": 2}) == {"a": 2}

    def test_plain_list_replaces_wholesale(self) -> None:
        assert deep_merge({"a": [1, 2, 3]}, {"a": [9]}) == {"a": [9]}

    def test_inputs_are_not_mutated(self) -> None:
        """Layers are reused across runs and by `config diff`."""
        base = {"a": {"x": 1}}
        deep_merge(base, {"a": {"y": 2}})
        assert base == {"a": {"x": 1}}


class TestDirectives:
    RULES: ClassVar[list[dict[str, Any]]] = [
        {"id": "a", "v": 1},
        {"id": "b", "v": 2},
        {"id": "c", "v": 3},
    ]

    def test_insert_before_and_after(self) -> None:
        out = apply_directives(
            list(self.RULES),
            {
                "$insert": [
                    {"before": "b", "rule": {"id": "n1"}},
                    {"after": "c", "rule": {"id": "n2"}},
                ]
            },
            path="t",
        )
        assert [r["id"] for r in out] == ["a", "n1", "b", "c", "n2"]

    def test_replace_is_a_partial_patch(self) -> None:
        """Amending one field must not require restating the whole rule."""
        out = apply_directives(
            [{"id": "a", "v": 1, "keep": "yes"}], {"$replace": [{"id": "a", "v": 9}]}, path="t"
        )
        assert out == [{"id": "a", "v": 9, "keep": "yes"}]

    def test_disable_removes(self) -> None:
        out = apply_directives(list(self.RULES), {"$disable": ["b"]}, path="t")
        assert [r["id"] for r in out] == ["a", "c"]

    def test_application_order_is_independent_of_key_order(self) -> None:
        """replace -> disable -> insert -> prepend/append, always."""
        directives = {
            "$append": [{"id": "z"}],
            "$disable": ["a"],
            "$insert": [{"before": "c", "rule": {"id": "n"}}],
            "$replace": [{"id": "b", "v": 20}],
        }
        out = apply_directives(list(self.RULES), directives, path="t")
        assert [r["id"] for r in out] == ["b", "n", "c", "z"]
        assert out[0]["v"] == 20

    @pytest.mark.parametrize(
        ("directives", "code"),
        [
            ({"$insert": [{"before": "zz", "rule": {"id": "n"}}]}, "E-CFG-007"),
            ({"$disable": ["zz"]}, "E-CFG-007"),
            ({"$insert": [{"rule": {"id": "n"}}]}, "E-CFG-011"),
            ({"$insert": [{"before": "a", "after": "b", "rule": {"id": "n"}}]}, "E-CFG-010"),
            ({"$insert": [{"before": "a"}]}, "E-CFG-009"),
            ({"$append": [{"no_id": 1}]}, "E-CFG-006"),
            ({"$append": [{"id": "a"}]}, "E-CFG-012"),
            ({"$nope": []}, "E-CFG-008"),
        ],
    )
    def test_malformed_directives_are_rejected(self, directives: dict[str, Any], code: str) -> None:
        with pytest.raises(ConfigError) as exc:
            apply_directives(list(self.RULES), directives, path="t")
        assert exc.value.code == code

    def test_directive_on_a_non_list_is_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            deep_merge({"a": 1}, {"a": {"$disable": ["x"]}})
        assert exc.value.code == "E-CFG-005"


class TestLeafPaths:
    def test_lists_are_leaves(self) -> None:
        """Provenance answers 'which layer set this'; a per-element path for an
        ordered rule list would be invalidated by the next insert anyway."""
        assert set(leaf_paths({"a": {"b": [1, 2], "c": 3}})) == {"a.b", "a.c"}

    def test_empty_mapping_is_a_leaf(self) -> None:
        assert set(leaf_paths({"a": {}})) == {"a"}


# ---------------------------------------------------------------- ReDoS


class TestRegexSafety:
    @pytest.mark.parametrize(
        "pattern", [r"(a+)+!", r"(a*)*b", r"(a|a)+!", r"(x+x+)+y", r"(a{1,})+b"]
    )
    def test_nested_quantifiers_are_rejected(self, pattern: str) -> None:
        with pytest.raises(ConfigError) as exc:
            validate_regex(pattern, rule_id="t", where="w", timeout_ms=250)
        assert exc.value.code == "E-CFG-004"

    @pytest.mark.parametrize(
        "pattern",
        [r"(?i)grade\s*([abcd])\b", r"(?i)vessel|tank|hold", r"(?s).*", r"(?i)^\s*same\s+as\b"],
    )
    def test_ordinary_patterns_pass(self, pattern: str) -> None:
        assert validate_regex(pattern, rule_id="t", where="w", timeout_ms=250) is not None

    def test_invalid_syntax_is_reported_distinctly(self) -> None:
        with pytest.raises(ConfigError) as exc:
            validate_regex("(a", rule_id="t", where="w", timeout_ms=250)
        assert exc.value.code == "E-CFG-021"
        assert "backslash" in (exc.value.remediation or "")

    def test_every_shipped_rule_is_safe(self, cfg: Any) -> None:
        """The pack is validated on load, so reaching this line proves it."""
        assert cfg.text("meta.lookup_version") == "LUT v2.0"


# ------------------------------------------------------------ typed access


class TestTypedAccess:
    def test_integral_decimal_is_accepted_as_integer(self, cfg: Any) -> None:
        """A JSON `42.0` is integral and usable where an int is wanted.

        Asserted against a value supplied by the test rather than one from the
        pack: calibrated constants change when the spike is re-run, and a test
        that pins one is a test about the facility, not about type coercion.
        """
        local = load_config(set_overrides=["layout.units_per_metre=36.0"])
        assert local.integer("layout.units_per_metre") == 36
        assert isinstance(cfg.decimal("layout.units_per_metre"), Decimal)

    def test_fractional_decimal_is_not_truncated(self, cfg: Any) -> None:
        """`int(Decimal("1.15"))` returns 1 silently -- the exact class of
        fallback this codebase forbids."""
        with pytest.raises(ConfigError) as exc:
            cfg.integer("dimensions.max_inflation_multiple")
        assert exc.value.code == "E-CFG-002"
        assert "whole number" in exc.value.message

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("decimal", "meta.lookup_version"),
            ("integer", "meta.lookup_version"),
            ("integer", "operation_synonyms.enabled"),
            ("decimal", "operation_synonyms.enabled"),
            ("text", "project.client"),
            ("text", "zones.sequence"),
            ("flag", "layout.max_rooms_per_row"),
            ("seq", "meta.lookup_version"),
            ("mapping", "zones.sequence"),
        ],
    )
    def test_wrong_types_are_rejected(self, cfg: Any, method: str, path: str) -> None:
        with pytest.raises(ConfigError) as exc:
            getattr(cfg, method)(path)
        assert exc.value.code == "E-CFG-002"

    def test_numeric_string_is_not_coerced(self) -> None:
        """A JSON string where a number was meant is an authoring error."""
        cfg = load_config(set_overrides=['layout.units_per_metre="18"'], validate=False)
        with pytest.raises(ConfigError):
            cfg.decimal("layout.units_per_metre")

    def test_missing_key_suggests_a_near_match(self, cfg: Any) -> None:
        with pytest.raises(ConfigError) as exc:
            cfg.decimal("layout.units_per_meter")
        assert exc.value.code == "E-CFG-001"
        assert "units_per_metre" in (exc.value.remediation or "")

    def test_rules_require_ids(self, cfg: Any) -> None:
        assert all("id" in r for r in cfg.rules("vocab.zone_class.rules"))

    def test_seq_returns_an_immutable_tuple(self, cfg: Any) -> None:
        assert isinstance(cfg.seq("zones.sequence"), tuple)


# --------------------------------------------------------------- loading


class TestLoading:
    def test_builtin_pack_loads_and_validates(self, cfg: Any) -> None:
        assert cfg.text("meta.lookup_version") == "LUT v2.0"
        assert len(cfg.seq("zones.sequence")) == 10

    def test_digest_is_stable_across_loads(self) -> None:
        assert load_config().digest() == load_config().digest()

    def test_set_override_wins_and_is_attributed(self) -> None:
        cfg = load_config(set_overrides=["layout.units_per_metre=18"])
        assert cfg.decimal("layout.units_per_metre") == Decimal(18)
        assert cfg.origin("layout.units_per_metre") == "--set"
        assert cfg.origin("layout.max_rooms_per_row") == "builtin"

    def test_override_changes_the_digest(self) -> None:
        assert load_config().digest() != load_config(set_overrides=["project.revision=B"]).digest()

    @pytest.mark.parametrize(
        ("expr", "expected"),
        [("a.b=12", 12), ("a.b=false", False), ("a.b=B", "B"), ("a.b=1.5", Decimal("1.5"))],
    )
    def test_set_parsing(self, expr: str, expected: object) -> None:
        assert parse_set_override(expr)[1] == expected

    def test_malformed_set_is_rejected(self) -> None:
        with pytest.raises(ConfigError) as exc:
            parse_set_override("no-equals-sign")
        assert exc.value.code == "E-CFG-017"

    def test_project_config_is_discovered_beside_the_input(self, tmp_path: Path) -> None:
        (tmp_path / "layout.config.json").write_text('{"project": {"revision": "C"}}')
        cfg = load_config(project_dir=tmp_path)
        assert cfg.text("project.revision") == "C"
        assert cfg.origin("project.revision") == "project"

    def test_set_beats_project_file(self, tmp_path: Path) -> None:
        (tmp_path / "layout.config.json").write_text('{"project": {"revision": "C"}}')
        cfg = load_config(project_dir=tmp_path, set_overrides=["project.revision=D"])
        assert cfg.text("project.revision") == "D"

    def test_missing_config_file_is_reported(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError) as exc:
            load_config(config_path=tmp_path / "nope.json")
        assert exc.value.code == "E-CFG-019"

    def test_invalid_json_names_the_file(self, tmp_path: Path) -> None:
        bad = tmp_path / "layout.config.json"
        bad.write_text('{"a": 1,}')
        with pytest.raises(ConfigError) as exc:
            load_config(project_dir=tmp_path)
        assert exc.value.code == "E-CFG-015"

    def test_unknown_skin_lists_alternatives(self) -> None:
        with pytest.raises(ConfigError) as exc:
            load_config(skin="does-not-exist")
        assert exc.value.code == "E-CFG-018"


# ------------------------------------------------------------- validation


class TestValidation:
    @pytest.mark.parametrize(
        ("override", "code"),
        [
            ('icons.colours.rack=red"/><script>', "E-CFG-020"),
            ("card.watermark.opacity=0.9", "E-CFG-020"),
            ("layout.phase2_swap_scope=whatever", "E-CFG-020"),
            ("dimensions.room_dim_assumed_by_zone.Atrium=[5,5]", "E-CFG-023"),
            (
                'icons.recipes.flat={"parts":[{"shape":"rect","x":0,"y":0,"w":1,"h":1}]}',
                "E-CFG-022",
            ),
            (
                'vocab.pressure_regime={"$append":[{"id":"boom","pattern":"(a+)+!"}]}',
                "E-CFG-004",
            ),
            # The four-field spec card carries the Zone Class, not the process
            # zone, so it cannot honour C8=card -- the two would state the zone
            # nowhere and fail G22 on every room. Refused at load, not at draw.
            ("conformance.C8_zone_label_placement=card", "E-CFG-031"),
        ],
    )
    def test_bad_config_is_rejected(self, override: str, code: str) -> None:
        with pytest.raises(ConfigError) as exc:
            load_config(set_overrides=[override])
        assert exc.value.code == code

    def test_the_rich_card_still_takes_card_zone_placement(self) -> None:
        """The refusal is the spec card's alone: the rich card has a zone slot,
        so C8=card is the setting it was written for and must keep working."""
        cfg = load_config(
            set_overrides=[
                "card.detail_level=rich",
                "conformance.C8_zone_label_placement=card",
            ]
        )
        assert cfg.text("conformance.C8_zone_label_placement") == "card"

    def test_colour_pattern_blocks_svg_injection(self) -> None:
        """A skin must not be able to break out of an attribute in the output."""
        with pytest.raises(ConfigError):
            load_config(set_overrides=['icons.colours.rack=#fff" onload="x'])

    def test_rule_inserted_via_directive_lands_in_position(self) -> None:
        cfg = load_config(
            set_overrides=[
                'vocab.zone_class.rules={"$insert":[{"before":"single_a",'
                '"rule":{"id":"house_x","pattern":"(?i)^x$","value":"GRADE_C"}}]}'
            ]
        )
        ids = [r["id"] for r in cfg.rules("vocab.zone_class.rules")]
        assert ids[ids.index("house_x") + 1] == "single_a"


# ------------------------------------------------------------- packaging


class TestPackagedFiles:
    """Integrity of the shipped JSON, checked at the byte level.

    JSON permits duplicate keys and every parser silently keeps the last one.
    A stale placeholder left further down a file therefore shadows the real
    definition with no error anywhere -- which is exactly how a schema block
    with an `enum` came to accept any string at all. A parse that succeeds is
    not evidence that a pack says what it looks like it says.
    """

    @staticmethod
    def packs() -> list[Path]:
        root = Path(__file__).resolve().parents[1] / "src" / "pharma_layout" / "config" / "packs"
        return sorted(root.rglob("*.json"))

    def test_there_are_packs_to_check(self) -> None:
        assert self.packs(), "no packaged config found; the guard below would be vacuous"

    def test_no_object_has_a_duplicate_key(self) -> None:
        offenders: list[str] = []

        for path in self.packs():

            def note(pairs: list[tuple[str, Any]], _p: Path = path) -> dict[str, Any]:
                seen: set[str] = set()
                for key, _ in pairs:
                    if key in seen:
                        offenders.append(f"{_p.name}: {key!r}")
                    seen.add(key)
                return dict(pairs)

            json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=note)

        assert offenders == [], "duplicate JSON keys silently discard the earlier value:\n  " + (
            "\n  ".join(offenders)
        )

    def test_every_sub_pack_declares_what_it_is_for(self) -> None:
        """A policy pack a reader cannot interpret is worse than no pack."""
        for path in self.packs():
            if path.parent.name in ("sharing", "skins", "conformance"):
                data = json.loads(path.read_text(encoding="utf-8"))
                assert data.get("$comment"), f"{path.name} has no `$comment` explaining it"
