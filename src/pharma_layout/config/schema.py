"""Configuration validation: JSON Schema plus the checks a schema cannot express.

Validation happens once, on the merged tree, before any stage runs.  It is split
in two because the two halves fail differently:

* **Structural** -- types, required keys, enums, colour and identifier patterns.
  Delegated to JSON Schema, which also carries the ``description`` of every key
  and so doubles as the source for the generated config reference.  That is
  deliberate: documentation living anywhere else can drift from validation.

* **Semantic** -- constraints that span keys.  A regex that compiles but
  backtracks catastrophically; an icon recipe with one primitive where the spec
  requires at least two; a zone named in a dimension table but absent from the
  zone sequence.  These are the errors that would otherwise surface hundreds of
  lines into a run, with a stack trace instead of a config path.

The `number` type is redefined to accept :class:`~decimal.Decimal`, because
config is parsed with ``parse_float=Decimal`` and stock JSON Schema would
otherwise reject every fractional value in the file.
"""

from __future__ import annotations

import re
import signal
import time
from collections.abc import Mapping, Sequence
from decimal import Decimal
from functools import lru_cache
from importlib import resources
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.validators import extend

from pharma_layout.digest import load_json_decimal
from pharma_layout.errors import ConfigError

__all__ = ["load_schema", "validate_config", "validate_regex"]

_SCHEMA_RESOURCE = ("pharma_layout.config.packs", "lut.schema.json")

# A pattern that needs longer than this on a hostile input is treated as a
# denial-of-service risk rather than a slow rule: config can come from a shared
# house-style file, and a matrix cell can be thousands of characters.
_DEFAULT_REGEX_TIMEOUT_MS = 250

# Probes must FAIL to match.  This is the subtle part: catastrophic backtracking
# happens on rejection, not acceptance.  Against `(a+)+!` the string
# "aaaa...a!" matches in microseconds because the first greedy path succeeds --
# it is the *absence* of the terminator that forces the engine to try every
# partition of the run.  A probe ending in the character the pattern wants is
# therefore no probe at all.
#
# Two sizes.  When a real timeout is available the probe can be long, because a
# pathological pattern is interrupted rather than waited out.  Without one, the
# probe must be short enough that even exponential behaviour finishes: 2**20
# backtracks costs roughly 40 ms, which is still an order of magnitude above any
# linear pattern and so remains detectable by elapsed time alone.
_PROBE_LEN_GUARDED = 40
_PROBE_LEN_UNGUARDED = 20

# Nested quantifiers -- (a+)+, (a*)*, (a+)* and the alternation form (a|a)+ --
# are the shapes that blow up.  Catching them statically is free and works even
# where timing is too noisy to trust, so it runs first.
_NESTED_QUANTIFIER = re.compile(
    r"""
    \(                    # a group
    (?!\?[:=!<])          # not a non-capturing / lookaround prefix we can ignore
    [^()]*                # its body, no nesting
    (?: [+*]              #   containing a quantifier
      | \{\d+,\}          #   or an open-ended repetition
      | \|                #   or an alternation of overlapping branches
    )
    [^()]*
    \)
    \s*
    (?: [+*] | \{\d+,\} ) # ...and the group itself repeated unboundedly
    """,
    re.VERBOSE,
)


def _is_number(_checker: object, instance: object) -> bool:
    return isinstance(instance, int | float | Decimal) and not isinstance(instance, bool)


def _is_integer(_checker: object, instance: object) -> bool:
    if isinstance(instance, bool):
        return False
    if isinstance(instance, int):
        return True
    return isinstance(instance, Decimal) and instance == instance.to_integral_value()


_TYPE_CHECKER = Draft202012Validator.TYPE_CHECKER.redefine("number", _is_number).redefine(
    "integer", _is_integer
)

# `jsonschema.validators.extend` is untyped upstream; the result is a validator
# class, which is all we rely on.
_Validator: Any = extend(  # type: ignore[no-untyped-call]
    Draft202012Validator, type_checker=_TYPE_CHECKER
)


@lru_cache(maxsize=1)
def load_schema() -> Mapping[str, Any]:
    """Load the packaged JSON Schema."""
    package, name = _SCHEMA_RESOURCE
    try:
        text = (resources.files(package) / name).read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError) as exc:
        raise ConfigError(
            "E-CFG-013",
            "The configuration schema is missing from the installed package.",
            remediation="Reinstall pharma-layout; the distribution is incomplete.",
            context={"resource": f"{package}/{name}"},
        ) from exc
    schema = load_json_decimal(text)
    if not isinstance(schema, Mapping):
        raise ConfigError(
            "E-CFG-013",
            "The configuration schema is not a JSON object.",
            remediation="Reinstall pharma-layout; the distribution is corrupt.",
            context={"resource": f"{package}/{name}"},
        )
    return schema


def validate_config(data: Mapping[str, Any]) -> None:
    """Validate a merged configuration tree, raising on the first problem."""
    _validate_structure(data)
    _validate_semantics(data)


def _validate_structure(data: Mapping[str, Any]) -> None:
    validator = _Validator(load_schema())
    errors = sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    if not errors:
        return
    first = errors[0]
    path = ".".join(str(p) for p in first.absolute_path) or "(root)"
    extra = f" (+{len(errors) - 1} more)" if len(errors) > 1 else ""
    raise ConfigError(
        "E-CFG-020",
        f"Configuration is invalid at `{path}`: {first.message}{extra}.",
        remediation="Run `pharmalayout config docs` for the reference, or "
        "`pharmalayout config show --resolved` to see the merged tree.",
        context={
            "path": path,
            "schema_rule": first.validator,
            "other_errors": len(errors) - 1,
        },
    )


class _RegexTimeout(Exception):
    pass


def validate_regex(pattern: str, *, rule_id: str, where: str, timeout_ms: int) -> re.Pattern[str]:
    """Compile a config-supplied regex and reject one that backtracks pathologically.

    Config patterns are matched against equipment names and grade strings that
    can be thousands of characters long, and the config itself may be a shared
    house-style file rather than something the operator wrote.  A pattern like
    ``(a+)+!`` compiles fine and then hangs the process.  Python has no regex
    timeout, so the pattern is run against an adversarial probe under a SIGALRM
    guard.

    ``signal.setitimer`` is only available on the main thread of a POSIX
    process.  Elsewhere the probe still runs, bounded by wall clock afterwards,
    which catches a slow pattern one run late rather than never.
    """
    try:
        compiled = re.compile(pattern)
    except re.error as exc:
        raise ConfigError(
            "E-CFG-021",
            f"Rule {rule_id!r} at `{where}` has an invalid regular expression: {exc}.",
            remediation="Fix the pattern. Remember JSON requires backslashes to be doubled: "
            r'write "\\s" for \s.',
            context={"rule_id": rule_id, "path": where, "pattern": pattern},
        ) from exc

    if _NESTED_QUANTIFIER.search(pattern):
        raise ConfigError(
            "E-CFG-004",
            f"Rule {rule_id!r} at `{where}` contains a nested unbounded quantifier.",
            remediation="Shapes like (a+)+, (a*)* or (a|a)+ make the engine try every partition "
            "of the input and take exponential time to reject a near-miss. Rewrite the group "
            "with a single quantifier, or make the inner one bounded, e.g. (a{1,8})+.",
            context={"rule_id": rule_id, "path": where, "pattern": pattern},
        )

    def _fire(_signum: int, _frame: object) -> None:
        raise _RegexTimeout

    guarded = False
    previous = None
    try:
        previous = signal.signal(signal.SIGALRM, _fire)
        signal.setitimer(signal.ITIMER_REAL, timeout_ms / 1000.0)
        guarded = True
    except (AttributeError, ValueError):
        # Not the main thread, or not POSIX. CPython's regex engine does honour
        # signals mid-match, so where the alarm is available it is a real
        # ceiling; where it is not, the shorter probe keeps the fallback
        # wall-clock check bounded.
        pass

    run = _PROBE_LEN_GUARDED if guarded else _PROBE_LEN_UNGUARDED
    probes = ("a" * run, "a" * run + "!", "ab" * (run // 2), "0" * run + "Z")

    started = time.monotonic()
    try:
        for probe in probes:
            compiled.search(probe)
    except _RegexTimeout:
        raise ConfigError(
            "E-CFG-004",
            f"Rule {rule_id!r} at `{where}` did not finish within {timeout_ms} ms on a "
            f"{run}-character input.",
            remediation="The pattern backtracks catastrophically. Rewrite it, or raise "
            "`limits.regex_timeout_ms` if the cost is genuinely justified.",
            context={"rule_id": rule_id, "path": where, "pattern": pattern},
        ) from None
    finally:
        if guarded:
            signal.setitimer(signal.ITIMER_REAL, 0)
            if previous is not None:
                signal.signal(signal.SIGALRM, previous)

    elapsed_ms = (time.monotonic() - started) * 1000
    if not guarded and elapsed_ms > timeout_ms:
        raise ConfigError(
            "E-CFG-004",
            f"Rule {rule_id!r} at `{where}` took {elapsed_ms:.0f} ms on {run}-character inputs.",
            remediation="The pattern backtracks badly. Rewrite it, or raise "
            "`limits.regex_timeout_ms`.",
            context={"rule_id": rule_id, "path": where, "pattern": pattern},
        )
    return compiled


def _walk_rule_lists(data: Mapping[str, Any], prefix: str = "") -> list[tuple[str, Sequence[Any]]]:
    """Find every list of id-bearing objects in the tree."""
    found: list[tuple[str, Sequence[Any]]] = []
    for key, value in sorted(data.items(), key=lambda kv: str(kv[0])):
        path = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, Mapping):
            found.extend(_walk_rule_lists(value, path))
        elif isinstance(value, Sequence) and not isinstance(value, str | bytes):
            items = list(value)
            if items and all(isinstance(i, Mapping) and "id" in i for i in items):
                found.append((path, items))
    return found


def _validate_semantics(data: Mapping[str, Any]) -> None:
    timeout_ms = _int_at(data, "limits.regex_timeout_ms", _DEFAULT_REGEX_TIMEOUT_MS)

    for path, rules in _walk_rule_lists(data):
        seen: dict[str, int] = {}
        for i, rule in enumerate(rules):
            rid = str(rule["id"])
            if rid in seen:
                raise ConfigError(
                    "E-CFG-012",
                    f"Duplicate rule id {rid!r} at `{path}` (positions {seen[rid]} and {i}).",
                    remediation="Rule ids must be unique within a list; a duplicate makes "
                    "$replace and $disable ambiguous.",
                    context={"path": path, "id": rid},
                )
            seen[rid] = i
            pattern = rule.get("pattern")
            if isinstance(pattern, str):
                validate_regex(pattern, rule_id=rid, where=path, timeout_ms=timeout_ms)

    _validate_recipes(data)
    _validate_zone_coverage(data)
    _validate_card_zone_placement(data)


def _validate_recipes(data: Mapping[str, Any]) -> None:
    """Enforce the spec's multi-primitive rule at load time.

    A pictogram or watermark drawn as one unstyled rectangle fails the
    Illustrated Presentation and Watermark Coverage gates identically to a
    missing one.  Catching it here turns a late gate failure into a config
    error that names the recipe.
    """
    recipes = data.get("icons", {}).get("recipes", {})
    if not isinstance(recipes, Mapping):
        return
    for name, recipe in sorted(recipes.items(), key=lambda kv: str(kv[0])):
        if not isinstance(recipe, Mapping):
            continue
        parts = recipe.get("parts", [])
        minimum = int(recipe.get("min_primitives", 2))
        count = _count_primitives(parts)
        if count < minimum:
            raise ConfigError(
                "E-CFG-022",
                f"Icon recipe {name!r} draws {count} primitive(s); at least {minimum} required.",
                remediation="A single unstyled rectangle or circle never satisfies a pictogram "
                "or watermark requirement. Add a second shape, or lower `min_primitives` if "
                "this recipe is genuinely exempt.",
                context={"recipe": name, "primitives": count, "min_primitives": minimum},
            )


def _count_primitives(parts: object) -> int:
    """Count drawn shapes, expanding ``repeat`` groups to their real count."""
    if not isinstance(parts, Sequence) or isinstance(parts, str | bytes):
        return 0
    total = 0
    for part in parts:
        if not isinstance(part, Mapping):
            continue
        if part.get("shape") == "repeat":
            count = part.get("count", 1)
            total += int(count) if isinstance(count, int | Decimal) else 1
        else:
            total += 1
    return total


def _validate_card_zone_placement(data: Mapping[str, Any]) -> None:
    """The four-field spec card carries the Zone Class, not the process zone.

    §16's card states Room number, name, dimensions and Zone Class -- the
    cleanliness grade. The process zone (§13a: Warehouse, Core Aseptic, ...) it
    has no slot for, so under the spec card the zone can only be stated by a run
    header. `conformance.C8_zone_label_placement` set to `card` asks each card to
    carry the zone instead and draws no headers -- which the rich card obeys with
    its ZONE_LABEL field, but the spec card cannot. The two together state the
    process zone nowhere, and every room then fails the Zone Run Coverage gate
    (G22) after the whole package is drawn.

    Refuse the pair here, naming both keys, for the same reason
    :func:`_validate_recipes` does: a coherent config error at load time is worth
    more than a blocking gate failure on a package already written to disk.
    """
    if _at(data, "card.detail_level") != "spec":
        return
    if _at(data, "conformance.C8_zone_label_placement") != "card":
        return
    raise ConfigError(
        "E-CFG-031",
        "`card.detail_level` is `spec` and `conformance.C8_zone_label_placement` is `card`, "
        "but the four-field spec card carries the Zone Class (cleanliness grade), not the "
        "process zone -- so under it the process zone would be stated nowhere on the drawing.",
        remediation="Leave `conformance.C8_zone_label_placement` at `run_header` (the default: "
        "the zone is named once over each run of same-zone rooms), or set `card.detail_level` "
        "to `rich`, whose larger card carries the process zone on every room.",
        context={"card.detail_level": "spec", "conformance.C8_zone_label_placement": "card"},
    )


def _validate_zone_coverage(data: Mapping[str, Any]) -> None:
    """Every zone used as a lookup key must exist in the canonical zone sequence."""
    zones = data.get("zones", {})
    sequence = zones.get("sequence") if isinstance(zones, Mapping) else None
    if not isinstance(sequence, Sequence) or isinstance(sequence, str):
        return
    known = {str(z) for z in sequence}

    for path in ("dimensions.room_dim_assumed_by_zone", "zones.codes", "zones.short_labels"):
        table = _at(data, path)
        if not isinstance(table, Mapping):
            continue
        unknown = sorted(set(map(str, table)) - known)
        if unknown:
            raise ConfigError(
                "E-CFG-023",
                f"`{path}` names zone(s) absent from `zones.sequence`: {', '.join(unknown)}.",
                remediation="Add them to `zones.sequence`, or correct the spelling. The zone "
                "sequence is the single source of truth for which zones exist.",
                context={"path": path, "unknown": unknown},
            )
        missing = sorted(known - set(map(str, table)))
        if missing:
            raise ConfigError(
                "E-CFG-024",
                f"`{path}` has no entry for zone(s): {', '.join(missing)}.",
                remediation="Every zone in `zones.sequence` needs an entry here, or a room "
                "assigned to it would have no value to read.",
                context={"path": path, "missing": missing},
            )


def _at(data: Mapping[str, Any], path: str) -> Any:
    node: Any = data
    for part in path.split("."):
        if not isinstance(node, Mapping) or part not in node:
            return None
        node = node[part]
    return node


def _int_at(data: Mapping[str, Any], path: str, fallback: int) -> int:
    """Read an integer during validation, before a ResolvedConfig exists.

    The fallback is not a silent domain default -- it only covers the window
    where the schema has not yet confirmed the key is present, and the schema
    requires it, so a real config always supplies the value.
    """
    value = _at(data, path)
    if isinstance(value, bool) or value is None:
        return fallback
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        return int(value)
    return fallback
