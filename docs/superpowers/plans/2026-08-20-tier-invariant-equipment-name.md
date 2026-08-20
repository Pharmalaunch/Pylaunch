# Tier-Invariant Equipment Name Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Step 2's requirement family key tier-invariant on a supplied matrix that does not follow Step 1's naming convention, so `ER-NNNN` stays stable across Option tiers whatever the matrix calls its equipment.

**Architecture:** `equipment_base` strips the Automation Level as a *prefix*, which is exactly Step 1 §5.4 Rule 4's convention and is correct for a matrix Step 1 wrote. A supplied matrix may encode the tier anywhere — the reference EM1 puts it in a trailing clause. A new `tier_bases(rows, index)` in `identity.py` derives the tier-invariant part of every name from the data instead of from a convention: rows sharing a drug, operation and process sequence differ *only* by Option, so whatever varies within that anchor is the tier wording, and whatever is common to all of them is the base. The derived base reaches `family_key` through a `base_by_position` mapping — the same route `sip_by_position` already takes, for the same reason (controller ruling R1).

**Tech Stack:** Python 3.12, openpyxl, pytest, ruff, mypy. No new dependencies.

**Spec:** `docs/scripts/step-2-plant-level-combined-matrix.md` §3 (Requirement_Family_Key, "excluding purely commercial/automation tier wording") and §4 (stable identity across Options). Step 1's naming convention is `docs/scripts/step-1-equipment-matrix.md` §5.4 Rule 4.

## Global Constraints

- Every source file stays under 500 lines (`CLAUDE.md`). Current: `identity.py` 371, `plant.py` 269, `checks.py` 473.
- TDD is not optional: the failing test is written and **seen to fail** before the implementation.
- Conventional commits. **Never** add a `Co-Authored-By` trailer — this project's `.claude/settings.json` sets no `attribution.commit`.
- `ruff check src tests` and `mypy src` must be clean before every commit. Do **not** run `ruff format`; the repository has pre-existing drift and CI runs only the linter.
- Stages import no clock and no PRNG. `tests/test_static_guards.py::TestDeterminism` enforces this and must keep passing.
- Nothing here changes Tab 2. §8 forbids it, and `tests/test_matrix_combine.py::TestTabTwoIsTheProductLevelRecord` holds it exact.
- **No regression on our own matrix.** `tests/fixtures/equipment_matrix_reference.xlsx` must keep producing 30 families and 90 Tab-1 configurations. That number is the guard that this plan generalises the rule rather than replacing one convention with another.

## The measurements this plan is built on

Taken against the reference pair the user supplied — `Step 1 Equipment_Matrix 1.xlsx` (195 rows) and its `Step_2_Equipment_Matrix_Combined.xlsx` (42 requirement families, 126 Tab-1 rows). Reproduce them with the script in Task 5 before trusting any of it.

| | today | with this plan | reference |
|---|---|---|---|
| families (their EM1) | 186 | **62** | 42 |
| Tab-1 configurations | 186 | **186** | 126 |
| families spanning all 3 Options | 0 | **62 of 62** | 42 of 42 |
| their families reproduced exactly | **0 of 42** | **24 of 42** | — |
| their families we over-merge | 0 | **0** | — |
| families (our own fixture) | 30 | **30** | — |

**This plan does not reach 42, and is not meant to.** The residual 62 → 42 is cross-drug and cross-operation merging — one goods-receipt bay serving two products' receipt steps, whose names differ by more than tier wording. Task 5 measures and documents exactly what remains rather than guessing at it. What this plan does close is the identity failure: today *no* family survives its Option tier on that matrix, which breaks A4 and every downstream join on `Equipment Requirement ID`.

## Scope

Grouping only. Three adjacent things are deliberately **not** touched:

- **Tab 1's displayed `Equipment Name / Plant Requirement`.** `_row` calls `equipment_base(first, index)`, which on a supplied matrix returns the name unchanged — which is what the reference displays. Changing display to the derived base would *remove* the tier wording the reference keeps.
- **`_sip`'s cycle-equipment match**, which reads `equipment_base`. The derived base can drop words, and a dropped "autoclave" would silently clear a stated GMP requirement. §6.1 only ever removes a claim, so that failure direction is the dangerous one.
- **Step 1's own output.** Our Step 1 follows §5.4 Rule 4 correctly. The reference EM1 does not (it also uses bare `1`/`2`/`3` where §7 mandates `"1 - Premium"`). Step 2 is being made robust to a supplied matrix, not conformed to a non-conforming one.

## File Structure

| File | Responsibility |
|---|---|
| `src/pharma_layout/matrix/identity.py` (modify) | `tier_bases` derives the tier-invariant name; `family_key`, `group_families`, `assign_identity` accept it |
| `src/pharma_layout/matrix/plant.py` (modify) | `plant_rows` computes `tier_bases` once and passes it into `assign_identity` |
| `src/pharma_layout/config/packs/lut-v2.0.json` (modify) | `equipment_naming.tier_markers` — the reviewable fallback |
| `src/pharma_layout/config/packs/lut.schema.json` (modify) | schema entry for `equipment_naming` |
| `src/pharma_layout/config/packs/assumptions.json` (modify) | ledger entry A-235 for the new key |
| `docs/CONFIG.md`, `docs/ASSUMPTIONS.md` (regenerate) | both are pinned by tests |
| `tests/test_matrix_identity.py` (modify) | Tasks 1, 2, 3 |
| `tests/test_matrix_reference.py` (new) | Task 4 — the supplied-matrix regression |

---

### Task 1: The anchor, and the tier wording derived from it

**Files:**
- Modify: `src/pharma_layout/matrix/identity.py` (add after `equipment_base`, line 117-139)
- Test: `tests/test_matrix_identity.py` (append to `TestTheBaseEquipmentName`, line 92)

**Interfaces:**
- Consumes: nothing from later tasks.
- Produces: `ANCHOR_COLUMNS: Final[tuple[str, ...]]` = `("Drug Name", "Manufacturing Operation", "Process Sequence Number")`; `tier_bases(rows: Sequence[tuple[object, ...]], index: Mapping[str, int]) -> dict[int, str]` returning one base per row position.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_matrix_identity.py`:

```python
class TestTierWordingDerivedFromTheData:
    """§3 asks for the base name "excluding purely commercial/automation tier
    wording". `equipment_base` finds that wording where Step 1 §5.4 Rule 4 puts
    it -- as an Automation Level prefix. A supplied matrix may put it anywhere,
    and the reference EM1 puts it in a trailing clause.

    What identifies tier wording without a convention is what it *does*: it is
    the only thing that differs between rows describing the same equipment, for
    the same drug, at the same operation, under the three Option tiers.
    """

    _COLS = ("Drug Name", "Manufacturing Operation", "Process Sequence Number",
             "Equipment Name", "Automation Level")
    _INDEX = {name: position for position, name in enumerate(_COLS)}

    def _rows(self, *names: str) -> list[tuple[object, ...]]:
        return [("Artesunate", "Aseptic Filling", "10", name, "") for name in names]

    def test_a_trailing_tier_clause_is_removed(self) -> None:
        rows = self._rows(
            "Vial filling line with isolator - high-throughput automatic execution",
            "Vial filling line with isolator - mid-throughput automatic execution",
            "Vial filling line with isolator - compact lower-throughput execution",
        )
        bases = tier_bases(rows, self._INDEX)
        assert len(set(bases.values())) == 1
        assert bases[0] == "Vial filling line with isolator"

    def test_a_leading_tier_word_is_removed(self) -> None:
        """The same derivation covers Step 1's own prefix convention, so one
        rule serves both rather than two rules disagreeing at the seam."""
        rows = self._rows(
            "Fully Automated Vial Filling System",
            "Semi-Automated Vial Filling System",
            "Manual Vial Filling System",
        )
        bases = tier_bases(rows, self._INDEX)
        assert set(bases.values()) == {"Vial Filling System"}

    def test_names_that_already_agree_are_left_whole(self) -> None:
        """Nothing varies, so nothing is tier wording. Trimming here would
        take real words off a name every tier spells the same."""
        rows = self._rows("Goods-receipt bay", "Goods-receipt bay", "Goods-receipt bay")
        assert set(tier_bases(rows, self._INDEX).values()) == {"Goods-receipt bay"}

    def test_a_lone_row_keeps_its_name(self) -> None:
        """One Option means no tier axis to compare along. A matrix carrying a
        single tier must not have its equipment names shortened at all."""
        rows = self._rows("Vial filling line - high-throughput automatic execution")
        assert tier_bases(rows, self._INDEX)[0] == (
            "Vial filling line - high-throughput automatic execution"
        )

    def test_the_match_is_whole_word(self) -> None:
        """A character-level comparison cuts mid-word: three names sharing
        "execut" would yield "... segregation - execut", which is not a name."""
        rows = self._rows(
            "Racking - executive tier", "Racking - execution tier", "Racking - executed tier",
        )
        assert set(tier_bases(rows, self._INDEX).values()) == {"Racking"}

    def test_rows_are_anchored_per_drug_and_operation(self) -> None:
        """Two different operations must not pool their names. Pooling would
        compare a filling line against a lyophilizer and strip everything they
        do not share, which is nearly all of it."""
        rows = [
            ("Artesunate", "Filling", "10", "Filler - premium", ""),
            ("Artesunate", "Filling", "10", "Filler - budget", ""),
            ("Artesunate", "Lyophilise", "20", "Lyophilizer - premium", ""),
            ("Artesunate", "Lyophilise", "20", "Lyophilizer - budget", ""),
        ]
        bases = tier_bases(rows, self._INDEX)
        assert bases[0] == bases[1] == "Filler"
        assert bases[2] == bases[3] == "Lyophilizer"

    def test_a_separator_left_stranded_is_trimmed(self) -> None:
        rows = self._rows("Cartoner, tamper-evident - fast", "Cartoner, tamper-evident - slow")
        assert set(tier_bases(rows, self._INDEX).values()) == {"Cartoner, tamper-evident"}
```

Add `tier_bases` and `ANCHOR_COLUMNS` to the import block at the top of the file (line 18, beside `equipment_base`).

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py -k TierWording -q`
Expected: FAIL — `ImportError: cannot import name 'tier_bases' from 'pharma_layout.matrix.identity'`

- [ ] **Step 3: Write minimal implementation**

Insert into `src/pharma_layout/matrix/identity.py` after `equipment_base` (which ends at line 139):

```python
#: What a tier cannot change. Step 1 emits one row per tier for each of these
#: triples, so rows sharing one differ *only* by Option -- which is what makes
#: whatever varies inside it the tier wording, and whatever is common the base.
ANCHOR_COLUMNS: Final = ("Drug Name", "Manufacturing Operation", "Process Sequence Number")


def _shared_words(names: Sequence[str]) -> str:
    """The longer of the two runs of words every tier's name shares.

    Whole words, never characters. A character-level comparison of three names
    ending "executive", "execution" and "executed" keeps "execut", and a
    requirement family named "... segregation - execut" is not a name anybody
    can check against a quotation.

    **The head and the tail are measured, and only the longer one is kept.**
    Keeping both splices two disjoint fragments into a name the document never
    contained: the three tiers of "Vial filling line with isolator -
    {high-throughput automatic, mid-throughput automatic, compact
    lower-throughput} execution" share six words at the front and the word
    "execution" at the back, and joining those yields "Vial filling line with
    isolator - execution" -- which reads as a machine and is not one. The tier
    clause runs to the end of the name, so the front is the requirement and the
    trailing word is the tail of the clause. Taking the longer run keeps the
    front here and the back where Step 1 §5.4 Rule 4 puts the tier first
    ("Fully Automated Vial Filling System" -> "Vial Filling System"), which is
    the same rule serving both conventions rather than two rules meeting at a
    seam.

    What is left is stripped of a separator the removed clause hung from --
    "Cartoner, tamper-evident -" reads as unfinished.
    """
    if not names:
        return ""
    if len(names) < 2:
        return " ".join(names[0].split())
    spellings = [name.split() for name in (" ".join(n.split()) for n in names)]
    shortest = min(len(words) for words in spellings)
    head = 0
    while head < shortest and len({words[head].casefold() for words in spellings}) == 1:
        head += 1
    tail = 0
    while tail < shortest - head and len({words[-1 - tail].casefold() for words in spellings}) == 1:
        tail += 1
    first = spellings[0]
    kept = first[:head] if head >= tail else first[len(first) - tail :]
    return " ".join(kept).strip(" -,;:").strip()


def tier_bases(
    rows: Sequence[tuple[object, ...]], index: Mapping[str, int]
) -> dict[int, str]:
    """Every row's `Equipment Name` with its Option-tier wording removed.

    Keyed by row position, so the caller keeps holding the rows -- the same
    reason :func:`group_families` returns positions.

    **Derived, not looked up.** §3 asks for the base name "excluding purely
    commercial/automation tier wording", and :func:`equipment_base` finds that
    wording where Step 1 §5.4 Rule 4 puts it: as the Automation Level, spelled
    as a prefix. A *supplied* matrix need not follow that convention, and the
    tracked reference EM1 does not -- it puts the tier in a trailing clause
    ("... - high-throughput automatic execution") while its Automation Level
    cell reads something else entirely. Measured on that file, the prefix rule
    leaves 195 rows in 186 families, none of which survives its Option tier;
    §4's stable identity does not hold at all, and every downstream join on
    `Equipment Requirement ID` is joining on a number that moves.

    So the wording is identified by what it does rather than by how it is
    spelled. Rows sharing :data:`ANCHOR_COLUMNS` describe one drug's one
    operation under the three tiers, so the tier is the only axis along which
    they may differ. What they all share is the requirement; what varies is the
    tier. An anchor holding a single row has no such axis and keeps its name
    whole -- a one-tier matrix must not have its equipment silently renamed.
    """
    anchored: dict[tuple[str, ...], list[int]] = {}
    for position, row in enumerate(rows):
        key = tuple(_fold(row[index[name]]) for name in ANCHOR_COLUMNS)
        anchored.setdefault(key, []).append(position)
    derived: dict[int, str] = {}
    for members in anchored.values():
        base = _shared_words([_text(rows[p][index["Equipment Name"]]) for p in members])
        for position in members:
            derived[position] = base
    return derived
```

Add `"ANCHOR_COLUMNS"` and `"tier_bases"` to `__all__` (line 19), keeping it sorted — ruff's `RUF022` enforces that.

- [ ] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/matrix/identity.py tests/test_matrix_identity.py
git commit -m "feat(matrix): derive a name's tier wording from the Option axis"
```

---

### Task 2: The derived base reaches the family key

**Files:**
- Modify: `src/pharma_layout/matrix/identity.py:162` (`family_key`), `:177` (`group_families`), `:222` (`assign_identity`)
- Modify: `src/pharma_layout/matrix/plant.py:236` (`plant_rows`)
- Test: `tests/test_matrix_identity.py` (append to `TestStableIdentity`, line 231)

**Interfaces:**
- Consumes: `tier_bases` from Task 1.
- Produces: `family_key(row, index, *, sip: str | None = None, base: str | None = None)`; `group_families(rows, index, *, sip_by_position=None, base_by_position: Mapping[int, str] | None = None)`; `assign_identity(rows, index, *, sip_by_position=None, base_by_position: Mapping[int, str] | None = None)`. All three keep every existing parameter with its existing default, so no current caller changes meaning.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_matrix_identity.py`:

```python
class TestTheDerivedBaseReachesTheKey:
    """Controller ruling R1's route, for the same reason it exists.

    A base derived for display and a key grouped on the raw name would put two
    rows in one Tab-1 row while their ids said they were different requirements.
    The mapping that feeds the key is the one the base was derived into.
    """

    _COLS = ("Drug Name", "Manufacturing Operation", "Process Sequence Number",
             "Equipment Name", "Automation Level", "Option (1/2/3)",
             "Manufacturing Stage", "Equipment Category", "Equipment Function", *GMP_FIELDS)
    _INDEX = {name: position for position, name in enumerate(_COLS)}

    def _rows(self):
        rows = []
        for option, tier in (("1", "high-throughput automatic execution"),
                             ("2", "mid-throughput automatic execution"),
                             ("3", "compact lower-throughput execution")):
            values = {name: f"{name}-value" for name in self._COLS}
            values.update({
                "Drug Name": "Artesunate", "Manufacturing Operation": "Aseptic Filling",
                "Process Sequence Number": "10", "Option (1/2/3)": option,
                "Equipment Category": "Vial Filling System",
                "Equipment Function": "Filling", "Automation Level": "",
                "Equipment Name": f"Vial filling line with isolator - {tier}",
            })
            rows.append(tuple(values[name] for name in self._COLS))
        return rows

    def test_without_the_base_the_three_tiers_are_three_families(self) -> None:
        """The failure this task exists to remove, asserted so it cannot come
        back silently."""
        rows = self._rows()
        assert len(assign_identity(rows, self._INDEX)) == 3

    def test_with_the_base_they_are_one_requirement(self) -> None:
        rows = self._rows()
        found = assign_identity(rows, self._INDEX, base_by_position=tier_bases(rows, self._INDEX))
        assert len(found) == 1
        assert found[0].rid == "ER-0001"
        assert len(found[0].positions) == 3

    def test_the_id_is_the_same_under_every_option(self) -> None:
        """§4, and A4. The whole point of the exercise."""
        rows = self._rows()
        found = assign_identity(rows, self._INDEX, base_by_position=tier_bases(rows, self._INDEX))
        by_position = {p: q.rid for q in found for p in q.positions}
        assert len(set(by_position.values())) == 1

    def test_a_base_and_a_sip_correction_compose(self) -> None:
        """Both corrections travel the same route, so a row needing both must
        not lose one. Nothing in either mapping overwrites the other."""
        rows = self._rows()
        found = assign_identity(
            rows, self._INDEX,
            sip_by_position={0: "No"},
            base_by_position=tier_bases(rows, self._INDEX),
        )
        assert len(found) == 2  # the corrected row splits off on SIP alone
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py -k DerivedBase -q`
Expected: FAIL — `TypeError: assign_identity() got an unexpected keyword argument 'base_by_position'`

- [ ] **Step 3: Write minimal implementation**

In `identity.py`, change `family_key` (line 162) to:

```python
def family_key(
    row: tuple[object, ...],
    index: Mapping[str, int],
    *,
    sip: str | None = None,
    base: str | None = None,
) -> FamilyKey:
    """The option-independent family this row belongs to.

    ``base`` overrides the name :func:`equipment_base` would read, where
    :func:`tier_bases` has derived the tier-invariant part from the data. The
    key must group on the derived value or a matrix that spells its tier in a
    trailing clause gets one family per Option, which is no identity at all.
    """
    return FamilyKey(
        category=_fold(row[index["Equipment Category"]]),
        equipment_base=_fold(equipment_base(row, index) if base is None else base),
        function=_fold(row[index["Equipment Function"]]),
        gmp=gmp_signature(row, index, sip=sip),
    )
```

In `group_families` (line 177), add the parameter and thread it through:

```python
def group_families(
    rows: Sequence[tuple[object, ...]],
    index: Mapping[str, int],
    *,
    sip_by_position: Mapping[int, str] | None = None,
    base_by_position: Mapping[int, str] | None = None,
) -> dict[FamilyKey, list[int]]:
```

and inside the loop, replacing the existing `families.setdefault(...)` line:

```python
    families: dict[FamilyKey, list[int]] = {}
    for position, row in enumerate(rows):
        sip = None if sip_by_position is None else sip_by_position.get(position)
        base = None if base_by_position is None else base_by_position.get(position)
        families.setdefault(family_key(row, index, sip=sip, base=base), []).append(position)
    return families
```

Extend `group_families`'s docstring with:

```
    ``base_by_position`` carries :func:`tier_bases`' derivation in the same
    way and for the same reason: a supplied matrix may spell its Option tier
    anywhere in the equipment name, and a key grouped on the raw name gives
    every tier its own family. A position missing from the mapping, or a
    `None` mapping, leaves :func:`equipment_base` to read the name.
```

In `assign_identity` (line 222), add the same keyword and forward it:

```python
def assign_identity(
    rows: Sequence[tuple[object, ...]],
    index: Mapping[str, int],
    *,
    sip_by_position: Mapping[int, str] | None = None,
    base_by_position: Mapping[int, str] | None = None,
) -> tuple[Requirement, ...]:
```

with the body's first statement becoming:

```python
    families = group_families(
        rows, index, sip_by_position=sip_by_position, base_by_position=base_by_position
    )
```

In `plant.py`, `plant_rows` (line 236) — after the `sip_by_position` loop and before `assign_identity`:

```python
    bases = tier_bases(rows, index)

    requirements = assign_identity(
        rows, index, sip_by_position=sip_by_position, base_by_position=bases
    )
```

and add `tier_bases` to its import from `identity` (line 29).

- [ ] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py tests/test_matrix_plant.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/matrix/identity.py src/pharma_layout/matrix/plant.py tests/test_matrix_identity.py
git commit -m "feat(matrix): group on the tier-invariant name, not the tier-specific one"
```

---

### Task 3: The reviewable fallback in the config pack

**Files:**
- Modify: `src/pharma_layout/matrix/identity.py` (`tier_bases`)
- Modify: `src/pharma_layout/matrix/plant.py` (`plant_rows`)
- Modify: `src/pharma_layout/config/packs/lut-v2.0.json`, `lut.schema.json`, `assumptions.json`
- Regenerate: `docs/CONFIG.md`, `docs/ASSUMPTIONS.md`
- Test: `tests/test_matrix_identity.py`

**Interfaces:**
- Consumes: `tier_bases` from Task 1.
- Produces: `tier_bases(rows, index, *, markers: Sequence[str] = ())` — the third parameter is keyword-only with an empty default, so Task 2's call site keeps working unchanged.

**Why both.** The derivation needs at least two tiers under one anchor to have anything to compare. A matrix carrying one Option, or one whose anchor columns are blank, gives it nothing — and that is exactly a matrix a person can still read the tier wording off by eye. The marker list covers that case and is reviewable in the pack the way §6's GMP judgements are.

- [ ] **Step 1: Write the failing test**

Append to `TestTierWordingDerivedFromTheData` in `tests/test_matrix_identity.py`:

```python
    def test_a_marker_strips_where_there_is_no_option_axis(self) -> None:
        """One Option means nothing to compare against, and a single-tier
        matrix is precisely where a person can still name the tier wording."""
        rows = self._rows("Vial filling line - high-throughput automatic execution")
        bases = tier_bases(rows, self._INDEX, markers=("high-throughput automatic execution",))
        assert bases[0] == "Vial filling line"

    def test_a_marker_matches_case_insensitively(self) -> None:
        rows = self._rows("Vial filling line - HIGH-THROUGHPUT AUTOMATIC EXECUTION")
        bases = tier_bases(rows, self._INDEX, markers=("high-throughput automatic execution",))
        assert bases[0] == "Vial filling line"

    def test_a_marker_only_strips_at_an_edge(self) -> None:
        """A marker found mid-name is describing the machine, not labelling a
        tier. Cutting there would leave two fragments spliced together."""
        rows = self._rows("Manual transfer trolley for the manual line")
        bases = tier_bases(rows, self._INDEX, markers=("manual",))
        assert bases[0] == "transfer trolley for the manual line"

    def test_the_derivation_wins_where_both_could_apply(self) -> None:
        """The data is evidence; the list is a guess about the data. Where the
        three tiers themselves say what varies, that is the better answer."""
        rows = self._rows(
            "Vial filling line - high-throughput automatic execution",
            "Vial filling line - mid-throughput automatic execution",
        )
        bases = tier_bases(rows, self._INDEX, markers=("vial",))
        assert set(bases.values()) == {"Vial filling line"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py -k marker -q`
Expected: FAIL — `TypeError: tier_bases() got an unexpected keyword argument 'markers'`

- [ ] **Step 3: Write minimal implementation**

In `identity.py`, add above `tier_bases`:

```python
def _without_marker(name: str, markers: Sequence[str]) -> str:
    """``name`` with a tier marker removed from its head or its tail.

    Edges only. A marker landing mid-name is part of what the machine *is* --
    "Manual transfer trolley for the manual line" names a trolley, and cutting
    at the second "manual" splices two halves of a description together.
    """
    text = " ".join(name.split())
    for marker in markers:
        spelled = " ".join(str(marker).split())
        if not spelled:
            continue
        lowered, wanted = text.casefold(), spelled.casefold()
        if lowered.startswith(wanted):
            text = text[len(spelled) :]
        elif lowered.endswith(wanted):
            text = text[: len(text) - len(spelled)]
        else:
            continue
        text = text.strip(" -,;:").strip()
    return text
```

and change `tier_bases`' signature and its per-anchor body:

```python
def tier_bases(
    rows: Sequence[tuple[object, ...]],
    index: Mapping[str, int],
    *,
    markers: Sequence[str] = (),
) -> dict[int, str]:
```

```python
    for members in anchored.values():
        names = [_text(rows[p][index["Equipment Name"]]) for p in members]
        base = _shared_words(names)
        if len(members) < 2:
            base = _without_marker(base, markers)
        for position in members:
            derived[position] = base
```

Extend the docstring with:

```
    ``markers`` is the fallback for an anchor holding a single row, where there
    is no Option axis to derive along -- a matrix carrying one tier, or one
    whose anchor columns are blank. The list lives in the config pack, where an
    engineer reviews it, for the reason §6's GMP judgements do. It is never
    consulted where the derivation had something to work with: the data is
    evidence and the list is a guess about the data.
```

In `plant.py`, `plant_rows` reads the markers from the rules mapping it already receives:

```python
    bases = tier_bases(rows, index, markers=rules.get("tier_markers", ()))
```

Add to `src/pharma_layout/config/packs/lut-v2.0.json`, immediately after the `gmp_normalisation` object:

```json
  "equipment_naming": {
    "tier_markers": [
      "high-throughput automatic execution",
      "mid-throughput automatic execution",
      "compact lower-throughput execution",
      "Fully Automated",
      "Semi-Automated",
      "Manual"
    ]
  },
```

Add to `lut.schema.json`, beside the `gmp_normalisation` property:

```json
    "equipment_naming": {
      "type": "object",
      "description": "Step 2 §3 -- how a supplied matrix spells the Option tier inside Equipment Name, read by matrix.identity.tier_bases. Only consulted where a requirement has a single source row and there is therefore no Option axis to derive the wording from; a matrix carrying all three tiers is read from its own data instead.",
      "additionalProperties": false,
      "properties": {
        "tier_markers": {
          "type": "array",
          "items": {"type": "string"},
          "description": "§3 -- phrases that label an Option tier rather than describe the machine. Matched at the start or the end of the name only, case-insensitively."
        }
      }
    },
```

Add to `assumptions.json` (234 entries today; the next id is **A-235**), keeping the file sorted by id:

```json
  {
    "id": "A-235",
    "key": "equipment_naming.tier_markers",
    "tag": "ASSUMED",
    "spec_ref": "Step 2 §3",
    "review_status": "AWAITING_REVIEW",
    "evidence": "Measured against the supplied reference EM1 (195 rows): 162 of 195 Equipment Names end in one of the first three phrases, 54 rows each, exactly one per Option tier. The last three are Step 1 §5.4 Rule 4's own prefixes.",
    "rationale": "§3 asks for the base Equipment Name 'excluding purely commercial/automation tier wording' without saying how that wording is spelled, because it is not fixed -- Step 1 §5.4 Rule 4 writes it as an Automation Level prefix, and the supplied reference matrix writes it as a trailing clause. matrix.identity.tier_bases therefore derives it from the data, and this list is only the fallback for a requirement with one source row, where there is no Option axis to derive along. The real gap: a portfolio whose single-tier rows use wording absent from this list keeps its full name and groups on it, which splits a family rather than merging two -- the same conservative failure direction A-233 takes for the same reason, since an over-merge would put two products on a machine that cannot be shared and a split only costs a duplicated requirement row."
  },
```

Regenerate both pinned documents:

```bash
./.venv/bin/pharmalayout config docs > docs/CONFIG.md
./.venv/bin/pharmalayout config docs --assumptions --out docs/ASSUMPTIONS.md
```

- [ ] **Step 4: Run test to verify it passes**

Run: `./.venv/bin/python -m pytest tests/test_matrix_identity.py tests/test_assumptions.py tests/test_config.py tests/test_config_coverage.py -q`
Expected: PASS. `test_no_unregistered_builtin_value` is the one that fails if A-235 was skipped, and `test_the_committed_appendix_is_current` if either document was not regenerated.

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/matrix/identity.py src/pharma_layout/matrix/plant.py \
        src/pharma_layout/config/packs/ docs/CONFIG.md docs/ASSUMPTIONS.md \
        tests/test_matrix_identity.py
git commit -m "feat(matrix): name the tier wording in the pack where the data cannot show it"
```

---

### Task 4: The supplied-matrix regression

**Files:**
- Create: `tests/test_matrix_reference.py`
- Create: `tests/fixtures/supplied_matrix_reference.xlsx` (copied, see Step 1)

**Interfaces:**
- Consumes: `tier_bases`, `assign_identity` from Tasks 1–3; `plant_rows` from `plant.py`; `check_all` from `assertions.py`.
- Produces: nothing later tasks use.

**Why a second fixture.** Our own matrix follows Step 1's convention, so it cannot fail the way a supplied one does — it is why the defect shipped. The pair is the point: one file proves the rule still works where a convention exists, the other proves it works where none does.

- [ ] **Step 1: Copy the supplied matrix into the fixtures**

```bash
cp -p "$HOME/Downloads/Step 1 Equipment_Matrix 1.xlsx" tests/fixtures/supplied_matrix_reference.xlsx
```

It is 93 KB and carries no secret — the same two products as the tracked fixture, and the repository already tracks `equipment_matrix_reference.xlsx` for exactly this purpose. If the file is not present, ask rather than substituting a hand-built one: the numbers below were measured on that file and a different one will not reproduce them.

- [ ] **Step 2: Write the failing test**

```python
"""Step 2 against a matrix that does not follow Step 1's naming convention.

`equipment_matrix_reference.xlsx` is Step 1's own output, so its equipment
names follow §5.4 Rule 4 and `equipment_base` reads their tier wording exactly.
That is why the tier defect shipped: every test we had used a file that could
not exhibit it.

This file is the supplied reference EM1. Same two products, a different Step 1
revision: 195 rows against 147, tier wording in a trailing clause rather than an
Automation Level prefix, and bare "1"/"2"/"3" Options where §7 mandates
"1 - Premium". It is the file the rule has to survive.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.assertions import BLOCKING, check_all
from pharma_layout.matrix.combine import (
    COMBINED_TAB,
    FULL_TAB,
    SOURCE_RECORD_ID_HEADER,
    SUMMARY_TAB,
    combine,
    sheets,
)
from pharma_layout.matrix.identity import assign_identity, source_record_ids, tier_bases
from pharma_layout.matrix.plant import PLANT_COLUMNS, plant_rows
from pharma_layout.report.xlsx import Sheet


@pytest.fixture(scope="module")
def supplied() -> Path:
    path = Path(__file__).parent / "fixtures" / "supplied_matrix_reference.xlsx"
    assert path.is_file(), f"{path} is missing"
    return path


@pytest.fixture(scope="module")
def built(supplied: Path):
    rules = load_config().mapping("gmp_normalisation")
    result = combine(supplied)
    index = {name: position for position, name in enumerate(result.source_columns)}
    sids = source_record_ids(result.all_rows)
    return result, index, sids, plant_rows(result.all_rows, index, sids, rules)


class TestTheSuppliedMatrixGroups:
    def test_it_reads_as_one_hundred_and_ninety_five_records(self, built) -> None:
        result, _, _, _ = built
        assert result.processed == 195
        assert len(result.source_columns) == 42

    def test_the_tier_anchor_holds_exactly_three_rows_each(self, built) -> None:
        """65 drug-operation triples, three Option tiers apiece. An anchor of
        any other size means the derivation had the wrong axis."""
        result, index, _, _ = built
        bases = tier_bases(result.all_rows, index)
        assert len(bases) == 195
        assert len(set(bases.values())) == 54

    def test_the_family_count_falls_from_one_eight_six_to_sixty_two(self, built) -> None:
        """186 was one family per source row per Option -- no grouping at all."""
        result, index, _, _ = built
        found = assign_identity(
            result.all_rows, index, base_by_position=tier_bases(result.all_rows, index)
        )
        assert len(found) == 62

    def test_every_requirement_survives_all_three_option_tiers(self, built) -> None:
        """§4 and A4, which is the failure this whole exercise is about. Today
        not one of the 62 does."""
        result, index, _, rows = built
        found = assign_identity(
            result.all_rows, index, base_by_position=tier_bases(result.all_rows, index)
        )
        option_at = index["Option (1/2/3)"]
        spans = [
            q for q in found
            if len({str(result.all_rows[p][option_at]).strip() for p in q.positions}) == 3
        ]
        assert len(spans) == 62

    def test_tab_one_is_one_row_per_requirement_and_option(self, built) -> None:
        _, _, _, rows = built
        assert len(rows) == 186
        ids = {r[PLANT_COLUMNS.index("Equipment Requirement ID")] for r in rows}
        assert len(ids) == 62


class TestTheSuppliedMatrixPassesTheGate:
    def test_every_blocking_assertion_passes(self, built) -> None:
        result, _, sids, rows = built
        summary = next(s for s in sheets(result) if s.title == SUMMARY_TAB)
        workbook = [
            Sheet(COMBINED_TAB, PLANT_COLUMNS, [list(r) for r in rows]),
            Sheet(
                FULL_TAB,
                (SOURCE_RECORD_ID_HEADER, *result.source_columns),
                [[sid, *row] for sid, row in zip(sids, result.all_rows, strict=True)],
            ),
            summary,
        ]
        failed = [(a.aid, a.detail) for a in check_all(workbook)
                  if a.aid in BLOCKING and not a.passed]
        assert not failed, failed


class TestOurOwnMatrixIsUnchanged:
    """The guard that this generalised the rule rather than swapping one
    convention for another. Step 1's own output must group exactly as before."""

    def test_it_still_finds_thirty_requirements(self, tracked_matrix: Path) -> None:
        rules = load_config().mapping("gmp_normalisation")
        result = combine(tracked_matrix)
        index = {name: position for position, name in enumerate(result.source_columns)}
        sids = source_record_ids(result.all_rows)
        rows = plant_rows(result.all_rows, index, sids, rules)
        ids = {r[PLANT_COLUMNS.index("Equipment Requirement ID")] for r in rows}
        assert len(ids) == 30
        assert len(rows) == 90
```

- [ ] **Step 3: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_matrix_reference.py -q`
Expected: on a tree with Tasks 1–3 applied these pass; run it against `git stash` to see `test_the_family_count_falls_from_one_eight_six_to_sixty_two` fail with `assert 186 == 62`, which is the defect stated as a number. Restore with `git stash pop`.

- [ ] **Step 4: Run the whole suite and the linters**

```bash
./.venv/bin/python -m pytest 2>&1 | tail -3
./.venv/bin/python -m ruff check src tests
./.venv/bin/python -m mypy src
```

Expected: 1847 + the new tests passing, 0 failed. Nothing in stages 4–6 reads Tab 1, so nothing there moves.

- [ ] **Step 5: Commit**

```bash
git add tests/test_matrix_reference.py tests/fixtures/supplied_matrix_reference.xlsx
git commit -m "test(matrix): hold Step 2 against a matrix that ignores Step 1's convention"
```

---

### Task 5: Measure what is left, and write it down

**Files:**
- Create: `scripts/compare_step2_reference.py`
- Modify: `docs/superpowers/specs/2026-08-19-plant-level-spec-migration-design.md` (append a section)

**Interfaces:**
- Consumes: `tier_bases`, `assign_identity`, `plant_rows`.
- Produces: nothing importable; a script and a written finding.

**Why this is a task and not a note.** The 62 → 42 residual is the input to the next plan, and a number nobody can reproduce is not an input. The script is what makes the claim checkable after the file moves or the rule changes.

- [ ] **Step 1: Write the comparison script**

```python
#!/usr/bin/env python
"""Compare our Step 2 grouping against a reference Step 2 workbook.

Both files are handed in: the EM1 to run through our own pipeline, and the EM2
somebody else produced from it. Source Record IDs are assigned in source order
by both, so they name the same rows in both files and are what the two
groupings are compared through.

Reports the two directions separately, because they are not equally bad. A
*split* -- one of their requirements landing in several of ours -- costs a
duplicated Tab-1 row and a procurement conversation. An *over-merge* -- one of
ours spanning several of theirs -- puts two products on a machine that may not
be shareable, which is a GMP claim we would be making on no evidence.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

from openpyxl import load_workbook

from pharma_layout.config.loader import load_config
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.identity import assign_identity, source_record_ids, tier_bases
from pharma_layout.matrix.plant import PLANT_COLUMNS, plant_rows


def ours(em1: Path) -> dict[str, str]:
    rules = load_config().mapping("gmp_normalisation")
    result = combine(em1)
    index = {name: position for position, name in enumerate(result.source_columns)}
    sids = source_record_ids(result.all_rows)
    plant_rows(result.all_rows, index, sids, rules)  # exercises the real path
    found = assign_identity(
        result.all_rows,
        index,
        base_by_position=tier_bases(
            result.all_rows, index, markers=rules.get("tier_markers", ())
        ),
    )
    return {sids[p]: q.rid for q in found for p in q.positions}


def theirs(em2: Path) -> dict[str, str]:
    book = load_workbook(em2, data_only=True)
    rows = list(book["Equipment and process combined"].iter_rows(values_only=True))
    book.close()
    at = {str(c or ""): i for i, c in enumerate(rows[0])}
    mapped: dict[str, str] = {}
    for row in rows[1:]:
        if not any(c not in (None, "") for c in row):
            continue
        for sid in str(row[at["Source Record IDs"]]).split(" ; "):
            mapped[sid.strip()] = str(row[at["Equipment Requirement ID"]])
    return mapped


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("em1", type=Path, help="the Equipment Matrix to run through Step 2")
    parser.add_argument("em2", type=Path, help="the reference Step 2 workbook to compare against")
    args = parser.parse_args()

    mine, reference = ours(args.em1), theirs(args.em2)
    shared = set(mine) & set(reference)
    forward, backward = defaultdict(set), defaultdict(set)
    for sid in shared:
        forward[reference[sid]].add(mine[sid])
        backward[mine[sid]].add(reference[sid])
    split = {k: v for k, v in forward.items() if len(v) > 1}
    over = {k: v for k, v in backward.items() if len(v) > 1}

    out = sys.stdout.write
    out(f"source records compared     {len(shared)}\n")
    out(f"their requirements          {len(forward)}\n")
    out(f"our requirements            {len(backward)}\n")
    out(f"reproduced exactly          {len(forward) - len(split)}\n")
    out(f"we split                    {len(split)}\n")
    out(f"we over-merge               {len(over)}\n")
    if split:
        out("\nworst splits (theirs -> how many of ours):\n")
        for rid, mapped in sorted(split.items(), key=lambda kv: -len(kv[1]))[:10]:
            out(f"  {rid}  {len(mapped)}\n")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run it and record the numbers**

```bash
./.venv/bin/python scripts/compare_step2_reference.py \
  tests/fixtures/supplied_matrix_reference.xlsx \
  "$HOME/Downloads/Step_2_Equipment_Matrix_Combined.xlsx"
```

Expected, from the measurement this plan was built on:

```
source records compared     195
their requirements          42
our requirements            62
reproduced exactly          24
we split                    18
we over-merge               0
```

If `we over-merge` is anything but 0, **stop and report it**. A split is a duplicated row; an over-merge is a shareability claim the evidence does not support, and it is what A5 exists to catch.

- [ ] **Step 3: Write the finding into the spec**

Append to `docs/superpowers/specs/2026-08-19-plant-level-spec-migration-design.md`:

```markdown
## The residual grouping gap (measured 2026-08-20)

Against the supplied reference pair, with the tier-invariant name in place:
195 source records, their 42 requirements against our 62. We reproduce 24 of
their 42 exactly, split 18, and over-merge none. Reproduce with
`scripts/compare_step2_reference.py`.

The 18 splits are one shape: they merge across drugs and operations where the
equipment names differ by more than tier wording — one goods-receipt bay
serving both products' receipt steps, one dispensing booth serving "Dispensing
and weighing of phosphate buffer salts" and "Dispensing and weighing of API and
excipients". Our key holds `Equipment Function` and the base name, and those
rows agree on neither.

**No rule for closing it is proposed here, deliberately.** The merge the
reference performs reads as a judgement about what one machine can do, not a
string operation over the name, and a heuristic tuned until the count reaches
42 would be fitted to one portfolio rather than derived from §3. What §3
actually names as the key's technology term is "intended process technology",
which EM1 has no column for — the gap recorded when `FamilyKey` was designed.
Closing this properly likely means that column existing, which is a Step 1
change, not a Step 2 one.

The direction of the residual error is the safe one and should stay that way: a split
duplicates a requirement row, an over-merge asserts two products can share a
machine. A future rule that trades splits for over-merges is worse than this
one even at 42 families.
```

- [ ] **Step 4: Run the linters on the new script**

```bash
./.venv/bin/python -m ruff check scripts/compare_step2_reference.py
./.venv/bin/python -m mypy scripts/compare_step2_reference.py
```

Expected: clean. `sys.stdout.write` rather than `print` because ruff's `T201` bans the latter in this tree.

- [ ] **Step 5: Commit**

```bash
git add scripts/compare_step2_reference.py docs/superpowers/specs/2026-08-19-plant-level-spec-migration-design.md
git commit -m "docs(matrix): measure and record the grouping gap the tier fix leaves"
```

---

## Self-Review

**Spec coverage.** Step 2 §3's "excluding purely commercial/automation tier wording" → Tasks 1–3. §4's stable identity across Options → Task 2, asserted in Task 4. §10 A4 → Task 4's gate run. The §3 clause this plan does *not* satisfy — "intended process technology" as a key term — is recorded in Task 5 with the reason, which is the same gap `FamilyKey`'s own docstring already names.

**Placeholder scan.** Every code step carries the code. The one judgement left to the implementer is Task 4 Step 1, where the fixture must be copied from a path outside the repository; the step says to ask rather than substitute, because the asserted numbers are measurements of that exact file.

**Type consistency.** `tier_bases(rows, index, *, markers=())` returns `dict[int, str]` and is consumed as `base_by_position: Mapping[int, str] | None` — `dict[int, str]` satisfies it. `family_key`'s `base` is `str | None`, filled from `Mapping.get`, which yields `str | None`. `group_families` and `assign_identity` take `(rows, index)` positionally with keyword-only `sip_by_position` and `base_by_position`, matching the existing convention exactly. `plant_rows`' signature does not change; it reads `tier_markers` off the `rules` mapping it already receives.

**One risk worth naming.** `_shared_words` can reduce a name to something very short — measured, one anchor yields `"Validated LIMS with"`. That base is still tier-invariant and consistent, and the key carries category, function and the full GMP signature besides, so the over-merge risk is bounded — and Task 4 and Task 5 both assert it stayed at zero. If a future portfolio does over-merge here, the fix is a floor on how much of a name may be discarded, not a retreat to the prefix rule.

**Where the head-or-tail rule came from.** It was written as head *plus* tail first, and Task 1's own test cases rejected it before any code ran: the trailing-clause case produced `"Vial filling line with isolator - execution"` and the whole-word case `"Racking - tier"`, both fragments spliced across the gap the tier wording left. Taking the longer run alone gives the intended answer in all seven cases. Both spellings were then measured end to end and produce identical aggregates — 62 families, 186 configurations, 24 of 42 reproduced, 0 over-merged, our own fixture unmoved at 30 and 90 — so the correction is about what the names *say*, not about what they group into. An implementer who "simplifies" this back to head + tail will not see a test go red on the aggregate counts; the four wording assertions in Task 1 are what hold it.

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-08-20-tier-invariant-equipment-name.md`. Two execution options:

**1. Subagent-Driven (recommended)** — a fresh subagent per task, review between tasks, fast iteration.

**2. Inline Execution** — tasks executed in this session using executing-plans, batched with checkpoints for review.
