"""Configuration loading, merging, validation and typed access."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

import pytest

from pharma_layout.config.coherence import RULES
from pharma_layout.config.controls import _ASKED, controls, is_exposed, presets
from pharma_layout.config.loader import load_config, parse_set_override, write_project_config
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


# ------------------------------------------------------------------- controls


class TestOfferedControls:
    """What the settings page is handed, and why each part of it is true."""

    def test_a_tier_is_asked_only_where_the_packaged_value_is_a_placeholder(
        self, cfg: Any
    ) -> None:
        """`ask` marks the tiers a run is incomplete without.

        The spec conflicts somebody has to settle, and the project facts that
        print in the title block. Every other tier ships a value that is
        already right, and asking about a watermark opacity on every run is how
        a reader is taught to skim past the two questions that mattered.
        """
        asked = {g.title for g in controls(cfg) if g.ask}
        assert asked == {"Decisions", "Project"}

    def test_every_control_names_the_layer_that_answered_it(self, cfg: Any) -> None:
        """`builtin` is the page's cue that nobody has."""
        offered = [c for g in controls(cfg) for c in g.controls]
        assert offered, "no controls; the tiers must have moved"
        assert all(c.source for c in offered)
        assert all(c.source == "builtin" for c in offered), "a bare load is all packaged defaults"

    def test_a_project_file_answers_the_question_rather_than_the_page(
        self, tmp_path: Path
    ) -> None:
        """The prompt and the persistence are one mechanism, so they agree.

        A site that ships its own `layout.config.json` has already answered;
        being asked again on every run is the exact complaint this is built
        around. Nothing special-cases it -- the origin simply stops being
        `builtin`.
        """
        (tmp_path / "layout.config.json").write_text(
            json.dumps({"project": {"client": "ACME PHARMA"}}), encoding="utf-8"
        )
        answered = {
            c.key: c
            for g in controls(load_config(project_dir=tmp_path))
            for c in g.controls
            if g.ask
        }
        assert answered["project.client"].source == "project"
        assert answered["project.site"].source == "builtin", "only what the file states"

    def test_no_two_controls_are_offered_under_the_same_label(self, cfg: Any) -> None:
        """`legend.enabled` and `schedule.enabled` both read as "Enabled".

        A leaf's own name stops being a label the moment it is shown outside
        its table, and two identical labels in one list is a reviewer changing
        the wrong one. There is no way to see this from the schema, so it is
        asserted here.
        """
        labels = [c.label for g in controls(cfg) for c in g.controls]
        twice = sorted({label for label in labels if labels.count(label) > 1})
        assert twice == [], f"same label on two settings: {twice}"

    def test_a_label_is_never_written_for_a_setting_nobody_is_offered(
        self, cfg: Any
    ) -> None:
        """A typo in `_ASKED` is silent: the label is simply never used."""
        offered = {c.key for g in controls(cfg) for c in g.controls}
        assert set(_ASKED) <= offered, sorted(set(_ASKED) - offered)

    def test_every_incompatible_pair_can_be_left_from_either_side(self) -> None:
        """What lets the page settle a pair the loader can only refuse.

        Each key names the value it takes when it is the one that gives way, so
        the reviewer keeps whichever control they just touched. A resolution
        equal to the value being escaped would resolve nothing, and a missing
        one would leave the page with no answer from that side.
        """
        assert RULES, "no rules; the table must have moved"
        for rule in RULES:
            assert len(rule.forbidden) >= 2, rule.code
            assert set(rule.resolutions) == set(rule.forbidden), rule.code
            for key, escape in rule.resolutions.items():
                assert escape != rule.forbidden[key], f"{rule.code}: {key} escapes to itself"
            assert rule.because and not rule.because.endswith("."), rule.code

    def test_an_incompatible_pair_only_names_settings_the_page_offers(self) -> None:
        """The page settles these, so it has to be able to reach both halves."""
        for rule in RULES:
            for key in rule.forbidden:
                assert is_exposed(key), f"{rule.code} names the unexposed {key}"

    def test_every_escape_is_a_value_the_loader_accepts(self) -> None:
        """Applied through the same `--set` path a typed answer takes."""
        for rule in RULES:
            for key, escape in rule.resolutions.items():
                resolved = load_config(set_overrides=[f"{key}={escape}"])
                assert resolved.raw(key) == escape, f"{rule.code}: {key}"

    def test_the_forbidden_combination_is_actually_refused(self) -> None:
        """The table and the validator are one mechanism, so this must hold for
        every rule and not only the one that happened to be written first."""
        for rule in RULES:
            overrides = [f"{k}={v}" for k, v in sorted(rule.forbidden.items())]
            with pytest.raises(ConfigError) as caught:
                load_config(set_overrides=overrides)
            assert caught.value.code == rule.code

    def test_a_preset_can_only_name_settings_the_page_already_offers(self) -> None:
        """A preset is a shortcut for typing, not a second way to decide.

        A key it could set that no control shows would be the page changing
        something it never disclosed -- which is the one thing this layer is
        built to prevent.
        """
        assert presets(), "no presets; the starting points must have moved"
        for preset in presets():
            assert preset.title and preset.blurb
            assert preset.overrides, f"{preset.title} sets nothing"
            for key in preset.overrides:
                assert is_exposed(key), f"{preset.title} sets the unexposed {key}"

    def test_every_preset_value_is_one_the_loader_accepts(self) -> None:
        """Applied through the same `--set` path a typed answer takes."""
        for preset in presets():
            overrides = [
                f"{key}={'true' if value is True else 'false' if value is False else value}"
                for key, value in sorted(preset.overrides.items())
            ]
            resolved = load_config(set_overrides=overrides)
            for key, value in preset.overrides.items():
                assert resolved.raw(key) == value, f"{preset.title}: {key}"

    def test_an_answer_written_here_is_read_back_as_the_project_layer(
        self, tmp_path: Path
    ) -> None:
        """Round-trip, because the writer and the reader must be one mechanism.

        The settings page asks about anything whose value is still `builtin`;
        this is how a question stops being asked. If the two ever diverged the
        page would either nag about something already answered or report an
        answer nobody gave.
        """
        path = write_project_config(tmp_path, {"project.client": "ACME", "project.site": "HYD"})
        assert path.name == "layout.config.json"
        resolved = load_config(project_dir=tmp_path)
        assert resolved.raw("project.client") == "ACME"
        assert resolved.origin("project.site") == "project"

    def test_writing_merges_rather_than_replaces(self, tmp_path: Path) -> None:
        """A caller records one leaf without restating the table around it."""
        write_project_config(tmp_path, {"project.client": "ACME"})
        write_project_config(tmp_path, {"support_rooms.qc_max": 1})
        resolved = load_config(project_dir=tmp_path)
        assert resolved.raw("project.client") == "ACME"
        assert resolved.raw("support_rooms.qc_max") == 1

    def test_the_same_answers_produce_the_same_bytes(self, tmp_path: Path) -> None:
        """Written canonically, so a config saved twice diffs as nothing."""
        first = write_project_config(tmp_path, {"project.site": "HYD", "project.client": "ACME"})
        was = first.read_bytes()
        write_project_config(tmp_path, {"project.client": "ACME", "project.site": "HYD"})
        assert first.read_bytes() == was
        assert was.endswith(b"\n")

    def test_a_file_the_loader_could_not_read_is_never_written(self, tmp_path: Path) -> None:
        """It would break every later run of that workbook, including the one
        that would have corrected it. So the merge is validated first."""
        write_project_config(tmp_path, {"project.client": "ACME"})
        path = tmp_path / "layout.config.json"
        was = path.read_bytes()
        with pytest.raises(ConfigError) as caught:
            write_project_config(tmp_path, {"support_rooms.qc_max": 99})
        assert caught.value.code == "E-CFG-020"
        assert path.read_bytes() == was, "the refusal must leave the file alone"

    def test_the_full_facility_preset_restates_the_packaged_values(self, cfg: Any) -> None:
        """Which is what makes applying it *remove* overrides rather than add them.

        The controls drop an override equal to the default; a preset that
        spelled "full" as an empty bundle could not clear a lean one.
        """
        full = next(p for p in presets() if p.title == "Full facility")
        assert all(cfg.raw(key) == value for key, value in full.overrides.items())
