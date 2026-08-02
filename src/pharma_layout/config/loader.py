"""Discover, merge, validate and digest the configuration.

Layer order, later winning:

1. the built-in pack shipped with the package (``config/lut-v2.0.json``)
2. ``--config PATH``
3. ``layout.config.json`` auto-discovered beside the input workbook
4. ``--set dotted.key=value`` from the command line

Validation runs once, on the merged result, immediately after loading and never
mid-pipeline.  A malformed config must fail before any artifact is written --
half a package on disk is worse than none.

Auto-discovery is deliberately narrow: exactly one filename, only in the input's
own directory, never walking up the tree.  A config picked up from an
unexpected parent directory is a reproducibility bug that is very hard to see,
so the resolved layer list is always printed in the run summary.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from importlib import resources
from pathlib import Path
from typing import Any

from pharma_layout.config.merge import deep_merge, leaf_paths
from pharma_layout.config.resolved import ConfigLayer, ResolvedConfig
from pharma_layout.config.schema import validate_config
from pharma_layout.digest import canonical_json, load_json_decimal
from pharma_layout.errors import ConfigError

__all__ = [
    "BUILTIN_PACK",
    "PROJECT_CONFIG_NAME",
    "load_config",
    "parse_set_override",
    "read_config_file",
    "write_project_config",
]

BUILTIN_PACK = "lut-v2.0.json"
PROJECT_CONFIG_NAME = "layout.config.json"

_PACKAGE_CONFIG = "pharma_layout.config.packs"


def _builtin_text(name: str) -> str:
    """Read a packaged config file.

    ``importlib.resources`` rather than ``__file__`` arithmetic so the package
    works from a wheel, a zipapp or an editable install without special-casing.
    """
    try:
        return (resources.files(_PACKAGE_CONFIG) / name).read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError) as exc:
        raise ConfigError(
            "E-CFG-013",
            f"Built-in config `{name}` is missing from the installed package.",
            remediation="Reinstall pharma-layout; the distribution is incomplete.",
            context={"resource": f"{_PACKAGE_CONFIG}/{name}"},
        ) from exc


def read_config_file(path: Path) -> Mapping[str, Any]:
    """Load one config file, with Decimal-preserving number parsing."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(
            "E-CFG-014",
            f"Cannot read config file `{path}`: {exc.strerror}.",
            remediation="Check the path and permissions.",
            context={"path": str(path)},
        ) from exc
    try:
        data = load_json_decimal(text)
    except ValueError as exc:
        raise ConfigError(
            "E-CFG-015",
            f"Config file `{path}` is not valid JSON: {exc}.",
            remediation="JSON does not permit comments or trailing commas. Documentation for "
            "each key lives in the schema; run `pharmalayout config docs`.",
            context={"path": str(path)},
        ) from exc
    if not isinstance(data, Mapping):
        raise ConfigError(
            "E-CFG-016",
            f"Config file `{path}` must contain a JSON object at the top level, "
            f"got {type(data).__name__}.",
            remediation="Wrap the contents in `{ ... }`.",
            context={"path": str(path)},
        )
    return data


def parse_set_override(expr: str) -> tuple[str, Any]:
    """Parse one ``--set dotted.key=value`` expression.

    The value is parsed as JSON when it can be, so ``--set layout.max_rooms=8``
    yields an integer and ``--set gates.G14.enabled=false`` a boolean.  Anything
    that is not valid JSON is taken as a bare string, which is what makes
    ``--set project.revision=B`` work without shell quoting gymnastics.
    """
    key, sep, raw = expr.partition("=")
    if not sep or not key.strip():
        raise ConfigError(
            "E-CFG-017",
            f"Malformed --set expression {expr!r}.",
            remediation="Use --set dotted.key=value, e.g. --set layout.units_per_metre=16",
            context={"expression": expr},
        )
    key = key.strip()
    try:
        value: Any = load_json_decimal(raw)
    except ValueError:
        value = raw
    return key, value


def write_project_config(directory: Path, overrides: Mapping[str, Any]) -> Path:
    """Record answers as the project layer, so the next run does not ask again.

    This is the other half of the settings page's prompt. A value typed into
    the page is an override for one run and is forgotten; written here it
    becomes ``layout.config.json`` beside the workbook, which is layer three of
    the list at the top of this module -- picked up automatically by the next
    run, whether that run comes from the page or from the command line. The
    page then shows the row as answered rather than asking again, and it does
    so without a special case: the origin has simply stopped being ``builtin``.

    Existing content is merged into, never replaced, and keys arrive dotted so
    a caller can record one leaf without restating the table around it.

    **Validated before anything is written.** A project file the loader cannot
    read is worse than an unanswered question: it breaks every later run of
    that workbook, including the run that would have corrected it. So the
    result is merged onto the built-in pack and put through the same
    :func:`~pharma_layout.config.schema.validate_config` the loader uses, and
    the file is only written once that passes.
    """
    path = directory / PROJECT_CONFIG_NAME
    candidate: Mapping[str, Any] = read_config_file(path) if path.is_file() else {}
    for key, value in overrides.items():
        candidate = deep_merge(candidate, _nest(key, value))

    validate_config(deep_merge(load_json_decimal(_builtin_text(BUILTIN_PACK)), candidate))

    directory.mkdir(parents=True, exist_ok=True)
    # Canonical rather than `json.dumps`: it sorts keys, renders Decimals
    # without turning 0.6 into 0.5999999999999999, and is the same writer every
    # other JSON artifact goes through -- so a config saved twice is the same
    # bytes twice, and a diff between two runs shows only what changed.
    path.write_text(canonical_json(candidate, indent=2) + "\n", encoding="utf-8")
    return path


def _nest(path: str, value: Any) -> dict[str, Any]:
    """Expand ``a.b.c`` + value into ``{'a': {'b': {'c': value}}}``."""
    out: Any = value
    for part in reversed(path.split(".")):
        out = {part: out}
    if not isinstance(out, dict):  # pragma: no cover - path is never empty
        raise ConfigError(
            "E-CFG-017",
            f"Malformed --set path {path!r}.",
            remediation="Use --set dotted.key=value",
            context={"path": path},
        )
    return out


def _sub_pack(kind: str, ref: str) -> tuple[Mapping[str, Any], str]:
    """Resolve a skin / sharing-policy / conformance reference.

    A bare name selects a packaged pack; anything containing a separator or
    ending in ``.json`` is treated as a filesystem path.  This lets
    ``--skin pl-layout`` and ``--skin ./house-style.json`` both work without a
    second flag to disambiguate them.
    """
    if ref.endswith(".json") or "/" in ref or "\\" in ref:
        path = Path(ref).expanduser()
        return read_config_file(path), str(path)
    name = f"{kind}/{ref}.json"
    try:
        data = load_json_decimal(_builtin_text(name))
    except ConfigError:
        available = _list_builtin(kind)
        raise ConfigError(
            "E-CFG-018",
            f"No built-in {kind} named {ref!r}.",
            remediation=f"Available: {', '.join(available) or '(none)'}. "
            f"Or pass a path to a .json file.",
            context={"kind": kind, "requested": ref},
        ) from None
    if not isinstance(data, Mapping):
        raise ConfigError(
            "E-CFG-016",
            f"Built-in {kind} `{ref}` must be a JSON object.",
            remediation="Reinstall pharma-layout; the distribution is corrupt.",
            context={"kind": kind, "requested": ref},
        )
    return data, f"builtin:{name}"


def _list_builtin(kind: str) -> list[str]:
    try:
        root = resources.files(_PACKAGE_CONFIG) / kind
        return sorted(
            p.name.removesuffix(".json") for p in root.iterdir() if p.name.endswith(".json")
        )
    except (FileNotFoundError, ModuleNotFoundError, NotADirectoryError):
        return []


def load_config(
    *,
    config_path: Path | None = None,
    project_dir: Path | None = None,
    skin: str | None = None,
    sharing_policy: str | None = None,
    conformance: str | None = None,
    set_overrides: Sequence[str] = (),
    validate: bool = True,
) -> ResolvedConfig:
    """Build the effective configuration for one run.

    ``project_dir`` is the directory of the input workbook; when given, a
    ``layout.config.json`` there is picked up automatically.  Sub-packs (skin,
    sharing policy, conformance) merge between the explicit config file and the
    project file, so a project config can still override a skin's choices.
    """
    layers: list[ConfigLayer] = [
        ConfigLayer(
            "builtin", f"builtin:{BUILTIN_PACK}", load_json_decimal(_builtin_text(BUILTIN_PACK))
        )
    ]

    for kind, ref in (("skins", skin), ("sharing", sharing_policy), ("conformance", conformance)):
        if ref is not None:
            pack_data, pack_source = _sub_pack(kind, ref)
            layers.append(ConfigLayer(f"{kind}:{ref}", pack_source, pack_data))

    if config_path is not None:
        explicit = config_path.expanduser()
        if not explicit.is_file():
            raise ConfigError(
                "E-CFG-019",
                f"Config file `{explicit}` does not exist.",
                remediation="Check the --config path.",
                context={"path": str(explicit)},
            )
        layers.append(ConfigLayer("--config", str(explicit), read_config_file(explicit)))

    if project_dir is not None:
        candidate = project_dir / PROJECT_CONFIG_NAME
        if candidate.is_file():
            layers.append(ConfigLayer("project", str(candidate), read_config_file(candidate)))

    if set_overrides:
        merged_sets: dict[str, Any] = {}
        for expr in set_overrides:
            key, value = parse_set_override(expr)
            merged_sets = deep_merge(merged_sets, _nest(key, value))
        layers.append(ConfigLayer("--set", " ".join(set_overrides), merged_sets))

    merged: Mapping[str, Any] = {}
    provenance: dict[str, str] = {}
    for layer in layers:
        merged = deep_merge(merged, layer.data)
        for leaf in leaf_paths(layer.data):
            if leaf:
                provenance[leaf] = layer.name

    if validate:
        validate_config(merged)

    return ResolvedConfig(data=merged, provenance=provenance, layers=tuple(layers))
