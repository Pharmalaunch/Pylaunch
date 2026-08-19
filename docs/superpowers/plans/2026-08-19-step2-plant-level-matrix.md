# Step 2 Plant-Level Equipment Matrix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `pharmalayout combine` emit an Equipment Matrix 2 that conforms to the Step 2 instruction script — a plant equipment register keyed on a stable Equipment Requirement ID, with no product identity in Tab 1.

**Architecture:** A new `matrix/identity.py` derives option-independent requirement families from columns EM1 already carries, and assigns a Sequence Number and `ER-NNNN` that stay the same across Option tiers. A new `matrix/gmp_rules.py` applies §6's plant-level normalisations from rules held in the config pack. `matrix/combine.py` keeps its row-collapsing job and gains nothing else. Tab 1 is rebuilt from families rather than from drug rows; Tab 2 gains a Source Record ID and is otherwise untouched.

**Tech Stack:** Python 3.12, openpyxl, pytest, ruff, mypy. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-08-19-plant-level-spec-migration-design.md`

## Global Constraints

- Every source file stays under 500 lines (`CLAUDE.md`).
- TDD is not optional: the failing test is written and **seen to fail** before the implementation.
- Conventional commits. **Never** add a `Co-Authored-By` trailer — this project's `.claude/settings.json` sets no `attribution.commit`.
- `ruff check src tests` and `mypy src` must be clean before every commit. Do **not** run `ruff format`; the repository has pre-existing drift and CI runs only the linter.
- Stages import no clock and no PRNG. `tests/test_static_guards.py::TestDeterminism` enforces this and must keep passing.
- Sheet names are exact and already correct in `matrix/combine.py`: `COMBINED_TAB = "Equipment and process combined"`, `FULL_TAB = "Matrix all options & processes"`, `SUMMARY_TAB = "Summary Tab"`. Do not rename them.
- Model dataclasses are `@dataclass(frozen=True, slots=True)`, matching `Combined` in `matrix/combine.py:100`.
- Run tests with `./.venv/bin/python -m pytest`.

## Scope

This plan delivers Step 2 only. Stages 4–6 read Tab 1's old shape and **will break** when Task 7 lands; that is the accepted cost of the clean-break decision, and the downstream re-key is a separate plan. Step 3 is a separate plan. Do not attempt either here.

## File Structure

| File | Responsibility |
|---|---|
| `src/pharma_layout/matrix/identity.py` (new) | Source Record IDs, GMP signature, family key, family grouping, stable identity assignment |
| `src/pharma_layout/matrix/gmp_rules.py` (new) | §6.1–6.3 normalisations, reading rules from the config pack |
| `src/pharma_layout/matrix/plant.py` (new) | Tab 1 column list and row construction from families |
| `src/pharma_layout/matrix/assertions.py` (new) | A1–A13 as a callable gate set |
| `src/pharma_layout/config/packs/lut-v2.0.json` (modify) | `gmp_normalisation` rules |
| `src/pharma_layout/matrix/combine.py` (modify) | `sheets()` builds Tab 1 from families; Tab 2 gains SR ID |
| `tests/test_matrix_identity.py` (new) | Tasks 1–5 |
| `tests/test_matrix_gmp_rules.py` (new) | Task 6 |
| `tests/test_matrix_plant.py` (new) | Tasks 7–9 |
| `tests/test_matrix_assertions.py` (new) | Task 10 |

Tab 1 construction goes in `plant.py` rather than `combine.py` because `combine.py` is 412 lines and would cross the 500-line limit.

---

### Task 1: Source Record IDs

**Files:**
- Create: `src/pharma_layout/matrix/identity.py`
- Test: `tests/test_matrix_identity.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `source_record_ids(rows: Sequence[tuple[object, ...]]) -> tuple[str, ...]` — one `SR-NNNNNN` per row, in source order, same length as `rows`.

- [ ] **Step 1: Write the failing test**

```python
"""Plant-level requirement identity (Step 2 §1-§4).

Nothing here reads a workbook. The unit under test is the derivation, so the
rows are tuples built in the test -- which is what lets a grouping rule be
tested against a case the tracked portfolio does not happen to contain.
"""

from __future__ import annotations

from pharma_layout.matrix.identity import source_record_ids


class TestSourceRecordIds:
    def test_one_id_per_row_in_source_order(self) -> None:
        """§1 numbers every nonblank source row exactly once, in the order it
        was read. The order is the traceability: Tab 1 cites these, and a
        reader checking a citation counts down Tab 2."""
        ids = source_record_ids([("a",), ("b",), ("c",)])
        assert ids == ("SR-000001", "SR-000002", "SR-000003")

    def test_ids_are_unique_across_a_realistic_row_count(self) -> None:
        ids = source_record_ids([(n,) for n in range(147)])
        assert len(set(ids)) == 147
        assert ids[-1] == "SR-000147"

    def test_six_digits_survive_a_portfolio_larger_than_this_one(self) -> None:
        """§0 states 1 to 300+ products. Six digits is chosen so the id does not
        change width partway down a large portfolio, which would sort wrongly
        as text."""
        ids = source_record_ids([(n,) for n in range(1000)])
        assert ids[999] == "SR-001000"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.matrix.identity'`

- [ ] **Step 3: Write minimal implementation**

```python
"""Plant-level requirement identity for Step 2.

Step 2's output is a plant equipment register, not a drug register. That change
is carried entirely by the three things in this module: a per-row traceability
id, an option-independent requirement family, and a stable identity for that
family that does not move between Option tiers.

**Nothing here reads a column by position.** Every accessor takes the header
index the caller built, because §1 forbids fixed column letters and a matrix
with one extra column inserted would otherwise be silently misread.
"""

from __future__ import annotations

from collections.abc import Sequence

__all__ = ["source_record_ids"]


def source_record_ids(rows: Sequence[tuple[object, ...]]) -> tuple[str, ...]:
    """§1's `SR-000001…`, one per row, in source order.

    Six digits rather than the minimum: an id that changes width partway down a
    portfolio sorts wrongly as text, and §0 puts the ceiling at 300+ products
    rather than at a number this can be fitted to.

    A counter is right here and wrong as durable identity -- inserting a row
    renumbers every row below it. `model/lineid.py` is what survives an edit;
    this is what cites a position within one workbook.
    """
    return tuple(f"SR-{n:06d}" for n in range(1, len(rows) + 1))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py -q`
Expected: PASS, 3 tests

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/matrix/identity.py tests/test_matrix_identity.py
git commit -m "feat(matrix): number every source row for Tab-1 traceability"
```

---

### Task 2: The tier-invariant GMP signature

**Files:**
- Modify: `src/pharma_layout/matrix/identity.py`
- Test: `tests/test_matrix_identity.py`

**Interfaces:**
- Consumes: `source_record_ids` (unused here).
- Produces: `GMP_FIELDS: tuple[str, ...]` (the ten column names); `GmpSignature` frozen dataclass with fields `contact_product, material, cip_required, sip_required, cleaning_method, cleanroom_grade, containment, environmental_monitoring, utilities, hvac`, all `str`; `gmp_signature(row: tuple[object, ...], index: Mapping[str, int], *, sip: str | None = None) -> GmpSignature`.

- [ ] **Step 1: Write the failing test**

```python
import pytest

from pharma_layout.matrix.identity import GMP_FIELDS, GmpSignature, gmp_signature

_INDEX = {name: position for position, name in enumerate(GMP_FIELDS)}


def _row(**over: str) -> tuple[object, ...]:
    values = {name: f"{name}-value" for name in GMP_FIELDS}
    values.update(over)
    return tuple(values[name] for name in GMP_FIELDS)


class TestTheGmpSignature:
    def test_it_carries_the_ten_measured_tier_invariant_fields(self) -> None:
        sig = gmp_signature(_row(), _INDEX)
        assert isinstance(sig, GmpSignature)
        assert sig.cleanroom_grade == "Cleanroom Grade-value"
        assert sig.containment == "Differential Pressure Requirement-value"

    @pytest.mark.parametrize(
        "column",
        ["Validation Requirement", "Automation Level", "PLC Required", "SCADA Compatible"],
    )
    def test_the_tier_varying_columns_are_not_in_it(self, column: str) -> None:
        """Measured against the tracked portfolio: each of these differs across
        all 49 drug-operation triples. Any of them in the signature gives one
        plant function a different Equipment Requirement ID in every Option,
        which is the one thing §4 forbids."""
        assert column not in GMP_FIELDS

    def test_it_folds_for_comparison_but_not_for_display(self) -> None:
        """§1 normalises only for comparison. Two rows differing by case or
        run of spaces are the same requirement; the source display text is
        Tab 2's business and is never rewritten here."""
        a = gmp_signature(_row(**{"Cleaning Method": "Clean In  Place"}), _INDEX)
        b = gmp_signature(_row(**{"Cleaning Method": "clean in place"}), _INDEX)
        assert a == b

    def test_an_overridden_sip_replaces_the_source_value(self) -> None:
        """§6.1's normalisation decides the plant requirement, and the family
        key must group on the normalised value -- otherwise an autoclave whose
        SIP was corrected lands in a different family from its twin."""
        sig = gmp_signature(_row(**{"SIP Required": "Yes"}), _INDEX, sip="No")
        assert sig.sip_required == "no"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py -q`
Expected: FAIL — `ImportError: cannot import name 'GMP_FIELDS'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/pharma_layout/matrix/identity.py`:

```python
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

__all__ = ["GMP_FIELDS", "GmpSignature", "gmp_signature", "source_record_ids"]

#: The hard-GMP architecture §3 groups on, restricted to what is tier-invariant.
#:
#: Measured across every drug-operation triple in the tracked portfolio: these
#: ten are identical in all three Options, and `Validation Requirement`,
#: `Automation Level`, `PLC Required` and `SCADA Compatible` are not. The four
#: excluded ones are still carried into Tab 1 as columns -- they describe the
#: configuration, which is what Option means -- but a key containing any of them
#: could not keep ER-0007 stable across Options, which §4 requires.
GMP_FIELDS: Final = (
    "Contact Product? (Yes/No)",
    "Material of Construction",
    "CIP Required",
    "SIP Required",
    "Cleaning Method",
    "Cleanroom Grade",
    "Differential Pressure Requirement",
    "Environmental Monitoring Requirement",
    "Utility Requirements",
    "HVAC Classification",
)


def _fold(value: object) -> str:
    """§1's comparison normalisation: trim, collapse runs, case-fold."""
    return " ".join(str("" if value is None else value).split()).casefold()


@dataclass(frozen=True, slots=True)
class GmpSignature:
    """The part of a requirement that decides whether two rows may share a machine."""

    contact_product: str
    material: str
    cip_required: str
    sip_required: str
    cleaning_method: str
    cleanroom_grade: str
    containment: str
    environmental_monitoring: str
    utilities: str
    hvac: str


def gmp_signature(
    row: tuple[object, ...],
    index: Mapping[str, int],
    *,
    sip: str | None = None,
) -> GmpSignature:
    """One row's tier-invariant GMP architecture, folded for comparison.

    ``sip`` overrides the source cell where §6.1's normalisation has decided the
    plant requirement differs from the product-level record. The key must group
    on the normalised value, or a corrected autoclave lands in a different
    family from an identical one that needed no correction.
    """
    read = [_fold(row[index[name]]) for name in GMP_FIELDS]
    if sip is not None:
        read[GMP_FIELDS.index("SIP Required")] = _fold(sip)
    return GmpSignature(*read)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py -q`
Expected: PASS, 9 tests

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/matrix/identity.py tests/test_matrix_identity.py
git commit -m "feat(matrix): the tier-invariant half of a requirement's GMP architecture"
```

---

### Task 3: The base equipment name

**Files:**
- Modify: `src/pharma_layout/matrix/identity.py`
- Test: `tests/test_matrix_identity.py`

**Interfaces:**
- Produces: `equipment_base(row: tuple[object, ...], index: Mapping[str, int]) -> str` — `Equipment Name` with the `Automation Level` prefix removed, whitespace collapsed, display case preserved.

- [ ] **Step 1: Write the failing test**

```python
from pharma_layout.matrix.identity import equipment_base

_NAME_INDEX = {"Equipment Name": 0, "Automation Level": 1}


class TestTheBaseEquipmentName:
    def test_it_removes_the_tier_prefix(self) -> None:
        """Measured, Step 1 writes "{Automation Level} {Category} for
        {Operation}". The tier wording is the Automation Level cell itself, so
        this is the removal of a known prefix rather than a word list."""
        row = ("Fully Automated Vial Filling System for Aseptic Filling", "Fully Automated")
        assert equipment_base(row, _NAME_INDEX) == "Vial Filling System for Aseptic Filling"

    def test_all_three_tiers_reduce_to_the_same_base(self) -> None:
        """This is the property the family key rests on."""
        bases = {
            equipment_base((f"{level} Vial Filling System for Aseptic Filling", level), _NAME_INDEX)
            for level in (
                "Fully Automated",
                "Semi-Automated (PLC-Assisted / RABS)",
                "Manual (Operator-Controlled)",
            )
        }
        assert bases == {"Vial Filling System for Aseptic Filling"}

    def test_a_name_without_the_prefix_is_unchanged(self) -> None:
        """A supplied matrix need not follow Step 1's naming. Stripping
        something that is not there would take real words off the front."""
        row = ("Lyophilizer", "Fully Automated")
        assert equipment_base(row, _NAME_INDEX) == "Lyophilizer"

    def test_an_empty_automation_level_strips_nothing(self) -> None:
        row = ("Vial Filling System", "")
        assert equipment_base(row, _NAME_INDEX) == "Vial Filling System"

    def test_display_case_survives(self) -> None:
        """Folding belongs to the key, not to the value written into Tab 1."""
        row = ("Fully Automated CIP Skid", "Fully Automated")
        assert equipment_base(row, _NAME_INDEX) == "CIP Skid"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py -q`
Expected: FAIL — `ImportError: cannot import name 'equipment_base'`

- [ ] **Step 3: Write minimal implementation**

```python
def equipment_base(row: tuple[object, ...], index: Mapping[str, int]) -> str:
    """`Equipment Name` with the tier prefix removed, display text preserved.

    §3 asks for the "normalized base Equipment Name ... excluding purely
    commercial/automation tier wording". Measured, Step 1 writes
    ``"{Automation Level} {Category} for {Operation}"`` -- so the wording to
    exclude is the Automation Level cell, and removing it is exact rather than a
    guess at which adjectives are commercial.

    A name that does not start with the prefix is returned unchanged. A supplied
    matrix need not follow Step 1's convention, and stripping a prefix that is
    not there would take real words off the front of the name.
    """
    name = " ".join(str(row[index["Equipment Name"]] or "").split())
    level = " ".join(str(row[index["Automation Level"]] or "").split())
    if level and name.casefold().startswith(level.casefold()):
        name = name[len(level):]
    return " ".join(name.split())
```

- [ ] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py -q`
Expected: PASS, 14 tests

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/matrix/identity.py tests/test_matrix_identity.py
git commit -m "feat(matrix): strip the tier prefix off an equipment name"
```

---

### Task 4: The family key and grouping

**Files:**
- Modify: `src/pharma_layout/matrix/identity.py`
- Test: `tests/test_matrix_identity.py`

**Interfaces:**
- Produces: `FamilyKey` frozen dataclass with `category: str, equipment_base: str, function: str, gmp: GmpSignature`; `family_key(row, index, *, sip: str | None = None) -> FamilyKey`; `group_families(rows: Sequence[tuple[object, ...]], index: Mapping[str, int]) -> dict[FamilyKey, list[int]]` returning row **positions**, not rows, so callers keep their own row objects.

- [ ] **Step 1: Write the failing test**

```python
from pharma_layout.matrix.identity import FamilyKey, family_key, group_families

_COLS = (
    "Equipment Name", "Automation Level", "Equipment Category", "Equipment Function",
    "Dosage Form", "Drug Name", *GMP_FIELDS,
)
_FULL = {name: position for position, name in enumerate(_COLS)}


def _matrix_row(**over: str) -> tuple[object, ...]:
    values = {name: f"{name}-value" for name in _COLS}
    values["Equipment Name"] = "Fully Automated Vial Filling System"
    values["Automation Level"] = "Fully Automated"
    values.update(over)
    return tuple(values[name] for name in _COLS)


class TestTheFamilyKey:
    def test_three_tiers_of_one_operation_are_one_family(self) -> None:
        rows = [
            _matrix_row(**{"Equipment Name": f"{level} Vial Filling System",
                           "Automation Level": level})
            for level in ("Fully Automated", "Semi-Automated (PLC-Assisted / RABS)",
                          "Manual (Operator-Controlled)")
        ]
        assert len(group_families(rows, _FULL)) == 1

    def test_two_drugs_sharing_a_machine_are_one_family(self) -> None:
        """The whole point of the plant view. Drug Name and Dosage Form are
        product identity, which §3 forbids as grouping keys -- and measured,
        including Dosage Form stopped every shared machine from merging."""
        rows = [
            _matrix_row(**{"Drug Name": "Artesunate", "Dosage Form": "Powder for Injection"}),
            _matrix_row(**{"Drug Name": "Pantoprazole", "Dosage Form": "Liquid Injection"}),
        ]
        assert len(group_families(rows, _FULL)) == 1

    def test_a_different_cleanroom_grade_is_a_different_family(self) -> None:
        """§3: rows whose sterile boundary or grade differ cannot be one
        physical requirement, however alike their names."""
        rows = [
            _matrix_row(**{"Cleanroom Grade": "Grade A"}),
            _matrix_row(**{"Cleanroom Grade": "Grade C"}),
        ]
        assert len(group_families(rows, _FULL)) == 2

    def test_a_different_contact_state_is_a_different_family(self) -> None:
        rows = [
            _matrix_row(**{"Contact Product? (Yes/No)": "Yes"}),
            _matrix_row(**{"Contact Product? (Yes/No)": "No"}),
        ]
        assert len(group_families(rows, _FULL)) == 2

    def test_grouping_returns_positions_in_source_order(self) -> None:
        rows = [_matrix_row(), _matrix_row(**{"Cleanroom Grade": "Grade C"}), _matrix_row()]
        groups = group_families(rows, _FULL)
        assert sorted(groups.values(), key=len) == [[1], [0, 2]]

    def test_the_key_is_hashable_and_comparable(self) -> None:
        """It is a dict key and a sort tiebreak, so it must be both."""
        one, two = family_key(_matrix_row(), _FULL), family_key(_matrix_row(), _FULL)
        assert one == two
        assert len({one, two}) == 1
        assert isinstance(one, FamilyKey)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py -q`
Expected: FAIL — `ImportError: cannot import name 'FamilyKey'`

- [ ] **Step 3: Write minimal implementation**

```python
@dataclass(frozen=True, slots=True)
class FamilyKey:
    """What makes two source rows one plant equipment requirement.

    **There is no technology term.** §3 asks for "intended process technology",
    but EM1 has no such column and both candidates fail: `Dosage Form` is product
    identity, which the same section forbids as a grouping key, and
    `Detailed Process Description` is prose that varies with wording. Measured,
    a key carrying Dosage Form produced 49 families with none shared between the
    two drugs -- the exact outcome the plant view exists to avoid. Category, base
    name, function and the GMP signature already express the equipment's
    technology, and are what §3's shareability rules actually test.
    """

    category: str
    equipment_base: str
    function: str
    gmp: GmpSignature


def family_key(
    row: tuple[object, ...],
    index: Mapping[str, int],
    *,
    sip: str | None = None,
) -> FamilyKey:
    """The option-independent family this row belongs to."""
    return FamilyKey(
        category=_fold(row[index["Equipment Category"]]),
        equipment_base=_fold(equipment_base(row, index)),
        function=_fold(row[index["Equipment Function"]]),
        gmp=gmp_signature(row, index, sip=sip),
    )


def group_families(
    rows: Sequence[tuple[object, ...]],
    index: Mapping[str, int],
) -> dict[FamilyKey, list[int]]:
    """Row positions by family, each list in source order.

    Positions rather than rows: the caller holds the rows already, and handing
    back copies would make it possible for two readers to disagree about which
    object a Source Record ID names.
    """
    families: dict[FamilyKey, list[int]] = {}
    for position, row in enumerate(rows):
        families.setdefault(family_key(row, index), []).append(position)
    return families
```

- [ ] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py -q`
Expected: PASS, 20 tests

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/matrix/identity.py tests/test_matrix_identity.py
git commit -m "feat(matrix): group source rows into plant equipment requirements"
```

---

### Task 5: Stable identity under a total order

**Files:**
- Modify: `src/pharma_layout/matrix/identity.py`
- Test: `tests/test_matrix_identity.py`

**Interfaces:**
- Produces: `Requirement` frozen dataclass with `sequence: int, rid: str, key: FamilyKey, positions: tuple[int, ...]`; `assign_identity(rows, index) -> tuple[Requirement, ...]` ordered by §4's rule with the family key as a total-order tiebreak.

- [ ] **Step 1: Write the failing test**

```python
from pharma_layout.matrix.identity import Requirement, assign_identity

_ORDER_COLS = (*_COLS, "Process Sequence Number", "Manufacturing Stage",
               "Manufacturing Operation", "Option (1/2/3)")
_ORDER = {name: position for position, name in enumerate(_ORDER_COLS)}


def _ordered_row(**over: str) -> tuple[object, ...]:
    values = {name: f"{name}-value" for name in _ORDER_COLS}
    values["Equipment Name"] = "Fully Automated Vial Filling System"
    values["Automation Level"] = "Fully Automated"
    values["Process Sequence Number"] = "10"
    values.update(over)
    return tuple(values[name] for name in _ORDER_COLS)


class TestStableIdentity:
    def test_an_id_is_the_same_in_every_option(self) -> None:
        """§4: "the same requirement remains ER-0007 in Option 1, 2 and 3"."""
        rows = [
            _ordered_row(**{"Option (1/2/3)": option,
                            "Equipment Name": f"{level} Vial Filling System",
                            "Automation Level": level})
            for option, level in (
                ("1 - Premium", "Fully Automated"),
                ("2 - Budget", "Semi-Automated (PLC-Assisted / RABS)"),
                ("3 - Lowest-cost", "Manual (Operator-Controlled)"),
            )
        ]
        found = assign_identity(rows, _ORDER)
        assert len(found) == 1
        assert found[0].rid == "ER-0001"
        assert len(found[0].positions) == 3

    def test_ids_and_sequences_run_from_one(self) -> None:
        rows = [_ordered_row(**{"Process Sequence Number": "20"}),
                _ordered_row(**{"Process Sequence Number": "10",
                                "Cleanroom Grade": "Grade A"})]
        found = assign_identity(rows, _ORDER)
        assert [r.sequence for r in found] == [1, 2]
        assert [r.rid for r in found] == ["ER-0001", "ER-0002"]

    def test_the_earliest_process_step_is_numbered_first(self) -> None:
        rows = [_ordered_row(**{"Process Sequence Number": "90"}),
                _ordered_row(**{"Process Sequence Number": "10",
                                "Cleanroom Grade": "Grade A"})]
        found = assign_identity(rows, _ORDER)
        assert found[0].key.gmp.cleanroom_grade == "grade a"

    def test_families_tying_on_every_stated_field_still_order_the_same_way(self) -> None:
        """§4's order is not total: two families can tie on sequence, stage,
        process, category and function. Without a further tiebreak their ER
        numbers would swap between runs and every downstream join would break in
        silence. The key itself breaks the tie."""
        def build() -> tuple[str, ...]:
            rows = [_ordered_row(**{"Material of Construction": moc})
                    for moc in ("SS316L", "SS304")]
            return tuple(r.rid for r in assign_identity(rows, _ORDER))

        first = build()
        assert len(set(first)) == 2
        assert all(build() == first for _ in range(5))

    def test_it_returns_requirements(self) -> None:
        found = assign_identity([_ordered_row()], _ORDER)
        assert isinstance(found[0], Requirement)
        assert found[0].positions == (0,)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py -q`
Expected: FAIL — `ImportError: cannot import name 'Requirement'`

- [ ] **Step 3: Write minimal implementation**

```python
@dataclass(frozen=True, slots=True)
class Requirement:
    """One plant equipment requirement, with the identity §4 keeps stable."""

    sequence: int
    rid: str
    key: FamilyKey
    positions: tuple[int, ...]


def _sequence_of(row: tuple[object, ...], index: Mapping[str, int]) -> int:
    """The row's process step, or 0 where it does not state one."""
    text = str(row[index["Process Sequence Number"]] or "").strip()
    return int(text) if text.isdigit() else 0


def assign_identity(
    rows: Sequence[tuple[object, ...]],
    index: Mapping[str, int],
) -> tuple[Requirement, ...]:
    """§4's Sequence Number and `ER-NNNN`, assigned after families are settled.

    The order is §4's -- minimum source process sequence, then stage, process,
    category, function -- with the family key appended.

    **The appended key is not decoration.** §4's five fields are not a total
    order: two families can tie on all of them and differ only in, say, material
    of construction. Ties broken by dictionary order would renumber between runs,
    and an Equipment Requirement ID that moves is worse than no identity at all,
    because everything downstream joins on it and nothing would report the swap.
    """
    families = group_families(rows, index)

    def order(item: tuple[FamilyKey, list[int]]) -> tuple[object, ...]:
        key, positions = item
        head = rows[positions[0]]
        return (
            min(_sequence_of(rows[p], index) for p in positions),
            _fold(head[index["Manufacturing Stage"]]),
            _fold(head[index["Manufacturing Operation"]]),
            key.category,
            key.function,
            repr(key),
        )

    return tuple(
        Requirement(sequence=n, rid=f"ER-{n:04d}", key=key, positions=tuple(positions))
        for n, (key, positions) in enumerate(sorted(families.items(), key=order), 1)
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py -q`
Expected: PASS, 25 tests

- [ ] **Step 5: Check the module against the size limit and commit**

```bash
wc -l src/pharma_layout/matrix/identity.py   # must be under 500
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
git add src/pharma_layout/matrix/identity.py tests/test_matrix_identity.py
git commit -m "feat(matrix): give every requirement an identity that survives its Option"
```

---

### Task 6: The §6 plant-level normalisations

**Files:**
- Create: `src/pharma_layout/matrix/gmp_rules.py`
- Modify: `src/pharma_layout/config/packs/lut-v2.0.json`
- Test: `tests/test_matrix_gmp_rules.py`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces: `normalise_sip(category: str, name: str, source: str, rules: Mapping[str, Any]) -> tuple[str, str]` returning `(value, note)` where an empty note means unchanged; `normalise_em(grade: str, source: str, rules) -> tuple[str, str]`; `normalise_hvac(value: str, rules) -> tuple[str, str]`.

- [ ] **Step 1: Write the failing test**

```python
"""Step 2 §6 -- plant-level GMP wording.

§6 changes what Tab 1 says about a requirement without touching the product-level
record in Tab 2, and §9 requires every such change to be reported. So each rule
returns its note as well as its value: a normalisation nobody can see is a
normalisation nobody can check.
"""

from __future__ import annotations

from pharma_layout.matrix.gmp_rules import normalise_em, normalise_hvac, normalise_sip

_RULES = {
    "sip": {"cycle_equipment": ["autoclave", "washer", "dry-heat", "depyrogenation tunnel"]},
    "em": {"grade_a_prefixes": ["grade a"],
           "grade_a_text": "Non-viable particle monitoring continuously throughout critical "
                           "processing; viable monitoring throughout critical aseptic operations "
                           "using a CCS/risk-based combination of suitable methods that does not "
                           "compromise Grade A conditions."},
    "hvac": {"label": "DESIGN BASIS - VERIFY BY CCS/HVAC DESIGN/RECOVERY STUDY"},
}


class TestSipTerminology:
    def test_a_sterilising_unit_is_not_sip_equipment(self) -> None:
        """§6.1 -- an autoclave runs a sterilisation cycle; that is not the same
        as an installed process circuit being sterilised in place."""
        value, note = normalise_sip("Autoclave", "Double-Door Autoclave", "Yes", _RULES)
        assert value == "No"
        assert "sterilisation cycle" in note

    def test_a_real_sip_circuit_keeps_its_yes(self) -> None:
        value, note = normalise_sip("Bulk Hold Vessel", "Jacketed Vessel", "Yes", _RULES)
        assert value == "Yes"
        assert note == ""

    def test_a_no_is_never_promoted(self) -> None:
        """The rule only ever removes a claim. Turning a No into a Yes would be
        inventing a requirement the source did not state."""
        value, note = normalise_sip("Autoclave", "Double-Door Autoclave", "No", _RULES)
        assert value == "No"
        assert note == ""


class TestEnvironmentalMonitoring:
    def test_grade_a_gets_operation_based_wording(self) -> None:
        """§6.2 forbids reducing Grade A viable monitoring to a per-shift line."""
        value, note = normalise_em("Grade A", "Once per shift", _RULES)
        assert "CCS/risk-based" in value
        assert note

    def test_other_grades_keep_their_source_wording(self) -> None:
        """§6.2 -- do not invent a universal sampling frequency for B/C/D."""
        value, note = normalise_em("Grade C", "Risk-based per CCS", _RULES)
        assert value == "Risk-based per CCS"
        assert note == ""


class TestHvacLanguage:
    def test_a_numeric_value_is_labelled_a_design_basis(self) -> None:
        """§6.3 -- ACH and pressure numbers are planning bases, not regulatory
        constants."""
        value, note = normalise_hvac("Grade D, 20 ACH", _RULES)
        assert "DESIGN BASIS" in value
        assert note

    def test_an_empty_value_is_left_alone(self) -> None:
        value, note = normalise_hvac("", _RULES)
        assert value == ""
        assert note == ""
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_gmp_rules.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.matrix.gmp_rules'`

- [ ] **Step 3: Write minimal implementation**

Create `src/pharma_layout/matrix/gmp_rules.py`:

```python
"""Step 2 §6 -- the plant requirement's wording, where it differs from the source.

§6 normalises what Tab 1 says about SIP, environmental monitoring and HVAC. It
never edits Tab 2: the product-level record is what the source stated, and this
is what the plant is being asked to buy.

**Every rule returns its note.** §9 requires the Summary Tab to list every
normalisation that changes Tab-1 wording, by requirement, option and source
record. A rule that returned only its value would make that report impossible to
build without running the rule twice and diffing it.

The rules themselves live in the config pack rather than here. A GMP judgement
an engineer can read and correct in a reviewed file is worth more than one
spelled into a conditional, and §6 is explicit that these are judgements about
wording rather than derivations from data.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

__all__ = ["normalise_em", "normalise_hvac", "normalise_sip"]

_SIP_NOTE = (
    "SIP normalised to No: the unit performs a sterilisation or depyrogenation "
    "cycle; no installed process circuit is sterilised in place (§6.1)."
)
_EM_NOTE = "Grade A environmental monitoring stated per operation and CCS rather than by frequency (§6.2)."
_HVAC_NOTE = "HVAC value labelled a design basis rather than a regulatory constant (§6.3)."


def normalise_sip(
    category: str,
    name: str,
    source: str,
    rules: Mapping[str, Any],
) -> tuple[str, str]:
    """§6.1 -- separate sterilisation equipment from sterilisation-in-place.

    Only ever removes a claim. Promoting a No to a Yes would invent a requirement
    the source never stated, and §6.1 asks for the opposite correction.
    """
    if not str(source).strip().casefold().startswith("y"):
        return source, ""
    haystack = f"{category} {name}".casefold()
    words = rules.get("sip", {}).get("cycle_equipment", ())
    if any(str(word).casefold() in haystack for word in words):
        return "No", _SIP_NOTE
    return source, ""


def normalise_em(grade: str, source: str, rules: Mapping[str, Any]) -> tuple[str, str]:
    """§6.2 -- Grade A monitoring is stated per operation, never per shift."""
    em = rules.get("em", {})
    folded = str(grade).casefold()
    if any(folded.startswith(str(p).casefold()) for p in em.get("grade_a_prefixes", ())):
        return str(em.get("grade_a_text", source)), _EM_NOTE
    return source, ""


def normalise_hvac(value: str, rules: Mapping[str, Any]) -> tuple[str, str]:
    """§6.3 -- a numeric HVAC figure is a planning basis, and says so."""
    text = str(value).strip()
    if not text:
        return text, ""
    label = str(rules.get("hvac", {}).get("label", "")).strip()
    return (f"{text} — {label}" if label else text), (_HVAC_NOTE if label else "")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_gmp_rules.py -q`
Expected: PASS, 7 tests

- [ ] **Step 5: Add the rules to the config pack**

Add a `gmp_normalisation` object at the top level of `src/pharma_layout/config/packs/lut-v2.0.json`, with exactly the three sub-objects the tests use: `sip.cycle_equipment` (list of substrings), `em.grade_a_prefixes` and `em.grade_a_text`, `hvac.label`. Use the literal values from `_RULES` in the test above.

Then confirm the pack still validates:

```bash
./.venv/bin/python -m pytest tests/test_config.py -q
```

- [ ] **Step 6: Commit**

```bash
git add src/pharma_layout/matrix/gmp_rules.py src/pharma_layout/config/packs/lut-v2.0.json tests/test_matrix_gmp_rules.py
git commit -m "feat(matrix): state the plant's GMP wording where it differs from the source"
```

---

### Task 7: Tab 1 — the 32 plant columns

**Files:**
- Create: `src/pharma_layout/matrix/plant.py`
- Test: `tests/test_matrix_plant.py`

**Interfaces:**
- Consumes: `assign_identity`, `Requirement`, `equipment_base` from `identity.py`; the three `normalise_*` functions from `gmp_rules.py`.
- Produces: `PLANT_COLUMNS: tuple[str, ...]` (exactly 32, in §7's order); `plant_rows(rows, index, sids, rules) -> tuple[tuple[object, ...], ...]` — one row per requirement × Option, and `notes(...)` folded in as the last column.

- [ ] **Step 1: Write the failing test**

```python
"""Step 2 §7 -- Tab 1, the plant equipment purchasing driver.

The assertion that matters most here is the one about what is absent. §0 says
Tab 1 "is not a drug register", and A3 makes that testable: no product identity,
in a column name or in a cell.
"""

from __future__ import annotations

from pharma_layout.matrix.plant import PLANT_COLUMNS, plant_rows

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}, "hvac": {"label": "DESIGN BASIS"}}


class TestTheColumnList:
    def test_it_is_the_thirty_two_the_script_names(self) -> None:
        assert len(PLANT_COLUMNS) == 32

    def test_sequence_number_is_first(self) -> None:
        """§7's column rule opens with it, and A3 checks it."""
        assert PLANT_COLUMNS[0] == "Sequence Number"

    def test_no_product_identity_column_exists(self) -> None:
        banned = {"drug name", "ingredient", "strength", "dosage form"}
        assert not {c.casefold() for c in PLANT_COLUMNS} & banned


class TestTheRows:
    def test_one_row_per_requirement_and_option(self, plant_fixture) -> None:
        rows, index, sids = plant_fixture
        built = plant_rows(rows, index, sids, _RULES)
        assert len(built) == 3          # one family, three Options
        assert {r[PLANT_COLUMNS.index("Equipment Requirement ID")] for r in built} == {"ER-0001"}

    def test_every_row_cites_its_source_records(self, plant_fixture) -> None:
        """§7 -- Source Record IDs are the audit link to Tab 2, and are what
        make product identity unnecessary in Tab 1."""
        rows, index, sids = plant_fixture
        built = plant_rows(rows, index, sids, _RULES)
        cited = built[0][PLANT_COLUMNS.index("Source Record IDs")]
        assert cited.startswith("SR-")

    def test_stages_and_processes_are_joined_and_deduplicated(self, plant_fixture) -> None:
        """§7 -- unique values in process order joined by " ; ", not repeated
        once per drug."""
        rows, index, sids = plant_fixture
        built = plant_rows(rows, index, sids, _RULES)
        served = built[0][PLANT_COLUMNS.index("Manufacturing Process(es) Served")]
        assert served.count(";") == 0   # one distinct process in the fixture

    def test_capacity_status_is_one_of_the_four_values(self, plant_fixture) -> None:
        rows, index, sids = plant_fixture
        built = plant_rows(rows, index, sids, _RULES)
        allowed = {"CALCULATED", "VENDOR_SIZING_REQUIRED", "UNIT_BASIS_UNRESOLVED", "SCHEDULING_REQUIRED"}
        assert {r[PLANT_COLUMNS.index("Capacity Calculation Status")] for r in built} <= allowed

    def test_no_cell_leaks_a_drug_name(self, plant_fixture) -> None:
        """A3 checks cells as well as headers -- §0 forbids product identity
        being "embedded in its equipment requirement text"."""
        rows, index, sids = plant_fixture
        built = plant_rows(rows, index, sids, _RULES)
        assert not any("Artesunate" in str(cell) for row in built for cell in row)
```

Add the fixture to `tests/test_matrix_plant.py`:

```python
import pytest

from pharma_layout.matrix.identity import GMP_FIELDS, source_record_ids

_COLS = ("Drug Name", "Dosage Form", "Option (1/2/3)", "Manufacturing Stage",
         "Manufacturing Operation", "Process Sequence Number", "Equipment Category",
         "Equipment Name", "Equipment Function", "Automation Level", "PLC Required",
         "SCADA Compatible", "Validation Requirement", "IQ/OQ/PQ Required",
         "Calibration Requirement", "Regulatory References", "Engineering Notes",
         "Number of Equipment Required", "Daily Production", *GMP_FIELDS)


@pytest.fixture
def plant_fixture():
    index = {name: position for position, name in enumerate(_COLS)}
    rows = []
    for option, level in (("1 - Premium", "Fully Automated"),
                          ("2 - Budget", "Semi-Automated (PLC-Assisted / RABS)"),
                          ("3 - Lowest-cost", "Manual (Operator-Controlled)")):
        values = {name: f"{name}-value" for name in _COLS}
        values.update({
            "Drug Name": "Artesunate", "Option (1/2/3)": option,
            "Manufacturing Operation": "Aseptic Filling", "Process Sequence Number": "10",
            "Equipment Category": "Vial Filling System", "Automation Level": level,
            "Equipment Name": f"{level} Vial Filling System",
            "Number of Equipment Required": "2", "Daily Production": "33000",
        })
        rows.append(tuple(values[name] for name in _COLS))
    return rows, index, source_record_ids(rows)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_plant.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.matrix.plant'`

- [ ] **Step 3: Write minimal implementation**

Create `src/pharma_layout/matrix/plant.py` defining `PLANT_COLUMNS` as the 32 names in §7's order:

```
Sequence Number, Equipment Requirement ID, Option (1/2/3), Configuration Variant,
Manufacturing Stage(s), Manufacturing Process(es) Served, Equipment Category,
Equipment Name / Plant Requirement, Equipment Function,
Plant Capacity Requirement / Demand Basis, Conceptual Number of Equipment Required,
Material of Construction, Contact Product? (Yes/No), CIP Required, SIP Required,
Cleaning Method, Automation Level, PLC Required, SCADA Compatible,
Utility Requirements, HVAC Classification / Design Basis, Cleanroom Grade,
Differential Pressure / Containment Requirement, Environmental Monitoring Requirement,
Validation Requirement, IQ/OQ/PQ Required, Calibration Requirement,
Regulatory References, Source Record IDs, Sharing / Scheduling Basis,
Capacity Calculation Status, Engineering Notes
```

and `plant_rows()` which, for each `Requirement` from `assign_identity` and each Option within it:

- takes the first member row as the source of tier-invariant values;
- joins unique `Manufacturing Stage` and `Manufacturing Operation` values with `" ; "`;
- sums `Daily Production` across the Option's member rows for the demand basis;
- sets `Conceptual Number of Equipment Required` to the shared value when every member agrees and it is numeric, else `TBD-VENDOR-SIZING`;
- sets `Capacity Calculation Status` to `CALCULATED` in the first case and `VENDOR_SIZING_REQUIRED` in the second;
- sets `Configuration Variant` to `MAIN` — splits are out of scope for this plan and get their own task when a portfolio exercises one;
- runs the three `normalise_*` functions and joins their non-empty notes into `Engineering Notes`;
- writes `Sharing / Scheduling Basis` as `Shared across N source records.` when the Option has more than one member, else `Dedicated.`

- [ ] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_plant.py -q`
Expected: PASS, 9 tests

- [ ] **Step 5: Commit**

```bash
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
git add src/pharma_layout/matrix/plant.py tests/test_matrix_plant.py
git commit -m "feat(matrix): build Tab 1 as a plant equipment register"
```

---

### Task 8: Tab 2 gains its Source Record ID

**Files:**
- Modify: `src/pharma_layout/matrix/combine.py:370-400` (`sheets`)
- Test: `tests/test_matrix_combine.py`

**Interfaces:**
- Consumes: `source_record_ids` from `identity.py`.
- Produces: no new symbol. `sheets()` keeps its signature `(result: Combined) -> tuple[Sheet, ...]`; the `FULL_TAB` sheet's `columns` becomes `("Source Record ID", *result.source_columns)` and each row gains its id in front.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_matrix_combine.py`:

```python
class TestTabTwoIsTheProductLevelRecord:
    def test_source_record_id_is_the_first_column(self, tmp_path: Path) -> None:
        """§8 -- Tab 2 prepends the id and then copies every original column in
        original order. It is the bridge Tab 1 cites instead of naming a drug."""
        result = combine(_tracked_matrix())
        full = next(s for s in sheets(result) if s.title == FULL_TAB)
        assert full.columns[0] == "Source Record ID"
        assert full.columns[1:] == result.source_columns

    def test_every_source_row_appears_once_with_a_unique_id(self) -> None:
        """A1 and A11 together: nothing added, nothing lost, nothing renamed."""
        result = combine(_tracked_matrix())
        full = next(s for s in sheets(result) if s.title == FULL_TAB)
        ids = [row[0] for row in full.rows]
        assert len(ids) == len(result.all_rows)
        assert len(set(ids)) == len(ids)

    def test_the_original_values_are_untouched(self) -> None:
        """§8 forbids combining, deduplicating, rewriting or normalising here."""
        result = combine(_tracked_matrix())
        full = next(s for s in sheets(result) if s.title == FULL_TAB)
        assert tuple(full.rows[0][1:]) == tuple(result.all_rows[0])
```

Add the helper `_tracked_matrix()` to the same file, returning the path to the fixture the existing tests already use.

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_combine.py -k TabTwo -q`
Expected: FAIL — `assert 'Source Record ID' == <first source column>`

- [ ] **Step 3: Write minimal implementation**

In `sheets()`, build the `FULL_TAB` sheet from `source_record_ids(result.all_rows)`, prepending the header and each row's id.

- [ ] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_combine.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/matrix/combine.py tests/test_matrix_combine.py
git commit -m "feat(matrix): cite every source row by id on Tab 2"
```

---

### Task 9: The Summary Tab reports the run

**Files:**
- Modify: `src/pharma_layout/matrix/combine.py` (`sheets`)
- Test: `tests/test_matrix_plant.py`

**Interfaces:**
- Produces: no new symbol; the `SUMMARY_TAB` sheet gains the counts §9 lists.

- [ ] **Step 1: Write the failing test**

```python
class TestTheSummaryTab:
    def test_it_reports_every_count_the_script_asks_for(self) -> None:
        """§9 names them. A summary missing one is how an unresolved sizing
        reaches a purchase decision unnoticed."""
        result = combine(_tracked_matrix())
        summary = next(s for s in sheets(result) if s.title == SUMMARY_TAB)
        stated = {str(row[0]).casefold() for row in summary.rows}
        for wanted in ("source rows", "requirement families", "shared requirements",
                       "dedicated requirements", "vendor sizing required",
                       "gmp normalisations"):
            assert any(wanted in item for item in stated), wanted

    def test_a_nonzero_input_never_reports_pass_with_no_rows(self) -> None:
        """§9's last line, and A12. This is the failure that looks like success."""
        result = combine(_tracked_matrix())
        summary = next(s for s in sheets(result) if s.title == SUMMARY_TAB)
        verdict = {str(row[0]).casefold(): str(row[1]) for row in summary.rows}
        assert verdict.get("overall") != "PASS" or result.groups > 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_plant.py -k Summary -q`
Expected: FAIL — the summary states only the three existing counts

- [ ] **Step 3: Write minimal implementation**

Extend the `SUMMARY_TAB` rows with the six counts named in the test, plus `Overall`.

- [ ] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_plant.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/matrix/combine.py tests/test_matrix_plant.py
git commit -m "feat(matrix): report the grouping and every normalisation on the Summary Tab"
```

---

### Task 10: A1–A13 as a blocking gate set

**Files:**
- Create: `src/pharma_layout/matrix/assertions.py`
- Test: `tests/test_matrix_assertions.py`

**Interfaces:**
- Consumes: `PLANT_COLUMNS` from `plant.py`; `Combined` from `combine.py`.
- Produces: `Assertion` frozen dataclass with `aid: str, title: str, passed: bool, detail: str`; `check_all(sheets: Sequence[Sheet]) -> tuple[Assertion, ...]` returning one per assertion in A1–A13 order.

- [ ] **Step 1: Write the failing test**

```python
"""Step 2 §10 -- the thirteen blocking assertions.

These are the script's own acceptance criteria, so they are the definition of
done rather than a commentary on it. A1-A12 are blocking: §10's halt rule
forbids reporting PASS while one of them fails.
"""

from __future__ import annotations

from pharma_layout.matrix.assertions import check_all


class TestTheGateSet:
    def test_all_thirteen_are_reported(self) -> None:
        found = check_all(_built_sheets())
        assert [a.aid for a in found] == [f"A{n}" for n in range(1, 14)]

    def test_a3_fails_when_a_product_column_reaches_tab_one(self) -> None:
        """The assertion has to be able to fail, or it tests nothing."""
        broken = _built_sheets(extra_tab1_column="Drug Name")
        a3 = next(a for a in check_all(broken) if a.aid == "A3")
        assert not a3.passed
        assert "Drug Name" in a3.detail

    def test_a3_passes_on_a_correct_workbook(self) -> None:
        a3 = next(a for a in check_all(_built_sheets()) if a.aid == "A3")
        assert a3.passed

    def test_a4_fails_when_an_id_moves_between_options(self) -> None:
        broken = _built_sheets(unstable_id=True)
        a4 = next(a for a in check_all(broken) if a.aid == "A4")
        assert not a4.passed

    def test_a12_fails_on_a_zero_row_output(self) -> None:
        """§9: "Do not report PASS when source records exist but either Tab 1 or
        Tab 2 has zero data rows." """
        a12 = next(a for a in check_all(_built_sheets(empty_tab1=True)) if a.aid == "A12")
        assert not a12.passed
```

Write `_built_sheets()` in the same file as a helper that constructs the three `Sheet` objects from the `plant_fixture` data, with keyword switches for each deliberate breakage above.

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_assertions.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.matrix.assertions'`

- [ ] **Step 3: Write minimal implementation**

Create `src/pharma_layout/matrix/assertions.py` with the `Assertion` dataclass and one checker function per assertion, wired into `check_all` in A1–A13 order. Each checker returns the failing detail rather than raising, so the Summary Tab can list every failure in one run instead of stopping at the first.

- [ ] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_assertions.py -q`
Expected: PASS, 5 tests

- [ ] **Step 5: Run the whole suite and the linters**

```bash
./.venv/bin/python -m pytest 2>&1 | tail -3
./.venv/bin/python -m ruff check src tests
./.venv/bin/python -m mypy src
```

Stages 4–6 tests **will fail** here — they read Tab 1's old shape. That is the accepted clean-break cost recorded in the spec. Record which tests fail and in which files; that list is the input to the downstream re-key plan. Do not fix them in this plan.

- [ ] **Step 6: Commit**

```bash
git add src/pharma_layout/matrix/assertions.py tests/test_matrix_assertions.py
git commit -m "test(matrix): make Step 2's thirteen assertions the definition of done"
```

---

## Self-Review

**Spec coverage.** §1 M0 → Task 1, 8. §3 M1 family → Tasks 2–4. §4 M2 identity → Task 5. §5 M3 demand → Task 7 (demand basis, quantity, status). §6 M4 → Task 6. §7 Tab 1 → Task 7. §8 Tab 2 → Task 8. §9 Summary → Task 9. §10 A1–A13 → Task 10.

**Two spec items are deliberately deferred, with reasons.** §4's Configuration Variant splits (A/B on one family) are stubbed to `MAIN` in Task 7: the tracked portfolio contains no split, so a test for one would assert against invented data. §5's full capacity reconciliation across the Tab-1/Tab-2 boundary is reduced to the `CALCULATED` / `VENDOR_SIZING_REQUIRED` pair; unit conversion is Step 3's §10 and belongs in that plan. Both are named here so the next plan inherits them rather than discovering them.

**Type consistency.** `family_key`, `gmp_signature` and `assign_identity` all take `(row, index)` in that order with a keyword-only `sip`. `group_families` and `assign_identity` return positions and `Requirement` objects respectively — no function returns rows, so no caller can hold two copies of one record.

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-08-19-step2-plant-level-matrix.md`. Two execution options:

**1. Subagent-Driven (recommended)** — a fresh subagent per task, review between tasks, fast iteration.

**2. Inline Execution** — tasks executed in this session using executing-plans, batched with checkpoints for review.
