"""The settings a reviewer is offered, assembled from data rather than authored.

A settings page is a second description of the configuration, and a second
description drifts. So none of this is written out by hand: each control is
built from the JSON Schema (its type, its allowed values, and the prose saying
what it is for) joined to the assumption ledger (why the current value was
chosen, which section of the spec it answers to, and whether a reviewer has
signed it off). Both already exist, both are already CI-enforced, and a control
for a key the engine does not read cannot be constructed.

**Three tiers, because a hundred and forty controls is not an interface.** The
ledger registers every value the generator decided for itself. Most are
engineering constants a reviewer will never touch -- a buffer area, a footprint
formula. A few change the building. The tiers are declared here, in one list, so
the question "what does a client actually get asked?" has a single answer that
can be read in ten seconds.

**What is not offered is as deliberate as what is.** A key absent from
``EXPOSED`` is still configurable through a config file or ``--set``; it is
simply not put in front of somebody who has not asked for it. Nothing here can
weaken a gate, and nothing here is a place where a value can be entered that the
schema would not already accept -- the same validation runs whether a value
arrives from this page or from the command line.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from pharma_layout.config.assumptions import load_ledger
from pharma_layout.config.resolved import ResolvedConfig
from pharma_layout.config.schema import load_schema

__all__ = ["Control", "Group", "Preset", "controls", "is_exposed", "presets", "uppercase_keys"]

#: Tier 1. Each of these changes what gets built, and a client will have a view.
#:
#: Only the conflicts that are genuinely open belong here -- both readings draw a
#: valid sheet and the reviewer chooses. `C1`, `C4`, `C6` and `C7` were dropped:
#: each is a spec conflict the tool decided permanently, because the alternative
#: fails a gate, pixelates, breaks doors, or is not implemented. Offered as a
#: radio it was a dead toggle -- the pipeline never read the value, yet a choice
#: still landed in the config digest, so the run's record could disagree with
#: its drawing. Their schema enums are now single-valued, so the discarded
#: reading is a config error rather than a silent no-op, and the decision and
#: its reasoning stay disclosed in the ledger and the config reference.
_DECISIONS: Final[tuple[str, ...]] = (
    "sharing.policy_id",
    "corridors.role_model",
    "conformance.C2_detail_block_ellipsis",
    "conformance.C8_zone_label_placement",
)
#: What the generator adds on top of the Equipment Matrix rows, and can be leaned
#: out without breaking the drawing. Each toggle is followed by the control that
#: refines it: whether change-room boundaries split into entry+exit airlocks, and
#: how many QC labs and utility rooms to keep.
#: `dispatch.generate_internal` is deliberately *not* here: the internal dispatch
#: is the flow overlay's terminus (§10), so turning it off collapses the flows and
#: fails G21. It stays a config-file-only diagnosis switch.
_ROOMS: Final[tuple[str, ...]] = (
    "change_rooms.enabled",
    "change_rooms.split_on_containment",
    "support_rooms.enabled",
    "support_rooms.qc_max",
    "support_rooms.utility_max",
)
#: Tier 2. Facts only the client knows; the generator can never derive them.
_PROJECT: Final[tuple[str, ...]] = (
    "project.name",
    "project.client",
    "project.site",
    "project.drawing_number_file1",
    "project.drawing_number_file2",
    "project.revision",
    "project.status",
    "project.drawn_by",
    "project.checked_by",
    "project.approved_by",
)
#: Tier 3. Engineering constants, offered but folded away by default.
_ENGINEERING: Final[tuple[str, ...]] = (
    "layout.units_per_metre",
    "layout.max_rooms_per_row",
    "layout.corridor_width_m",
    "layout.door_leaf_m",
    "dimensions.personnel_circulation_buffer_m2",
    "dimensions.elongation_ratio",
    "dimensions.honour_stated_quantity",
    "campus.perimeter_road",
    "campus.shared_utilities_at_campus_level",
)
#: Tier 4. How the sheet looks. Never changes a room position or a register.
_PRESENTATION: Final[tuple[str, ...]] = (
    "card.detail_level",
    "doors.proportional_leaf",
    "card.height_mode",
    "card.equipment_block",
    "card.show_dedication_chip",
    "card.watermark.opacity",
    "card.watermark.max_aspect",
    "zone_runs.tint_opacity",
    "legend.enabled",
    "schedule.enabled",
    "output.svg_pretty",
)

#: Tier title, the one-line reason the tier exists, whether it is *asked* rather
#: than merely offered, and its keys -- in display order.
#:
#: ``ask`` is the difference between a question and a preference. A tier that
#: asks is one where the packaged value is a placeholder standing in for an
#: answer nobody has given yet: the spec conflicts somebody has to settle, and
#: the project facts that print in the title block and that no spreadsheet can
#: supply. The rest have defaults that are correct, and pestering somebody about
#: a watermark opacity on every run is how a page teaches them to skim past the
#: two questions that mattered.
#: A blurb is a subtitle, not documentation. It sits under a tier heading on one
#: line, and the reason for each individual setting is already on that setting.
#: Kept short enough to stay one line: three lines of standing text above a list
#: is three lines nobody reads twice.
GROUPS: Final[tuple[tuple[str, str, bool, tuple[str, ...]], ...]] = (
    (
        "Decisions",
        "Places the spec leaves open or contradicts itself. Somebody has to choose.",
        True,
        _DECISIONS,
    ),
    (
        "Rooms",
        "What the generator adds beyond the matrix rows. Turn either off for a leaner facility.",
        False,
        _ROOMS,
    ),
    (
        "Project",
        "Facts no spreadsheet supplies. They print in the title block and on every register.",
        True,
        _PROJECT,
    ),
    (
        "Engineering",
        "Constants the generator sizes rooms and corridors with. Change them only with a reason.",
        False,
        _ENGINEERING,
    ),
    (
        "Presentation",
        "How the drawing looks. None of it moves a room or changes a register value.",
        False,
        _PRESENTATION,
    ),
)

EXPOSED: Final[frozenset[str]] = frozenset(key for *_, keys in GROUPS for key in keys)

#: Plain-language replacements for a handful of keys whose real question is not
#: the one the config path asks. A reviewer should not have to know what a
#: sharing policy is to answer whether the plant runs campaigns.
#:
#: Where the schema constrains a key by enum, these supply only the wording and
#: the enum still decides what is offered. Where it does not -- a policy id is a
#: free string, because a site may add its own pack -- the keys of the mapping
#: *are* the offered set, and anything outside it stays reachable through a
#: config file. Offering a text box for a policy id would invite a typo that
#: fails three stages later.
_ASKED: Final[Mapping[str, tuple[str, Mapping[str, str]]]] = {
    "sharing.policy_id": (
        "How will production be run?",
        {
            "permissive-shared": "One product at a time — campaigns with changeover cleaning",
            "sterile-core-dedicated": "Several products at once — concurrent campaigns",
        },
    ),
    "corridors.role_model": (
        "Circulation",
        {
            "mixed": "One corridor carrying both material and people",
            "dual": "Separate material and personnel corridors",
        },
    ),
    "conformance.C2_detail_block_ellipsis": (
        "May a long equipment name be shortened with an ellipsis?",
        {
            "forbid": "No - print every name in full",
            "allow": "Yes - shorten at 30 characters, as the card section says",
        },
    ),
    "conformance.C8_zone_label_placement": (
        "Where does the process zone get named?",
        {
            "run_header": "Once above each run of same-zone rooms",
            "card": "On every room card, as §13a lists it",
        },
    ),
    "card.height_mode": (
        "Room card height",
        {"uniform": "Same height for every card", "scaled": "Height scales with the room"},
    ),
    # The title block, in the words the title block uses. `_title()` would
    # render these as "Drawing number file1", which is a config path wearing a
    # capital letter and not a question anybody can answer.
    "project.name": ("Project title", {}),
    "project.client": ("Client", {}),
    "project.site": ("Site", {}),
    "project.drawing_number_file1": ("Drawing number - registers", {}),
    "project.drawing_number_file2": ("Drawing number - floor plan", {}),
    "project.revision": ("Revision letter", {}),
    "project.status": ("Status stamp", {}),
    "project.drawn_by": ("Drawn by", {}),
    "project.checked_by": ("Checked by", {}),
    "project.approved_by": ("Approved by", {}),
    "dimensions.honour_stated_quantity": (
        "Does 'Number of Equipment Required' mean machines on the floor?",
        {},
    ),
    "card.detail_level": (
        "Room card detail",
        {
            "spec": "Four fields — decluttered, the detail in the registers",
            "rich": "Full card — equipment block and the door dimension",
        },
    ),
    # Flags and numbers: label only. An empty choice-map keeps a boolean a
    # checkbox and an integer a number field -- a non-empty one would be read as
    # an enum and render a dropdown instead.
    "change_rooms.enabled": ("Generate change rooms at cleanliness boundaries", {}),
    "change_rooms.split_on_containment": ("Split airlocks into entry + exit at containment", {}),
    "support_rooms.enabled": ("Generate the QC and utility support rooms", {}),
    "support_rooms.qc_max": ("How many QC laboratories (of 3)", {}),
    "support_rooms.utility_max": ("How many utility rooms (up to 5)", {}),
    "doors.proportional_leaf": ("Draw each door to the width of its opening", {}),
    # A leaf's own name is not a label once it is out of its table. Two
    # settings both reading "Enabled" is the clearest case: `_title` sees
    # `legend.enabled` and `schedule.enabled` as the same word.
    "legend.enabled": ("Draw the legend", {}),
    "schedule.enabled": ("Draw the room schedule", {}),
    "card.equipment_block": ("List the equipment on the card", {}),
    "card.show_dedication_chip": ("Show the dedication chip", {}),
    "card.watermark.opacity": ("Watermark opacity", {}),
    "card.watermark.max_aspect": ("Watermark widest aspect", {}),
    "zone_runs.tint_opacity": ("Zone run tint opacity", {}),
    "output.svg_pretty": ("Indent the SVG source", {}),
}


#: Starting points, as bundles of ordinary overrides.
#:
#: Not a mode, and not a default. Every value here is one the reviewer could
#: type into the control beside it, every key it sets shows up as a revertible
#: chip and in the config digest, and the run is the same run. A preset is a
#: shortcut for typing, which is why it may only name keys in ``EXPOSED`` --
#: anything else would be the page deciding something it never showed.
#:
#: ``Full facility`` restates the packaged values rather than clearing an edit
#: list. Applying it therefore *removes* those overrides, because a value equal
#: to the default is not an override -- the same rule the individual controls
#: follow, arrived at from the other direction.
_PRESETS: Final[tuple[tuple[str, str, Mapping[str, Any]], ...]] = (
    (
        "Full facility",
        "Everything the spec asks for: change rooms at each cleanliness boundary, "
        "the QC laboratories and the utility rooms.",
        {"change_rooms.enabled": True, "support_rooms.enabled": True},
    ),
    (
        "Lean - process rooms only",
        "Just the rooms the Equipment Matrix names, plus corridors and dispatch. "
        "No change rooms, no QC or utility support.",
        {"change_rooms.enabled": False, "support_rooms.enabled": False},
    ),
)


#: Controls that name a *pack* rather than set a leaf value, mapped to the
#: :func:`~pharma_layout.config.loader.load_config` parameter that loads it.
#:
#: These cannot go through ``--set``. Writing ``sharing.policy_id=x`` changes
#: the label the model is stamped with and nothing else -- the criteria the id
#: stands for live in the pack, and the pack is never read. The result is a run
#: that reports one policy and applies another, which is worse than an error:
#: it looks like it worked. Routing them here is what makes the id and its
#: behaviour arrive together.
PACK_CONTROLS: Final[Mapping[str, str]] = {"sharing.policy_id": "sharing_policy"}


#: The `format.text_case` value that sets the sheet, and therefore the form, in
#: capitals. Spelled here rather than imported from the renderer: this module
#: reads configuration and must not depend on the drawing layer.
_UPPER: Final = "upper"


def uppercase_keys(config: ResolvedConfig) -> frozenset[str]:
    """Exposed text settings that are stored in capitals.

    The page cases them as they are typed, and this is what makes that a rule
    rather than a courtesy: a value can arrive from something other than the
    page, and the two must not disagree.
    """
    return frozenset(
        control.key for group in controls(config) for control in group.controls if control.uppercase
    )


def is_exposed(key: str) -> bool:
    return key in EXPOSED


def split_settings(
    settings: Mapping[str, Any], *, uppercase: frozenset[str] = frozenset()
) -> tuple[dict[str, str], dict[str, Any]]:
    """Separate pack selections from ordinary overrides, dropping anything else.

    Returns ``(packs, overrides)`` where ``packs`` is keyed by the loader's own
    parameter name. A key that is not exposed is discarded rather than passed
    on: the page can only offer what is in ``EXPOSED``, so anything else on the
    wire did not come from the page.
    """
    packs: dict[str, str] = {}
    overrides: dict[str, Any] = {}
    for key, value in settings.items():
        name = str(key)
        if not is_exposed(name):
            continue
        cased = value.upper() if name in uppercase and isinstance(value, str) else value
        parameter = PACK_CONTROLS.get(name)
        if parameter is not None:
            packs[parameter] = str(cased)
        else:
            overrides[name] = cased
    return packs, overrides


@dataclass(frozen=True, slots=True)
class Control:
    """One setting, ready to render: what it is, what it may be, why it is that."""

    key: str
    label: str
    kind: str
    value: Any
    choices: tuple[tuple[str, str], ...]
    minimum: float | None
    maximum: float | None
    description: str
    rationale: str
    spec_ref: str
    tag: str
    reviewed: bool
    #: Which configuration layer last set this value. ``builtin`` means nobody
    #: has: the packaged pack is still answering for it. That is the whole
    #: signal the page's prompt is built on, and it is why a site that ships a
    #: ``layout.config.json`` carrying its own client name is never asked for
    #: it again -- the origin is that file, so the question is already answered.
    source: str
    #: Whether this field takes capitals. The sheet is set in capitals, so a
    #: value typed in lower case is displayed in upper everywhere it appears --
    #: title block, register, filename -- while `model.json` and the config
    #: digest kept what was typed. The form and the values then disagreed about
    #: what the project is called. Cased on the way in instead, so what is
    #: stored is what is shown. `format.text_case` decides, so a pack set to
    #: `as_written` is left alone.
    uppercase: bool


@dataclass(frozen=True, slots=True)
class Group:
    title: str
    blurb: str
    #: Whether this tier is *asked* on every run rather than merely offered.
    #: See :data:`GROUPS`.
    ask: bool
    controls: tuple[Control, ...]


@dataclass(frozen=True, slots=True)
class Preset:
    """A named starting point: ordinary overrides, applied together."""

    title: str
    blurb: str
    overrides: Mapping[str, Any]


def controls(config: ResolvedConfig) -> tuple[Group, ...]:
    """Every offered setting, grouped by tier, with its current value."""
    schema = load_schema()
    ledger = {entry.key: entry for entry in load_ledger()}
    out: list[Group] = []
    for title, blurb, ask, keys in GROUPS:
        built = tuple(
            control
            for control in (_build(key, config, schema, ledger) for key in keys)
            if control is not None
        )
        if built:
            out.append(Group(title=title, blurb=blurb, ask=ask, controls=built))
    return tuple(out)


def presets() -> tuple[Preset, ...]:
    """The offered starting points, as overrides a control could have been given."""
    return tuple(
        Preset(title=title, blurb=blurb, overrides=dict(overrides))
        for title, blurb, overrides in _PRESETS
    )


# --------------------------------------------------------------------- private


def _build(
    key: str,
    config: ResolvedConfig,
    schema: Mapping[str, Any],
    ledger: Mapping[str, Any],
) -> Control | None:
    """One control, or ``None`` where the key is not in this config version.

    Absence is tolerated rather than raised: a skin or an older pack may not
    carry every key, and a settings page that refuses to load because one
    optional setting moved is worse than one that shows the rest.
    """
    node = _schema_at(schema, key)
    if node is None or not config.has(key):
        return None
    value = config.raw(key)
    entry = _ledger_for(key, ledger)
    asked, labels = _ASKED.get(key, ("", {}))
    enum = [str(v) for v in node.get("enum", ())] or list(labels)
    kind = _kind(node, enum, value)
    return Control(
        key=key,
        label=asked or _title(key),
        kind=kind,
        value=value,
        choices=tuple((v, labels.get(v, v)) for v in enum),
        minimum=_bound(node, "minimum", "exclusiveMinimum"),
        maximum=_bound(node, "maximum", "exclusiveMaximum"),
        description=str(node.get("description", "")),
        rationale="" if entry is None else str(entry.rationale),
        spec_ref="" if entry is None else str(entry.spec_ref),
        tag="" if entry is None else str(entry.tag),
        reviewed=bool(entry is not None and str(entry.review_status) != "pending_reviewer"),
        source=config.origin(key),
        uppercase=kind == "text" and config.text("format.text_case") == _UPPER,
    )


def _kind(node: Mapping[str, Any], enum: Sequence[str], value: Any) -> str:
    """Which widget renders this.

    ``type`` may be a list -- a nullable project field is ``["string", "null"]``
    -- so it is normalised to a set before anything is asked of it.
    """
    if enum:
        return "choice"
    raw = node.get("type")
    declared = {str(t) for t in (raw if isinstance(raw, list) else [raw] if raw else [])}
    if "boolean" in declared or isinstance(value, bool):
        return "flag"
    if declared & {"number", "integer"}:
        return "number"
    return "text"


def _bound(node: Mapping[str, Any], *names: str) -> float | None:
    for name in names:
        if name in node:
            return float(node[name])
    return None


def _schema_at(schema: Mapping[str, Any], key: str) -> Mapping[str, Any] | None:
    """Walk a dotted path into the schema's ``properties`` tree.

    ``$ref`` nodes are resolved one level, which is all the schema uses -- every
    reference points at a ``$defs`` entry that is itself a plain constraint.
    """
    node: Any = schema
    for part in key.split("."):
        properties = node.get("properties") if isinstance(node, Mapping) else None
        if not isinstance(properties, Mapping) or part not in properties:
            return None
        node = properties[part]
    if isinstance(node, Mapping) and "$ref" in node:
        target = str(node["$ref"]).rsplit("/", 1)[-1]
        resolved = dict(schema.get("$defs", {}).get(target, {}))
        # The reference site's own description is the specific one; keep it.
        resolved.update({k: v for k, v in node.items() if k != "$ref"})
        node = resolved
    return node if isinstance(node, Mapping) else None


def _ledger_for(key: str, ledger: Mapping[str, Any]) -> Any:
    """The ledger entry for this key, or the nearest prefix that covers it.

    A prefix registers a whole table -- ``card.watermark`` justifies every value
    inside it -- so the lookup walks up rather than requiring an entry per leaf.
    """
    parts = key.split(".")
    for cut in range(len(parts), 0, -1):
        entry = ledger.get(".".join(parts[:cut]))
        if entry is not None:
            return entry
    return None


#: Unit suffixes the config spells into the key itself, and how a label says
#: them. `door_leaf_m` reading as "Door leaf m" is a config path wearing a
#: capital letter; the measurement belongs in brackets after the name.
_UNIT_SUFFIX: Final[Mapping[str, str]] = {"m": "m", "m2": "m²"}


def _title(key: str) -> str:
    words = key.rsplit(".", 1)[-1].split("_")
    unit = _UNIT_SUFFIX.get(words[-1]) if len(words) > 1 else None
    if unit:
        words = words[:-1]
    text = " ".join(words).replace(" units", "").capitalize()
    return f"{text} ({unit})" if unit else text
