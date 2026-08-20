# Phase B — Tab 1 wired, stages re-keyed, Summary completed

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Status: complete.** Tasks 1-5 landed as `4692aa3`, `cb0dafc`, `69e48e0`,
> `d67a4eb`, `a0e63cf`, `e0cbb6e`, with `40c8158` extracting §10's gate under
> the 500-line rule and `ec38a83` wiring §10's assertions into the release --
> a defect this plan did not anticipate, because `check_all` had no caller in
> `src/` at all.

**Goal:** `pharmalayout combine` emits the 32-column plant equipment register as Tab 1, the chain downstream of it reads that register, and the Summary Tab reports everything §9 asks for — so Step 2 §10's A1–A13 all pass over the workbook the tool actually writes.

**Architecture:** `matrix/plant.py::plant_rows` is built, tested and unwired. Wiring it is two lines and breaks three consumers, because the plant register carries no product identity. Each consumer has a different bridge back: `ingest/sources.py` re-keys onto `Source Record ID`, which Tab 2 has carried since Task 8; `stages/contracts.py` swaps its required column set; `model/vendorjoin.py` moves its id validation from Tab 1 to Tab 2, whose rows yield the identical `line_id` set. Three additive tasks land first so the branch is green right up to the one commit that breaks it.

**Tech Stack:** Python 3.12, openpyxl, pytest, ruff, mypy. No new dependencies.

**Spec:** `docs/scripts/step-2-plant-level-combined-matrix.md`. The roadmap this phase belongs to is `/Users/heytherevibin/.claude/plans/hazy-pondering-fiddle.md`.

## Global Constraints

- Every source file stays under 500 lines (`CLAUDE.md`). Current: `combine.py` 447, `plant.py` 269, `identity.py` 379, `checks.py` 473, `sources.py` ~330, `vendorjoin.py` 658.
- TDD is not optional: the failing test is written and **seen to fail** before the implementation.
- Conventional commits. **Never** add a `Co-Authored-By` trailer — this project's `.claude/settings.json` sets no `attribution.commit`.
- `ruff check src tests` and `mypy src` clean before every commit. Do **not** run `ruff format`.
- Stages import no clock and no PRNG. `tests/test_static_guards.py::TestDeterminism` enforces it.
- Tab 2 is never edited. §8 forbids it and `tests/test_matrix_combine.py::TestTabTwoIsTheProductLevelRecord` holds it exact.
- A new config value needs a `lut.schema.json` entry, a `lut-v2.0.json` value, an `assumptions.json` ledger row, and both `docs/CONFIG.md` and `docs/ASSUMPTIONS.md` regenerated. `tests/test_assumptions.py` fails otherwise. Next free id: **A-236** (A-235 is reserved by the tier plan; check `assumptions.json` before claiming one).

## Ordering, and why it is not the roadmap's

The roadmap lists wiring first. Tasks 1–3 here are additive and cannot break a
consumer, so they go first and the branch stays green through them. Task 4 is
the only commit that reds the suite, and it lands with every bridge already
written. Task 5 depends on Task 4 and pays for it.

## File Structure

| File | Change |
|---|---|
| `src/pharma_layout/matrix/plant.py` | Task 1 — the two unimplemented §7 capacity statuses |
| `src/pharma_layout/matrix/gmp_rules.py` | Task 2 — §6's fourth normaliser |
| `src/pharma_layout/config/packs/*.json`, `docs/CONFIG.md`, `docs/ASSUMPTIONS.md` | Task 2 — the pressure rule and its ledger row |
| `src/pharma_layout/matrix/combine.py` | Task 4 — `sheets()` emits the plant register |
| `src/pharma_layout/ingest/sources.py` | Task 4 — re-key onto `Source Record ID` |
| `src/pharma_layout/stages/contracts.py` | Task 4 — the EM2 contract |
| `src/pharma_layout/model/vendorjoin.py` | Task 4 — validate ids against Tab 2 |
| `src/pharma_layout/matrix/summary.py` | Task 5 — §9's remaining counts and listings |
| `tests/test_matrix_plant.py`, `test_matrix_gmp_rules.py`, `test_matrix_combine.py`, `tests/stages/test_contracts.py`, `tests/test_ingest_sources.py`, `tests/test_vendorjoin.py` | tests |

---

### Task 1: §7's two unimplemented capacity statuses

**Files:**
- Modify: `src/pharma_layout/matrix/plant.py` (`_equipment_count`, ~line 154)
- Test: `tests/test_matrix_plant.py`

**Interfaces:**
- Produces: `CAPACITY_STATUSES` re-exported unchanged from `matrix/checks.py`; `_equipment_count` returns the same `tuple[str, str]` and gains two reachable values.

§7 defines four values for `Capacity Calculation Status`. `_equipment_count` emits
`CALCULATED` and `VENDOR_SIZING_REQUIRED` only. `matrix/checks.py::a8` already
validates all four, so two of its branches are currently unreachable.

The two missing ones are distinguishable from the data:

- `UNIT_BASIS_UNRESOLVED` — the members state counts in units that cannot be
  reconciled, i.e. at least one `Equipment Capacity` is non-numeric *and* they
  do not agree. Sizing cannot proceed because the basis is unknown.
- `SCHEDULING_REQUIRED` — the members agree on a numeric count, but the
  requirement serves more than one manufacturing operation within the Option, so
  the shared unit needs a changeover/scheduling study before the count stands.

- [x] **Step 1: Write the failing test**

```python
class TestTheFourCapacityStatuses:
    """§7 names four; `_equipment_count` reached two, and `checks.a8` has been
    validating four all along -- so two of its branches could not fire."""

    def _members(self, *, counts, capacities, operations):
        index = {name: position for position, name in enumerate(_COLS)}
        rows = []
        for count, capacity, operation in zip(counts, capacities, operations, strict=True):
            values = {name: f"{name}-value" for name in _COLS}
            values.update({
                "Drug Name": "Artesunate", "Option (1/2/3)": "1 - Premium",
                "Manufacturing Stage": "Sterile Filling",
                "Manufacturing Operation": operation,
                "Process Sequence Number": "10",
                "Equipment Category": "Vial Filling System",
                "Automation Level": "Fully Automated",
                "Equipment Name": "Fully Automated Vial Filling System",
                "Equipment Function": "Filling",
                "Number of Equipment Required": count,
                "Equipment Capacity": capacity,
                "Daily Production": "1000",
            })
            rows.append(tuple(values[name] for name in _COLS))
        return rows, index, source_record_ids(rows)

    def _status(self, built):
        return built[0][PLANT_COLUMNS.index("Capacity Calculation Status")]

    def test_agreed_numeric_counts_on_one_operation_are_calculated(self) -> None:
        rows, index, sids = self._members(
            counts=["2", "2"], capacities=["500", "500"], operations=["Filling", "Filling"]
        )
        assert self._status(plant_rows(rows, index, sids, _RULES)) == "CALCULATED"

    def test_disagreeing_counts_still_require_vendor_sizing(self) -> None:
        rows, index, sids = self._members(
            counts=["2", "3"], capacities=["500", "500"], operations=["Filling", "Filling"]
        )
        assert self._status(plant_rows(rows, index, sids, _RULES)) == "VENDOR_SIZING_REQUIRED"

    def test_an_unreconcilable_capacity_basis_is_reported_as_such(self) -> None:
        """Counts agree, but one member states its capacity in words. A count
        agreed across two different bases is a coincidence, not a calculation."""
        rows, index, sids = self._members(
            counts=["2", "2"],
            capacities=["500 vials/h", "batch-sized"],
            operations=["Filling", "Filling"],
        )
        assert self._status(plant_rows(rows, index, sids, _RULES)) == "UNIT_BASIS_UNRESOLVED"

    def test_one_unit_serving_two_operations_needs_a_scheduling_study(self) -> None:
        """§7's fourth value. Two operations on one machine inside one Option is
        a changeover question the row cannot answer by arithmetic."""
        rows, index, sids = self._members(
            counts=["2", "2"], capacities=["500", "500"], operations=["Filling", "Sealing"]
        )
        assert self._status(plant_rows(rows, index, sids, _RULES)) == "SCHEDULING_REQUIRED"

    def test_every_emitted_status_is_one_the_script_names(self) -> None:
        """The list `checks.a8` validates against is the list §7 fixes."""
        from pharma_layout.matrix.checks import CAPACITY_STATUSES

        for case in (
            (["2", "2"], ["500", "500"], ["Filling", "Filling"]),
            (["2", "3"], ["500", "500"], ["Filling", "Filling"]),
            (["2", "2"], ["500 vials/h", "batch-sized"], ["Filling", "Filling"]),
            (["2", "2"], ["500", "500"], ["Filling", "Sealing"]),
        ):
            rows, index, sids = self._members(
                counts=case[0], capacities=case[1], operations=case[2]
            )
            assert self._status(plant_rows(rows, index, sids, _RULES)) in CAPACITY_STATUSES
```

`_COLS` in that file must gain `"Equipment Capacity"` if absent; check before editing.

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_plant.py -k FourCapacity -q`
Expected: FAIL — `UNIT_BASIS_UNRESOLVED` and `SCHEDULING_REQUIRED` cases return `CALCULATED`.

- [x] **Step 3: Write minimal implementation**

Replace `_equipment_count` in `plant.py`:

```python
def _equipment_count(
    members: Sequence[int], rows: Sequence[tuple[object, ...]], index: Mapping[str, int]
) -> tuple[str, str]:
    """§7 -- the shared equipment count, and how far the arithmetic got.

    Four outcomes, and only one of them is a number anybody should buy against.
    The order below is the order the doubts arrive in: a count nobody agrees on
    cannot be calculated at all; a count agreed across two different capacity
    bases is a coincidence rather than a calculation; and a count that survives
    both still needs a changeover study where one unit serves more than one
    operation, because arithmetic cannot say whether the day is long enough.
    """
    values = {_text(rows[position][index["Number of Equipment Required"]]) for position in members}
    if len(values) != 1:
        return "TBD-VENDOR-SIZING", "VENDOR_SIZING_REQUIRED"
    (value,) = values
    if not _is_numeric(value):
        return "TBD-VENDOR-SIZING", "VENDOR_SIZING_REQUIRED"

    capacities = [_text(rows[position][index["Equipment Capacity"]]) for position in members]
    if len({_fold(capacity) for capacity in capacities}) > 1 and not all(
        _is_numeric(_first_number(capacity)) for capacity in capacities
    ):
        return value, "UNIT_BASIS_UNRESOLVED"

    served = {_fold(rows[position][index["Manufacturing Operation"]]) for position in members}
    if len(served) > 1:
        return value, "SCHEDULING_REQUIRED"
    return value, "CALCULATED"
```

and add beside `_is_numeric`:

```python
def _fold(cell: object) -> str:
    """§1's comparison normalisation: trim, collapse runs, case-fold."""
    return " ".join(_text(cell).split()).casefold()


def _first_number(text: str) -> str:
    """The leading number of a capacity cell, or the cell itself.

    "500 vials/h" and "500 units/hr" state the same figure on different bases;
    "batch-sized" states no figure at all. Only the second is unresolvable, so
    the number is separated from the unit before the two are judged.
    """
    match = re.match(r"\s*([\d,.]+)", text)
    return match.group(1).replace(",", "") if match else text
```

with `import re` added to `plant.py`'s imports.

- [x] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_plant.py tests/test_matrix_assertions.py -q`
Expected: PASS. `test_matrix_assertions.py` matters here — `checks.a8` gates
`status == "CALCULATED"` against a numeric quantity, and the two new statuses
return a numeric quantity with a non-`CALCULATED` status. If A8 reds, the
implementation is wrong, not the assertion.

- [x] **Step 5: Commit**

```bash
git add src/pharma_layout/matrix/plant.py tests/test_matrix_plant.py
git commit -m "feat(matrix): emit all four of §7's capacity calculation statuses"
```

---

### Task 2: §6's fourth normaliser — pressure and containment

**Files:**
- Modify: `src/pharma_layout/matrix/gmp_rules.py`, `src/pharma_layout/matrix/plant.py` (`_row`)
- Modify: `src/pharma_layout/config/packs/lut-v2.0.json`, `lut.schema.json`, `assumptions.json`
- Regenerate: `docs/CONFIG.md`, `docs/ASSUMPTIONS.md`
- Test: `tests/test_matrix_gmp_rules.py`

**Interfaces:**
- Consumes: nothing from Task 1.
- Produces: `normalise_pressure(value: str, rules: Mapping[str, Any]) -> tuple[str, str]`, matching the shape of `normalise_hvac`.

§6.3 covers pressure and containment planning figures alongside HVAC; `gmp_rules.py`
has three `normalise_*` functions and passes `Differential Pressure Requirement`
through raw. The reference workbook applies 123 pressure labels against 141 HVAC
ones, so this is roughly half of §6's remaining work.

The rule mirrors `normalise_hvac` exactly: a value earns the design-basis label
only where it names a pressure marker **and** carries a digit. "Grade C positive
to adjacent Grade D" is a cascade direction and must not be labelled; "10-15 Pa"
is a planning figure and must.

- [x] **Step 1: Write the failing test**

```python
class TestPressureNormalisation:
    """§6.3 covers pressure the way it covers HVAC: a planning figure is a
    design basis, a stated requirement is not. Labelling a cascade direction
    tells a reader that something the source stated is unverified."""

    _RULES = {"pressure": {"label": "DESIGN BASIS", "numeric_markers": ["Pa", "pascal"]}}

    def test_a_numeric_pressure_earns_the_label(self) -> None:
        value, note = normalise_pressure("10-15 Pa positive to corridor", self._RULES)
        assert value.endswith("DESIGN BASIS")
        assert note

    def test_a_cascade_direction_with_no_figure_is_left_alone(self) -> None:
        value, note = normalise_pressure("Grade C positive to adjacent Grade D", self._RULES)
        assert value == "Grade C positive to adjacent Grade D"
        assert note == ""

    def test_a_marker_inside_a_longer_word_does_not_count(self) -> None:
        """The defect `normalise_hvac` already carries a fix for: "particulate"
        contains "pa", and labelling an ISO classification is the mislabelling
        §6.3 exists to prevent."""
        value, note = normalise_pressure("ISO 8 area, no particulate control", self._RULES)
        assert value == "ISO 8 area, no particulate control"
        assert note == ""

    def test_a_plural_marker_reads_like_its_singular(self) -> None:
        value, _ = normalise_pressure("12 pascals differential", self._RULES)
        assert value.endswith("DESIGN BASIS")

    def test_an_empty_value_is_returned_unchanged(self) -> None:
        assert normalise_pressure("", self._RULES) == ("", "")

    def test_no_label_configured_means_no_change(self) -> None:
        assert normalise_pressure("10 Pa", {"pressure": {}}) == ("10 Pa", "")
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_gmp_rules.py -k Pressure -q`
Expected: FAIL — `ImportError: cannot import name 'normalise_pressure'`.

- [x] **Step 3: Write minimal implementation**

`normalise_hvac` and `normalise_pressure` differ only in which rules block they
read and which note they carry, so factor the shared body rather than copying a
regex whose two whole-word fixes were each found the hard way:

```python
_PRESSURE_NOTE = (
    "Differential pressure stated as a conceptual design basis rather than a "
    "regulatory constant (§6.3)."
)


def _design_basis(value: str, rules: Mapping[str, Any], block: str, note: str) -> tuple[str, str]:
    r"""§6.3 -- label a numeric planning figure, leave a stated requirement alone.

    Shared by HVAC and pressure because the judgement is one judgement: a figure
    an engineer chose is an assumption, and a classification or a cascade
    direction the source stated is a requirement. Labelling the second tells a
    reader that something verified is not.

    The marker match is whole-word with an optional plural, which is two fixes
    this codebase found the hard way -- "particulate" contains "pa", and
    "20 air changes per hour" should read like its singular. Copying the regex
    into a second function would mean the next fix lands in one of them.
    """
    text = str(value).strip()
    settings = rules.get(block, {})
    label = str(settings.get("label", "")).strip()
    if not text or not label or not re.search(r"\d", text):
        return text, ""
    markers = settings.get("numeric_markers", ())
    if not any(
        re.search(rf"(?<!\w){re.escape(str(marker))}(?:s)?(?!\w)", text, re.IGNORECASE)
        for marker in markers
    ):
        return text, ""
    return f"{text} — {label}", note


def normalise_pressure(value: str, rules: Mapping[str, Any]) -> tuple[str, str]:
    """§6.3 -- a differential-pressure planning figure is a design basis."""
    return _design_basis(value, rules, "pressure", _PRESSURE_NOTE)
```

Rewrite `normalise_hvac`'s body as `return _design_basis(value, rules, "hvac", _HVAC_NOTE)`,
keeping its existing docstring — it carries the reasoning for both. Add
`normalise_pressure` to `__all__`, keeping it sorted.

In `plant.py::_row`, add beside the existing three:

```python
    pressure_value, pressure_note = normalise_pressure(
        _text(first[index["Differential Pressure Requirement"]]), rules
    )
```

set `"Differential Pressure / Containment Requirement": pressure_value`, and add
`pressure_note` to the `notes` join.

Config pack, beside `gmp_normalisation.hvac`:

```json
    "pressure": {
      "label": "DESIGN BASIS",
      "numeric_markers": ["Pa", "pascal", "mbar", "mmH2O", "inWC"]
    }
```

Schema, beside `hvac` inside `gmp_normalisation.properties`:

```json
        "pressure": {
          "type": "object",
          "description": "§6.3 -- the label appended to a numeric differential-pressure value to mark it a design basis rather than a stated requirement, and the unit markers that identify one.",
          "additionalProperties": true
        }
```

Ledger row (confirm the next free id first):

```json
  {
    "id": "A-236",
    "key": "gmp_normalisation.pressure.numeric_markers",
    "tag": "ASSUMED",
    "spec_ref": "Step 2 §6.3",
    "review_status": "AWAITING_REVIEW",
    "evidence": "Pa and pascal are the units §6.3's own examples use for a differential-pressure figure. mbar, mmH2O and inWC are the other three units a cleanroom pressure cascade is specified in across the referenced standards.",
    "rationale": "§6.3 asks for pressure planning figures to be labelled a design basis rather than carried as regulatory constants, and does not enumerate the units one may be written in. A fixed marker list cannot express that open class: a figure written in a unit absent from this list keeps its source wording and is not labelled. That failure direction is the conservative one -- an unlabelled figure reads as a stated requirement, which is what it was in the source, whereas labelling a stated requirement would tell a reader that something verified is an assumption."
  },
```

Regenerate both documents:

```bash
./.venv/bin/pharmalayout config docs > docs/CONFIG.md
./.venv/bin/pharmalayout config docs --assumptions --out docs/ASSUMPTIONS.md
```

- [x] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_gmp_rules.py tests/test_matrix_plant.py tests/test_assumptions.py tests/test_config.py -q`
Expected: PASS. `test_no_unregistered_builtin_value` fails if the ledger row was
skipped; `test_the_committed_appendix_is_current` if either document was not
regenerated.

- [x] **Step 5: Commit**

```bash
git add src/pharma_layout/matrix/gmp_rules.py src/pharma_layout/matrix/plant.py \
        src/pharma_layout/config/packs/ docs/CONFIG.md docs/ASSUMPTIONS.md \
        tests/test_matrix_gmp_rules.py
git commit -m "feat(matrix): label a pressure planning figure a design basis (§6.3)"
```

---

### Task 3: The tier-invariant equipment name

Execute `docs/superpowers/plans/2026-08-20-tier-invariant-equipment-name.md` in
full — five tasks, twenty-five steps, already written and measured. It is
additive: our own matrix obeys Step 1 §5.4 Rule 4, so nothing about a conformant
input changes, and the branch stays green.

Do it here rather than after Task 4 because it touches `identity.py` and
`plant.py`, and Task 4 touches neither — keeping the breaking commit as small as
it can be.

- [x] **Step 1: Execute that plan's Tasks 1–5**
- [x] **Step 2: Confirm the guard it ships**

Run: `./.venv/bin/python -m pytest tests/test_matrix_reference.py -q`
Expected: PASS, including `TestOurOwnMatrixIsUnchanged` — 30 requirements, 90 configurations.

---

### Task 4: Wire Tab 1, and re-key its three consumers

**Files:**
- Modify: `src/pharma_layout/matrix/combine.py` (`sheets`, ~line 400)
- Modify: `src/pharma_layout/ingest/sources.py` (`Key`, `_index_combined`, `_resolve`, `MATCH_FIELDS`)
- Modify: `src/pharma_layout/stages/contracts.py` (`COMBINED_COLUMNS`, the `_assert_columns` call ~line 353)
- Modify: `src/pharma_layout/model/vendorjoin.py` (`_by_stated_id`, `build_vendor_index` callers)
- Test: `tests/test_matrix_combine.py`, `tests/test_ingest_sources.py`, `tests/stages/test_contracts.py`, `tests/test_vendorjoin.py`

**Interfaces:**
- Consumes: `plant_rows`, `PLANT_COLUMNS` from `matrix/plant.py`; `tier_bases` from Task 3.
- Produces: `sheets()` emits `Sheet(title=COMBINED_TAB, columns=PLANT_COLUMNS, rows=…)`;
  `sources.Key` becomes `Key(source_record_id: str)`; `contracts.COMBINED_COLUMNS`
  becomes `("Sequence Number", "Equipment Requirement ID", "Option (1/2/3)", "Configuration Variant")`.

**This is the only commit in the phase that reds the suite between edits.** Do
not split it. The three bridges:

| Consumer | Reads today | Reads after |
|---|---|---|
| `ingest/sources.py` | Tab 1, keyed `(drug, ingredient, option, operation)` | Tab 1, keyed `Source Record ID` — Tab 2's own first column, which is where its base rows come from (`MASTER_SHEET = "matrix all options"` **is Tab 2**) |
| `stages/contracts.py` | requires the five product-identity key columns | requires the four plant identity columns |
| `model/vendorjoin.py` | validates stated `Line ID`s against Tab 1's rows | validates them against **Tab 2**'s rows |

The vendor bridge is sound and worth stating, because it looks like a hack and is
not: `line_id()` digests the five `KEY_COLUMNS`, every one of which is an EM1
source column and therefore present on Tab 2; and a group's members all agree on
those five under `canonical` — that is what defines the group. So the id set
derived from Tab 2's 195 rows is exactly the id set derived from the old Tab 1's
94. Nothing about the Vendor List changes; only where its ids are checked.

`combine()` keeps computing `combined_rows`. Step 3 still builds the Vendor List
from them, and §8's two counts are derived from the same grouping. Only the
*emission* moves. `MODULE_ONE_COLUMNS`, `_combined_columns` and `_merge` stay in
use until Phase C retires Step 3's drug-level path — do not delete them here, and
do not let the reader think they are dead: the docstring on `sheets()` should say
which tab they now feed and which they no longer do.

- [x] **Step 1: Write the failing test**

```python
class TestTabOneIsThePlantRegister:
    """§0: "Tab 1 is not a drug register." Until now it was -- `plant_rows` was
    built, tested and never called by `sheets()`, so every assertion in
    `matrix/checks.py` was judging a workbook the tool did not write."""

    def test_tab_one_carries_the_thirty_two_plant_columns(self, combined) -> None:
        tab = next(s for s in sheets(combined) if s.title == COMBINED_TAB)
        assert tuple(tab.columns) == PLANT_COLUMNS

    def test_tab_one_carries_no_product_identity(self, combined) -> None:
        """A3, over the workbook that ships rather than over a fixture."""
        tab = next(s for s in sheets(combined) if s.title == COMBINED_TAB)
        banned = {"drug name", "ingredient", "strength", "dosage form"}
        assert not {c.casefold() for c in tab.columns} & banned

    def test_every_blocking_assertion_passes_over_the_emitted_workbook(self, combined) -> None:
        """The point of the phase. A1-A12 over `sheets()` output itself."""
        failed = [
            (a.aid, a.detail)
            for a in check_all(sheets(combined))
            if a.aid in BLOCKING and not a.passed
        ]
        assert not failed, failed

    def test_tab_two_is_untouched(self, combined) -> None:
        """§8 forbids editing it, and wiring Tab 1 must not disturb it."""
        tab = next(s for s in sheets(combined) if s.title == FULL_TAB)
        assert tab.columns[0] == SOURCE_RECORD_ID_HEADER
        assert tab.columns[1:] == combined.source_columns
        assert len(tab.rows) == len(combined.all_rows)
```

`sheets()` needs the rules pack to build plant rows. Give it a keyword with a
default so every existing caller keeps working:
`def sheets(result: Combined, *, rules: Mapping[str, Any] | None = None)`, and
have `write_combined` accept and forward the same. `combine.py`'s callers in
`stages/matrix_stage.py` pass `config.mapping("gmp_normalisation")`.

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_combine.py -k PlantRegister -q`
Expected: FAIL — Tab 1 has the old 18 columns, so the column assertion fails and
A3 reports a `Drug Name` column.

- [x] **Step 3: Write minimal implementation**

In `combine.py::sheets`, replace the `COMBINED_TAB` sheet:

```python
    index = {name: position for position, name in enumerate(result.source_columns)}
    plant = plant_rows(result.all_rows, index, record_ids, rules or {})
```

```python
        Sheet(title=COMBINED_TAB, columns=PLANT_COLUMNS, rows=[list(row) for row in plant]),
```

Then the three bridges.

`ingest/sources.py` — `Key` collapses to one field and `_index_combined` files by it:

```python
@dataclass(frozen=True, slots=True)
class Key:
    """One plant-register row's identity, as Tab 2 cites it.

    A single field, where there were four. Tab 1 no longer names a drug -- §0
    prohibits it -- so a record reaches its requirement through the Source
    Record ID Tab 2 gave it, which is the bridge §8 says Tab 2 exists to be.
    """

    source_record_id: str
```

```python
def _index_combined(rows: Sequence[dict[str, str]]) -> dict[Key, tuple[dict[str, str], int]]:
    """Plant-register rows by the Source Record IDs each one cites.

    One entry per cited id, so every record a requirement was built from reaches
    it. The position is the member's place in the citation list, which is the
    order §7 joins the descriptor cells in -- a record that matched at member 1
    must read member 1's tokens.
    """
    table: dict[Key, tuple[dict[str, str], int]] = {}
    for values in rows:
        cited = [part.strip() for part in values.get("source_record_ids", "").split(DELIMITER)]
        for position, source_record_id in enumerate(part for part in cited if part):
            table.setdefault(Key(source_record_id=source_record_id), (values, position))
    return table
```

`MATCH_FIELDS` becomes `("source_record_ids",)`.

The keys of `values` are **canonical field names from the config's header
vocabulary**, not the workbook's column text — `_read_combined` builds them with
`columns_by_position(header, config)`. So `values.get("source_record_ids")` is
empty until the field exists. It does not need to join the shared vocabulary:
`columns_by_position` takes an `aliases` parameter for exactly this case, which
its docstring describes as "the spellings only one file family uses and which the
shared alias table -- every other source is read through it -- should not have to
carry." `Source Record IDs` is Tab 1's alone. So in `_read_combined`:

```python
#: Tab 1's own citation column. An alias rather than a shared field: §8 gives it
#: to Tab 2 and §7 has Tab 1 cite it, and no other file family states it, so the
#: vocabulary every source is read through should not have to carry it.
_COMBINED_ALIASES: Final = {"source record ids": "source_record_ids"}
```

```python
    columns = columns_by_position(header, config, aliases=_COMBINED_ALIASES)
```

The alias key is compared after `.casefold()`, so spell it lowercase.

`_key(row)` (`sources.py:131`) currently builds the four-field key from the
*master* row. It becomes:

```python
def _key(row: RawRow) -> Key:
    return Key(source_record_id=_exact(row.get("source_record_id")))
```

which needs the singular `Source Record ID` — Tab 2's first column — aliased on
the master read the same way. Check `read_matrix`'s own `columns_by_position`
call and give it `{"source record id": "source_record_id"}`.

`_key(row)` becomes the row's own `Source Record ID` from Tab 2. Update
`_resolve`'s docstring: the two sources are no longer "looked up by different
keys ... because only one of them names a drug at all" — now neither does, and
both reach the row through an id.

`stages/contracts.py`:

```python
#: What Tab 1 has to carry for the chain to read it. §0 removed the five
#: product-identity columns this used to name; what identifies a row now is the
#: requirement it is, the Option it is configured for, and the variant of that
#: configuration -- §18's join key minus the Choice, which only Step 3 assigns.
COMBINED_COLUMNS: Final[tuple[str, ...]] = (
    "Sequence Number",
    "Equipment Requirement ID",
    "Option (1/2/3)",
    "Configuration Variant",
)
```

and its `why=` text at the `_assert_columns` call, which currently explains the
five key columns.

`model/vendorjoin.py` — `_by_stated_id` and `_by_position` take the rows they
validate against as a parameter already (`combined_rows`, `combined_at`). Change
the *caller* to pass Tab 2's rows and header index rather than Tab 1's. Find it
in `ingest/sources.py::read_sources`, where `price(...)` receives
`tab.cells, combined_at=tab.at`; those must become the master tab's equivalents.
Leave `_IDENTITY_COLUMNS` alone — the five columns are still what a `Line ID`
digests, and Tab 2 carries all five.

- [x] **Step 4: Run test to verify it passes**

```bash
./.venv/bin/python -m pytest tests/test_matrix_combine.py tests/test_matrix_assertions.py -q
./.venv/bin/python -m pytest tests/test_ingest_sources.py tests/stages tests/test_vendorjoin.py -q
./.venv/bin/python -m pytest -q
```

Expected: all pass. Tests asserting the old Tab 1 shape must be **updated, not
deleted** — a test that read `Drug Name` off Tab 1 was testing something real and
its replacement should assert the plant column that took its place.

Then the end-to-end chain, which is what this task is for:

```bash
./.venv/bin/pharmalayout run artifacts_phase0_3/00_INPUT_drugs.xlsx --out /tmp/phase-b
```

Expected: completes, and `/tmp/phase-b`'s EM2 Tab 1 has 32 columns.

- [x] **Step 5: Commit**

```bash
git add src/pharma_layout/matrix/combine.py src/pharma_layout/ingest/sources.py \
        src/pharma_layout/stages/contracts.py src/pharma_layout/model/vendorjoin.py tests/
git commit -m "feat(matrix): emit the plant equipment register as Tab 1"
```

---

### Task 5: The Summary Tab reports everything §9 asks for

**Files:**
- Modify: `src/pharma_layout/matrix/summary.py`
- Test: `tests/test_matrix_plant.py`

**Interfaces:**
- Consumes: `plant_rows` output via `sheets()` from Task 4; `check_all` from `matrix/assertions.py`.
- Produces: `summary_rows(result, *, rules=None, plant=None)` — same return type, `list[list[object]]`.

Four of §9's ten counts were deferred because they are facts about Tab 1 and Tab 1
was not in the workbook. Task 4 changed that. §9 also asks for a per-normalisation
listing and A13 asks for the assertion results, and both are now derivable.

- [x] **Step 1: Write the failing test**

```python
class TestTheSummaryReportsTheWholeRun:
    """§9 names ten items. Six were reported; the other four described a Tab 1
    that was not in the workbook. A13 has been failing by design and naming
    exactly these -- it should now pass."""

    def test_it_reports_all_ten_of_section_nines_items(self, tracked_matrix: Path) -> None:
        result = combine(tracked_matrix)
        summary = next(s for s in sheets(result, rules=_RULES) if s.title == SUMMARY_TAB)
        stated = {str(row[0]).casefold() for row in summary.rows}
        for wanted in (
            "source rows", "requirement families", "per-option configurations",
            "shared requirements", "dedicated requirements", "split",
            "vendor sizing", "capacity mismatch", "normalisation", "overall",
        ):
            assert any(wanted in item for item in stated), wanted

    def test_it_lists_every_normalisation_by_requirement_option_and_record(
        self, tracked_matrix: Path
    ) -> None:
        """§9: "List every normalization that changes Tab-1 SIP/EM/HVAC wording
        relative to source using Equipment Requirement ID + Option + Source
        Record IDs"."""
        result = combine(tracked_matrix)
        summary = next(s for s in sheets(result, rules=_RULES) if s.title == SUMMARY_TAB)
        cited = [row for row in summary.rows if str(row[0]).startswith("ER-")]
        assert cited, "no per-normalisation rows"
        assert all("/" in str(row[0]) for row in cited)

    def test_a13_now_passes(self, tracked_matrix: Path) -> None:
        result = combine(tracked_matrix)
        built = sheets(result, rules=_RULES)
        a13 = next(a for a in check_all(built) if a.aid == "A13")
        assert a13.passed, a13.detail

    def test_the_verdict_still_refuses_pass_over_a_blocking_failure(self) -> None:
        """A13's other half, which Task 4 must not have loosened."""
        empty = Combined(
            columns=("Process Sequence Number", "type"), combined_rows=(), all_rows=(),
            processed=5, combined=5, not_combined=0,
        )
        summary = next(s for s in sheets(empty) if s.title == SUMMARY_TAB)
        verdict = {str(row[0]).casefold(): str(row[1]) for row in summary.rows}
        assert verdict["overall"] != "PASS"
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_plant.py -k WholeRun -q`
Expected: FAIL — the four deferred labels are absent and A13 reports them missing.

- [x] **Step 3: Write minimal implementation**

`summary_rows` gains the plant rows it now has access to, counting off them
rather than re-deriving:

- **Split / integrated variants** — Tab 1 rows whose `Configuration Variant` is
  not `MAIN`. Zero today, and zero is a true statement about this portfolio
  rather than a placeholder.
- **Vendor-sizing-required rows** — `Capacity Calculation Status ==
  "VENDOR_SIZING_REQUIRED"`. Report the other three of §7's statuses beside it;
  Task 1 made them reachable and a reader comparing counts needs all four.
- **Capacity mismatches detected / repaired** — this generator repairs nothing,
  so the count is the number of rows whose status is not `CALCULATED`, reported
  as *detected*, with repaired stated as 0 and why.
- **GMP normalisations** — rows whose `Engineering Notes` carry a §6 note, split
  by kind (SIP / EM / HVAC / pressure) the way the reference does.
- **The listing** — one row per normalisation, keyed
  `f"{rid} / Option {option} / {source_record_ids}"`, with the changed column
  and a `FROM: … || TO: …` value.
- **The assertions** — `check_all` results, one row each, aid + title + PASS/FAIL
  + detail.

Keep `summary.py` under 500 lines; if the listing pushes it over, the listing is
its own module and `summary.py` imports it.

- [x] **Step 4: Run test to verify it passes**

```bash
./.venv/bin/python -m pytest tests/test_matrix_plant.py tests/test_matrix_assertions.py -q
./.venv/bin/python -m pytest -q
```

Expected: PASS, including A13.

- [x] **Step 5: Commit**

```bash
git add src/pharma_layout/matrix/summary.py tests/test_matrix_plant.py
git commit -m "feat(matrix): report every §9 item on the Summary Tab, A13 included"
```

---

## Self-Review

**Spec coverage.** §7's four capacity statuses → Task 1. §6.3's pressure
normalisation → Task 2. §3's tier-invariant base name → Task 3. §0/§7's Tab 1 →
Task 4. §9's ten items, its normalisation listing and §10 A13 → Task 5. §8's Tab 2
is asserted untouched in Task 4 rather than modified anywhere.

**Not covered here, deliberately.** §4's Configuration Variant splits stay stubbed
to `MAIN` — the tracked portfolio contains no split, so a test would assert
against invented data. §5's full capacity reconciliation across the Tab-1/Tab-2
boundary stays reduced; unit conversion is Step 3 §10 and belongs to Phase C.
Both are inherited from the Step 2 plan's own Self-Review, and Task 5 reports the
`MAIN`-only fact rather than hiding it.

**Type consistency.** `sheets(result, *, rules=None)` and
`write_combined(result, path, *, rules=None)` take the same keyword; `summary_rows`
takes `(result, *, rules=None, plant=None)`. `plant_rows(rows, index, sids, rules)`
keeps its four positional parameters throughout. `Key(source_record_id=…)` is the
only constructor form used after Task 4.

**The risk worth naming.** Task 4's vendor bridge rests on one claim: the ids
`line_id()` yields over Tab 2 equal those it yields over the old Tab 1. That holds
because a group's members agree on all five `KEY_COLUMNS` under `canonical`, which
is what makes them a group. If a future grouping rule relaxes any of those five,
the bridge silently starts producing ids that match nothing — so Task 4's test
suite should assert the two id sets are equal, not merely that the join succeeds.

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-08-20-phase-b-plant-tab-one.md`. Two execution options:

**1. Subagent-Driven (recommended)** — a fresh subagent per task, review between tasks, fast iteration.

**2. Inline Execution** — tasks executed in this session using executing-plans, batched with checkpoints for review.
