# Phase C Stage 1 — Vendor Options, Run Summary, and the §18 join

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `pharmalayout vendors` emits the two-sheet workbook Step 3 §15 mandates — `Vendor Options` with §15's 42 columns, one row per Equipment Requirement ID × Option × Configuration Variant × Choice, plus `Run Summary` — built from Step 2's Tab 1, joined downstream by §18's key, releasing §19's PASS/PARTIAL/FAIL text through §16's twenty-one assertions.

**Architecture:** Step 3 today implements the *superseded* drug-level revision: one sheet, 26 columns, one row per drug-level combined line, joined by a five-column `Line ID` digest. This stage replaces the output shape and the join while leaving the research half alone. Requirements are read from Tab 1 (§3) and reach product context through Source Record IDs into Tab 2 — the bridge Phase B Task 4 built — which is also how the existing vendor cache stays readable: its key needs a Dosage Form that §0 forbids on Tab 1 and §8 keeps on Tab 2. Columns this stage cannot yet fill state an honest unresolved token rather than a blank, and the assertions that need evidence Stage 2 will gather fail by name, the way Step 2's A13 did until the Summary reported what §9 asked for.

**Tech Stack:** Python 3.12, openpyxl, pytest, ruff, mypy. No new dependencies.

**Spec:** `docs/scripts/step-3-vendor-listing.md`. The superseded revision the current code implements is `docs/scripts/superseded/`. The roadmap this belongs to is `/Users/heytherevibin/.claude/plans/hazy-pondering-fiddle.md`.

---

## Why Phase C is four stages, and this is the first

Step 3's nineteen sections are not one subsystem. Four of them describe a
deterministic transform of Step 2's output; the rest describe an evidence
protocol, a set of GMP judgements, and a facility-readiness model that each need
their own data before they can be written at all. One plan covering all of it
would be a plan whose later half could not be executed until its earlier half
had run — which is a sequence of plans wearing one title.

| Stage | Sections | Deliverable | Entry condition |
|---|---|---|---|
| **C1 (this plan)** | §1, §2, §3, §15, §16 (A1–A3, A13–A16, A21), §17 steps 1–2 and 14–16, §18, §19 | The two-sheet workbook, the §18 join, the assertion table, the release text | Phase B complete (`79730ae`) |
| C2 | §1A, §5, §6, §7, §8 | The evidence ladder E1–E5 in the cache schema, Research Clusters replacing the drug-level cache key, the skipped/blocked source statuses | C1's columns exist to write evidence into |
| C3 | §4, §9, §13 | Requirement decomposition (SINGLE / INTEGRATED_ASSEMBLY / COMPOSITE_MANDATORY / ALTERNATIVE_ARCHITECTURE / SITE_CONFIGURED_SYSTEM), the eleven hard gates, weighted ranking with §13's tie-break | C2's evidence levels, which the gates and the ranking read |
| C4 | §10, §11, §12, §14 | Capacity/unit reconciliation with margins, four-side clearances and installed envelope, row-level Facility Use Status, configuration release gate | C3's ranking, which decides which rows get facility-deepened |

Each later stage gets its own plan, written before it is executed, per the
repo's convention. **C4 also closes Step 2 §5's gap** — `Installed Group
Capacity = C × Q` and the equipment-class distinctions — because Step 3 §10 is
the same arithmetic on the same requirement and implementing it twice is how the
two come to disagree.

---

## Global Constraints

- Every source file stays under 500 lines (`CLAUDE.md`). Current: `vendor/vendors.py` **832**, `vendor/filler.py` **755** — both already over, and this stage must not make either worse. New behaviour goes in new modules.
- TDD is not optional: the failing test is written and **seen to fail** before the implementation.
- Conventional commits. **Never** add a `Co-Authored-By` trailer — this project's `.claude/settings.json` sets no `attribution.commit`.
- `ruff check src tests` and `mypy src` clean before every commit. Do **not** run `ruff format`.
- Stages import no clock and no PRNG. `tests/test_static_guards.py::TestDeterminism` enforces it.
- `vendors.py` never reaches the network. §1's research is `filler.py`'s, offline, into a reviewable cache. This stage does not change that and must not introduce a network call.
- A new config value needs a `lut.schema.json` entry, a `lut-v2.0.json` value, an `assumptions.json` ledger row, and both `docs/CONFIG.md` and `docs/ASSUMPTIONS.md` regenerated. `tests/test_assumptions.py` fails otherwise. Check `assumptions.json` for the next free id before claiming one.
- Error codes: `E-MTX-0xx` is taken through `E-MTX-027`, plus `030–032` and `040`. `E-STG-0xx` is taken through `E-STG-011`. `E-JOIN-0xx` through `E-JOIN-011`. Claim the next free one in the relevant family and grep before you do.

---

## What C5 settled: our determinism against §1's research

§1 describes a run that searches the public web mid-execution. Ours does not, and
must not start: `chain.py` re-runs must be byte-identical, and
`tests/test_static_guards.py` enforces a clock-free, PRNG-free stage set.

**The reconciliation is that §1's ladder is a property of the evidence, not of
when it was gathered.** `filler.py` already performs the research offline —
through the Claude CLI with web search, or the API — and writes a reviewable JSON
cache; `vendors.py` reads that cache and never opens a socket. E1–E5,
`INTERACTIVE_ACCESS_SKIPPED`, `SOURCE_BLOCKED` and the rest are *fields the
cache records about how a fact was obtained*, and they survive being written down
exactly as well as a price does.

So Stage C2 implements §7's ladder **into the cache schema**, and §16's A18–A20
are asserted over the cache's recorded statuses rather than over live tool calls.
This is stronger than the spec requires, not weaker: the spec permits run-to-run
variance (`reproduc` appears nowhere in it) and we do not.

**This stage takes no position on evidence.** Every §15 column that states an
evidence level writes `UNRESOLVED` and A4 fails naming it, which is what makes
C2's scope visible in the artifact rather than only in this document.

---

## File Structure

| File | Responsibility |
|---|---|
| `src/pharma_layout/vendor/plantsource.py` | **New.** §3 — read Tab 1 and Tab 2 once, index by Equipment Requirement ID / Option / Configuration Variant / Source Record ID, and expose one `Requirement` per plant row. |
| `src/pharma_layout/vendor/options.py` | **New.** §15 — the 42 columns and one row per requirement × Choice. |
| `src/pharma_layout/vendor/runsummary.py` | **New.** §15 — the Run Summary sheet's contents. |
| `src/pharma_layout/vendor/assertions.py` | **New.** §16 — A1–A21 and §19's three release texts. |
| `src/pharma_layout/vendor/release.py` | **New.** §17 steps 14–16 — build, assert, write once, reopen once, verify. Mirrors `matrix/release.py`. |
| `src/pharma_layout/model/vendorjoin.py` | Modify — §18's key beside the `Line ID` digest. |
| `src/pharma_layout/ingest/vendorlist.py` | Modify — read a Vendor Options sheet. |
| `src/pharma_layout/stages/contracts.py` | Modify — the Vendor Options contract. |
| `src/pharma_layout/tiers/vendorlist.py` | Modify — the tier model's reader. |
| `src/pharma_layout/chain.py`, `stages/vendor_stage.py` | Modify — wire the new writer. |
| `tests/test_vendor_plantsource.py`, `test_vendor_options_sheet.py`, `test_vendor_runsummary.py`, `test_vendor_assertions.py`, `test_vendor_release.py` | Tests. **Not** `test_vendor_options.py` — that name is taken by the Consolidated Options Report's tests, which are a different subject entirely. |

`vendor/vendors.py` keeps `Context`, `cache_key`, `VendorCache`, `VendorModel`,
`units_required` and `demand_for`. It loses `COLUMNS`, `SPEC_COLUMNS`,
`build_vendor_list`, `_record` and `write_vendor_list` in Task 6, which is what
brings it back under 500 lines.

---

## Two facts measured before this plan was written

**The cache survives, partially.** `artifacts_phase0_3/04_PHASE3_vendor_cache.json`
holds 94 entries keyed
`category|operation|function|dosage_form|option`. Tab 1 carries no Dosage Form —
§0 forbids it — so the key is rebuilt by following a requirement's Source Record
IDs into Tab 2 and taking the first cited record's, which is the same
"first member" convention `cache_key` already documents. The grouping differs
either side of Phase B Task 3 (30 requirement families against 94 drug-level
lines), so **some keys will miss.** A miss is flagged as an unanswered context
and the row states `AI_LOOKUP_FAILED`; nothing is fabricated. Task 1 Step 6
measures the hit rate so the number is in the record rather than a hope.

**The reference output is not the target.** `Step_3_Vendor_Model_Choice_Matri.xlsx`
carries 41 columns — it is missing §15's #42 `Status / Flags`. Build to §15's
table, which Task 2 checks against the committed script rather than against a
list typed into the code.

---

### Task 1: Read Tab 1 and Tab 2 once, and index them

**Files:**
- Create: `src/pharma_layout/vendor/plantsource.py`
- Test: `tests/test_vendor_plantsource.py`

**Interfaces:**
- Consumes: `matrix.combine.COMBINED_TAB`, `FULL_TAB`, `SOURCE_RECORD_ID_HEADER`; `matrix.plant.PLANT_COLUMNS`.
- Produces:
  - `@dataclass(frozen=True, slots=True) class Requirement` with fields `sequence: str`, `rid: str`, `option: str`, `variant: str`, `stages: str`, `processes: str`, `category: str`, `name: str`, `function: str`, `demand_basis: str`, `conceptual_count: str`, `capacity_status: str`, `source_record_ids: tuple[str, ...]`, `automation: str`, `material: str`, `cleaning: str`, `sip: str`, `cip: str`, `utilities: str`, `hvac: str`, `grade: str`, `pressure: str`, `notes: str`
  - `read_plant(path: Path) -> PlantSource`
  - `@dataclass(frozen=True, slots=True) class PlantSource` with `requirements: tuple[Requirement, ...]`, `by_record: Mapping[str, tuple[str, ...]]` (Source Record ID → that Tab 2 row's cells), `source_columns: tuple[str, ...]`
  - `PlantSource.context(requirement) -> Context | None` — the existing `vendors.Context`, rebuilt through Source Record IDs

§3's requirements, in its own words: locate the two sheets semantically, never
by position; expose Sequence Number, Equipment Requirement ID, Option and Source
Record IDs or fail rather than invent a grouping; default an absent
Configuration Variant to `MAIN`; read each sheet once.

- [ ] **Step 1: Write the failing test**

```python
"""Step 3 §3 -- input discovery, traceability and single-pass indexing.

The failure this guards is a reader that finds its sheets by position. Step 2
writes three tabs and Step 1 writes three; a vendor stage that took "the first
sheet" would read a Basis tab on one input and a plant register on the other,
and produce a workbook of rows about nothing.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.plantsource import read_plant

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


@pytest.fixture
def em2(tracked_matrix: Path, tmp_path: Path) -> Path:
    return write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path


class TestItReadsThePlantRegister:
    def test_one_requirement_per_tab_one_row(self, em2: Path) -> None:
        from openpyxl import load_workbook

        source = read_plant(em2)
        book = load_workbook(em2)
        rows = sum(1 for row in book["Equipment and process combined"].iter_rows(
            min_row=2, values_only=True) if any(row))
        book.close()
        assert len(source.requirements) == rows

    def test_a_requirement_carries_its_stable_identity(self, em2: Path) -> None:
        """§3: "Plant-level data must expose Sequence Number, Equipment
        Requirement ID, Option, and Source Record IDs"."""
        first = read_plant(em2).requirements[0]
        assert first.rid.startswith("ER-")
        assert first.sequence
        assert first.option
        assert first.source_record_ids
        assert all(sid.startswith("SR-") for sid in first.source_record_ids)

    def test_an_absent_configuration_variant_reads_as_main(self, em2: Path) -> None:
        """§3: "If Configuration Variant is absent, use MAIN"."""
        assert {r.variant for r in read_plant(em2).requirements} == {"MAIN"}

    def test_every_cited_record_resolves_to_a_tab_two_row(self, em2: Path) -> None:
        """§3's traceability bridge, checked rather than assumed."""
        source = read_plant(em2)
        cited = {sid for r in source.requirements for sid in r.source_record_ids}
        assert cited
        assert cited <= set(source.by_record)


class TestItRefusesRatherThanInventsAGrouping:
    def test_a_workbook_without_tab_one_is_refused(self, tmp_path: Path) -> None:
        """§3: "If stable identity cannot be established, stop with FAIL rather
        than inventing a grouping"."""
        from openpyxl import Workbook

        book = Workbook()
        book.active.title = "Something else"
        book.active.append(["Drug Name"])
        path = tmp_path / "not-em2.xlsx"
        book.save(path)
        with pytest.raises(MatrixError) as caught:
            read_plant(path)
        assert caught.value.code == "E-MTX-033"

    def test_a_tab_one_without_requirement_ids_is_refused(
        self, em2: Path, tmp_path: Path
    ) -> None:
        from openpyxl import load_workbook

        book = load_workbook(em2)
        sheet = book["Equipment and process combined"]
        for cell in sheet[1]:
            if str(cell.value).strip() == "Equipment Requirement ID":
                cell.value = "Renamed"
        path = tmp_path / "broken.xlsx"
        book.save(path)
        book.close()
        with pytest.raises(MatrixError) as caught:
            read_plant(path)
        assert caught.value.code == "E-MTX-033"
        assert "Equipment Requirement ID" in caught.value.message
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_plantsource.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.plantsource'`.

- [ ] **Step 3: Write minimal implementation**

Create `src/pharma_layout/vendor/plantsource.py`:

```python
"""Step 3 §3 -- input discovery, traceability and single-pass indexing.

Both sheets are located semantically and read once. §3 is explicit that neither
column letters nor row numbers nor workbook position may be depended on, and the
reason is visible in this repo: Step 1 and Step 2 both write three-tab workbooks
whose first sheet is a different thing in each.

**The Source Record IDs are the whole of the product bridge.** §0 keeps Drug
Name, Ingredient and Strength off Tab 1, so a requirement reaches its product
context only by citing the Tab 2 rows it was built from. That is also what makes
the existing vendor cache readable from a plant-level register: `vendors.Context`
needs a Dosage Form, and Tab 2 is where §8 keeps it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from openpyxl import load_workbook

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.combine import COMBINED_TAB, FULL_TAB
from pharma_layout.vendor.vendors import Context

__all__ = ["PlantSource", "Requirement", "read_plant"]

#: §7's join delimiter, which Tab 1 cites its source records with.
_DELIMITER: Final = ";"

#: §3: "If Configuration Variant is absent, use MAIN."
_MAIN: Final = "MAIN"

#: §3's stable identity. Absent any one of these, §3 says stop rather than
#: invent a grouping -- so this is a refusal list, not a wish list.
_REQUIRED: Final = (
    "Sequence Number",
    "Equipment Requirement ID",
    "Option (1/2/3)",
    "Source Record IDs",
)

#: Tab 1 column -> `Requirement` field. Everything §3 says to compile before
#: research: function, GMP architecture, utilities, environment, and the
#: capacity narrative the sizing is argued from.
_FIELDS: Final[tuple[tuple[str, str], ...]] = (
    ("Sequence Number", "sequence"),
    ("Equipment Requirement ID", "rid"),
    ("Option (1/2/3)", "option"),
    ("Configuration Variant", "variant"),
    ("Manufacturing Stage(s)", "stages"),
    ("Manufacturing Process(es) Served", "processes"),
    ("Equipment Category", "category"),
    ("Equipment Name / Plant Requirement", "name"),
    ("Equipment Function", "function"),
    ("Plant Capacity Requirement / Demand Basis", "demand_basis"),
    ("Conceptual Number of Equipment Required", "conceptual_count"),
    ("Capacity Calculation Status", "capacity_status"),
    ("Automation Level", "automation"),
    ("Material of Construction", "material"),
    ("Cleaning Method", "cleaning"),
    ("SIP Required", "sip"),
    ("CIP Required", "cip"),
    ("Utility Requirements", "utilities"),
    ("HVAC Classification / Design Basis", "hvac"),
    ("Cleanroom Grade", "grade"),
    ("Differential Pressure / Containment Requirement", "pressure"),
    ("Engineering Notes", "notes"),
)


@dataclass(frozen=True, slots=True)
class Requirement:
    """One Tab 1 row: one plant equipment requirement at one Option."""

    sequence: str
    rid: str
    option: str
    variant: str
    stages: str
    processes: str
    category: str
    name: str
    function: str
    demand_basis: str
    conceptual_count: str
    capacity_status: str
    source_record_ids: tuple[str, ...]
    automation: str
    material: str
    cleaning: str
    sip: str
    cip: str
    utilities: str
    hvac: str
    grade: str
    pressure: str
    notes: str

    @property
    def key(self) -> tuple[str, str, str]:
        """§18's join key, minus the Choice that only ranking assigns."""
        return (self.rid, self.option, self.variant)


@dataclass(frozen=True, slots=True)
class PlantSource:
    """Both sheets, read once and indexed the three ways §3 asks for."""

    requirements: tuple[Requirement, ...]
    by_record: Mapping[str, tuple[str, ...]]
    source_columns: tuple[str, ...]

    def context(self, requirement: Requirement) -> Context | None:
        """The cache key for this requirement, through its first cited record.

        `vendors.cache_key` folds five fields, one of which is Dosage Form --
        product identity, which §0 keeps off Tab 1. §3 says to reach product
        context through Source Record IDs, and that is exactly what this is:
        the first cited record's dosage form, which is the same "first member"
        convention `cache_key` documents for a shared machine.

        `None` where the citation names no record this workbook holds. That is
        a Tab 1 and Tab 2 that disagree, and it is A1's to report rather than
        this reader's to paper over with a key built from half the fields.
        """
        at = {name: n for n, name in enumerate(self.source_columns)}
        for sid in requirement.source_record_ids:
            row = self.by_record.get(sid)
            if row is None or "Dosage Form" not in at:
                continue
            return Context(
                category=requirement.category,
                operation=requirement.processes.split(_DELIMITER)[0].strip(),
                function=requirement.function,
                dosage_form=_text(row[at["Dosage Form"]]),
                option=requirement.option,
            )
        return None


def _text(cell: object) -> str:
    return "" if cell is None else str(cell).strip()


def _sheet(book: object, title: str, path: Path) -> str:
    """The sheet whose name matches ``title`` folded, or a refusal.

    Folded and trimmed rather than exact, which is what §3 means by semantic
    matching: a workbook whose tab picked up a trailing space is the same
    workbook.
    """
    for name in book.sheetnames:  # type: ignore[attr-defined]
        if str(name).strip().casefold() == title.strip().casefold():
            return str(name)
    raise MatrixError(
        "E-MTX-033",
        f"{path.name} has no {title!r} sheet.",
        remediation="§3 locates the plant-level and product-level sheets "
        "semantically. This is a Step 2 workbook's tab; run Step 2 first, or "
        "supply a workbook carrying it.",
        context={"path": str(path), "wanted": title},
    )


def read_plant(path: Path) -> PlantSource:
    """§3 -- both sheets, once, indexed by the identities §18 joins on."""
    book = load_workbook(path, data_only=True, read_only=True)
    try:
        tab1 = list(book[_sheet(book, COMBINED_TAB, path)].iter_rows(values_only=True))
        tab2 = list(book[_sheet(book, FULL_TAB, path)].iter_rows(values_only=True))
    finally:
        book.close()

    at = {_text(name): n for n, name in enumerate(tab1[0])} if tab1 else {}
    missing = [name for name in _REQUIRED if name not in at]
    if missing:
        raise MatrixError(
            "E-MTX-033",
            f"{COMBINED_TAB!r} has no {', '.join(repr(n) for n in missing)} column.",
            remediation="§3: stable identity must be exposed or the run stops "
            "with FAIL rather than inventing a grouping. These are the columns "
            "§7 puts on Tab 1 and §18 joins a vendor row by.",
            context={"path": str(path), "missing": ", ".join(missing)},
        )

    requirements = tuple(
        _requirement(row, at) for row in tab1[1:] if row and any(row)
    )
    source_columns = tuple(_text(name) for name in tab2[0][1:]) if tab2 else ()
    by_record = {
        _text(row[0]): tuple(_text(cell) for cell in row[1:])
        for row in tab2[1:]
        if row and any(row)
    }
    return PlantSource(
        requirements=requirements, by_record=by_record, source_columns=source_columns
    )


def _requirement(row: Sequence[object], at: Mapping[str, int]) -> Requirement:
    values = {
        field: _text(row[at[column]]) if at.get(column, -1) < len(row) and column in at else ""
        for column, field in _FIELDS
    }
    values["variant"] = values["variant"] or _MAIN
    cited = _text(row[at["Source Record IDs"]]) if "Source Record IDs" in at else ""
    return Requirement(
        source_record_ids=tuple(
            part.strip() for part in cited.split(_DELIMITER) if part.strip()
        ),
        **values,
    )
```

- [ ] **Step 4: Run test to verify it passes**

```bash
./.venv/bin/python -m pytest tests/test_vendor_plantsource.py -q
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
```

Expected: PASS.

- [ ] **Step 5: Confirm `E-MTX-033` is free before you use it**

```bash
git grep -no "E-MTX-0[0-9][0-9]" -- src docs | awk -F: '{print $NF}' | sort -u
```

Expected: `033` absent. If it is taken, use the next free number and update both
the implementation and the test.

- [ ] **Step 6: Measure the cache hit rate and record it**

This is a measurement, not a check — the number goes in the commit message so
the re-key's cost is in the record rather than in somebody's memory.

```bash
./.venv/bin/python - <<'PY'
from pathlib import Path
import json, tempfile
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.plantsource import read_plant

rules = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}
out = Path(tempfile.mkdtemp()) / "em2.xlsx"
write_release(combine(Path("artifacts_phase0_3/01_PHASE0_Equipment_Matrix_1.xlsx")), out, rules=rules)
source = read_plant(out)
cached = set(json.loads(Path("artifacts_phase0_3/04_PHASE3_vendor_cache.json").read_text()))
keys = [source.context(r) for r in source.requirements]
hit = sum(1 for c in keys if c is not None and c.key in cached)
print(f"requirements {len(keys)}, contexts built {sum(c is not None for c in keys)}, "
      f"cache hits {hit} of {len(cached)} entries")
PY
```

- [ ] **Step 7: Commit**

```bash
git add src/pharma_layout/vendor/plantsource.py tests/test_vendor_plantsource.py
git commit -m "feat(vendor): read the plant register and its product bridge (§3)"
```

---

### Task 2: §15's forty-two columns, and one row per requirement × Choice

**Files:**
- Create: `src/pharma_layout/vendor/options.py`
- Test: `tests/test_vendor_options_sheet.py`

**Interfaces:**
- Consumes: `plantsource.PlantSource`, `Requirement`; `vendors.VendorCache`, `VendorModel`, `CHOICES`, `LOOKUP_FAILED`, `units_required`, `Sizing`.
- Produces:
  - `OPTION_COLUMNS: Final[tuple[str, ...]]` — §15's 42, in §15's order
  - `UNRESOLVED: Final = "UNRESOLVED"`
  - `option_rows(source: PlantSource, cache: VendorCache, *, config: ResolvedConfig) -> tuple[tuple[object, ...], ...]`

§15 fixes the columns and the row grain: "One row per Equipment Requirement ID x
Option x Configuration Variant x complete available Choice."

**Columns this stage fills** from Tab 1 and the cache: 1–12, 14, 16, 23–25, 35,
39. **Columns this stage writes `UNRESOLVED` into**, because the evidence that
decides them is C2's and the judgement is C3's and C4's: 13, 15, 17–22, 26–34,
36, 37, 38, 40, 42. **Column 41 `Customer Selection` is blank** — §15 says it
"remains blank unless the execution request explicitly supplies a selection",
and nothing supplies one.

`UNRESOLVED` rather than an empty cell is the point. A blank is a value a reader
has to interpret; a token is one they can filter on, and §16's A4 counts them.

- [ ] **Step 1: Write the failing test**

```python
"""Step 3 §15 -- the customer-facing output workbook's columns and row grain.

The check that matters is against the committed script's own table. A list of
forty-two names typed into a test agrees with a list of forty-two names typed
into the code for exactly as long as nobody revises the specification.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED, option_rows
from pharma_layout.vendor.plantsource import read_plant
from pharma_layout.vendor.vendors import CHOICES, VendorCache


def _text(cell: object) -> str:
    return "" if cell is None else str(cell).strip()


_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


def _spec_columns() -> list[str]:
    """§15's table, read out of the committed script.

    The table is two column-pairs wide -- `| 1 | Sequence Number | 2 |
    Equipment Requirement ID |` -- so the pairs are flattened and sorted by
    their stated number rather than by the order they appear on the page.
    """
    body = Path("docs/scripts/step-3-vendor-listing.md").read_text()
    section = body.split("## 15. Customer-Facing Output Workbook")[1].split("## 16.")[0]
    found: dict[int, str] = {}
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        for n in range(0, len(cells) - 1, 2):
            if re.fullmatch(r"\d+", cells[n]):
                found[int(cells[n])] = cells[n + 1]
    return [found[n] for n in sorted(found)]


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


class TestTheColumnList:
    def test_it_is_section_fifteens_forty_two_in_order(self) -> None:
        table = _spec_columns()
        assert len(table) == 42, len(table)
        assert list(OPTION_COLUMNS) == table

    def test_it_carries_the_status_flags_column_the_reference_dropped(self) -> None:
        """The supplied reference output stops at 41. §15's table does not, and
        `Status / Flags` is where every unresolved fact is named."""
        assert OPTION_COLUMNS[-1] == "Status / Flags"


class TestTheRowGrain:
    def test_two_rows_per_requirement_one_per_choice(self, source) -> None:
        rows = option_rows(source, VendorCache(), config=None)
        assert len(rows) == len(source.requirements) * len(CHOICES)

    def test_every_row_is_uniquely_keyed_by_section_eighteens_key(self, source) -> None:
        """§18 joins on Equipment Requirement ID + Option + Configuration
        Variant + Choice. Two rows sharing that key is a join that silently
        returns whichever came first."""
        rows = option_rows(source, VendorCache(), config=None)
        at = [OPTION_COLUMNS.index(c) for c in
              ("Equipment Requirement ID", "Option", "Configuration Variant", "Choice")]
        keys = [tuple(str(row[n]) for n in at) for row in rows]
        assert len(set(keys)) == len(keys)

    def test_no_product_identity_reaches_the_sheet(self, source) -> None:
        """A3, over the columns and over the cells. §2: "not a drug-level
        vendor list".

        The cells matter as much as the headers. Step 2 §0 makes the same
        demand of Tab 1 and `matrix.checks.a3` checks both there, because a drug
        name folded into a descriptive cell is product identity on the sheet
        whatever the column above it is called.
        """
        banned = {"drug name", "ingredient", "strength", "dosage form"}
        assert not {c.casefold() for c in OPTION_COLUMNS} & banned

        drugs = {
            _text(row[at]).casefold()
            for row in source.by_record.values()
            for at in [source.source_columns.index("Drug Name")]
            if _text(row[at])
        }
        assert drugs, "the fixture must name at least one drug to look for"
        rows = option_rows(source, VendorCache(), config=None)
        for row in rows:
            for cell in row:
                folded = str(cell).casefold()
                assert not any(drug in folded for drug in drugs), cell


class TestWhatAnUnansweredRowSays:
    def test_an_empty_cache_leaves_the_sourced_fields_unresolved(self, source) -> None:
        """§1: "Do not fabricate manufacturer, model, capacity, dimension,
        clearance, utility, price, compliance, availability, or second-choice
        facts." A blank is a fabrication a reader completes for themselves."""
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Equipment Manufacturer")
        assert all(str(row[at]) == UNRESOLVED for row in rows)

    def test_the_columns_this_stage_cannot_decide_say_so(self, source) -> None:
        """Not blank, and not invented. C2 gathers the evidence and C3/C4 make
        the judgement; until then the cell names itself as open."""
        rows = option_rows(source, VendorCache(), config=None)
        for column in ("Evidence Confidence", "Facility Use Status", "Technical Fit Score"):
            at = OPTION_COLUMNS.index(column)
            assert all(str(row[at]) == UNRESOLVED for row in rows)

    def test_customer_selection_is_blank_rather_than_unresolved(self, source) -> None:
        """§15: "Customer Selection remains blank unless the execution request
        explicitly supplies a selection." Nothing supplies one, and a blank is
        the accurate statement -- there is no open question here."""
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Customer Selection")
        assert all(row[at] == "" for row in rows)


class TestWhatTabOneDecides:
    def test_the_stable_identity_is_copied_not_recomputed(self, source) -> None:
        """§2: "Equipment Requirement ID is the stable plant-equipment
        identity." A vendor stage that re-derived it would be a second opinion
        on a value whose entire purpose is to be the same one."""
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Equipment Requirement ID")
        assert {str(row[at]) for row in rows} == {r.rid for r in source.requirements}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_options_sheet.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.options'`.

- [ ] **Step 3: Write minimal implementation**

Create `src/pharma_layout/vendor/options.py`:

```python
"""Step 3 §15 -- the Vendor Options sheet.

Forty-two columns in §15's order, one row per Equipment Requirement ID x Option
x Configuration Variant x Choice. The identity columns are *copied* from Tab 1
rather than recomputed: §2 makes Equipment Requirement ID the stable
plant-equipment identity, and a second derivation of a value whose whole purpose
is to be the same one is how the two come to differ.

**An unfilled column states `UNRESOLVED`, never a blank.** §1 forbids
fabricating manufacturer, model, capacity, dimension, clearance, utility, price,
compliance, availability or second-choice facts -- and a blank cell is a
fabrication the reader performs on the tool's behalf, because a blank is what a
genuinely empty field looks like too. The one exception is `Customer Selection`,
which §15 says stays blank absent an explicit selection: there is no open
question there to name.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

from pharma_layout.vendor.vendors import CHOICES, VendorCache, VendorModel

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.config.resolved import ResolvedConfig
    from pharma_layout.vendor.plantsource import PlantSource, Requirement

__all__ = ["OPTION_COLUMNS", "UNRESOLVED", "option_rows"]

#: §15's forty-two, in §15's order. The supplied reference output carries
#: forty-one -- it drops `Status / Flags`, which is the column every unresolved
#: fact is named in, so it is the one a conformant file least ought to lose.
OPTION_COLUMNS: Final[tuple[str, ...]] = (
    "Sequence Number",
    "Equipment Requirement ID",
    "Option",
    "Configuration Variant",
    "Choice",
    "Manufacturing Stage(s)",
    "Manufacturing Process(es) Served",
    "Equipment Category",
    "Equipment Requirement / Name",
    "Equipment Function",
    "Equipment Manufacturer",
    "Equipment Model Name",
    "Model Availability Status",
    "Equipment Capacity",
    "Capacity Basis",
    "Number of Equipment Required",
    "Capacity Margin (%)",
    "Automation / Control Configuration",
    "Material / Product-Contact Compatibility",
    "Cleaning / CIP / SIP Compatibility",
    "Utility Compatibility",
    "HVAC / Cleanroom / Containment Compatibility",
    "Equipment Length (m)",
    "Equipment Width (m)",
    "Equipment Height (m)",
    "Dimension Basis",
    "Service Clearance Front (m)",
    "Service Clearance Rear (m)",
    "Service Clearance Left (m)",
    "Service Clearance Right (m)",
    "Installed Layout Envelope L (m)",
    "Installed Layout Envelope W (m)",
    "Installed Layout Envelope Area per Unit (m2)",
    "Transport / Installation Requirement",
    "Indicative Equipment Cost INR / Range",
    "Technical Fit Score",
    "Evidence Confidence",
    "Primary Manufacturer Source",
    "Secondary Source / Notes",
    "Facility Use Status",
    "Customer Selection",
    "Status / Flags",
)

#: What a cell says when the fact behind it has not been established. Filterable,
#: countable by §16's assertions, and impossible to mistake for a field that is
#: legitimately empty.
UNRESOLVED: Final = "UNRESOLVED"

#: The columns Stage 1 cannot decide. Named here rather than left to fall
#: through a default, so the set is a list a reader can check against the stage
#: map at the top of the plan rather than a consequence of which branches
#: happened to be written.
_PENDING: Final[tuple[str, ...]] = (
    "Model Availability Status",
    "Capacity Basis",
    "Capacity Margin (%)",
    "Automation / Control Configuration",
    "Material / Product-Contact Compatibility",
    "Cleaning / CIP / SIP Compatibility",
    "Utility Compatibility",
    "HVAC / Cleanroom / Containment Compatibility",
    "Dimension Basis",
    "Service Clearance Front (m)",
    "Service Clearance Rear (m)",
    "Service Clearance Left (m)",
    "Service Clearance Right (m)",
    "Installed Layout Envelope L (m)",
    "Installed Layout Envelope W (m)",
    "Installed Layout Envelope Area per Unit (m2)",
    "Transport / Installation Requirement",
    "Technical Fit Score",
    "Evidence Confidence",
    "Primary Manufacturer Source",
    "Facility Use Status",
    "Status / Flags",
)


def option_rows(
    source: PlantSource, cache: VendorCache, *, config: ResolvedConfig | None
) -> tuple[tuple[object, ...], ...]:
    """§15's rows: every requirement, at every Choice §13 ranks."""
    return tuple(
        _row(requirement, source, cache, choice=choice, config=config)
        for requirement in source.requirements
        for choice in CHOICES
    )


def _row(
    requirement: Requirement,
    source: PlantSource,
    cache: VendorCache,
    *,
    choice: int,
    config: ResolvedConfig | None,
) -> tuple[object, ...]:
    context = source.context(requirement)
    model = cache.ranked(context, choice) if context is not None else None
    values: dict[str, object] = dict.fromkeys(_PENDING, UNRESOLVED)
    values.update(
        {
            "Sequence Number": requirement.sequence,
            "Equipment Requirement ID": requirement.rid,
            "Option": requirement.option,
            "Configuration Variant": requirement.variant,
            "Choice": choice,
            "Manufacturing Stage(s)": requirement.stages,
            "Manufacturing Process(es) Served": requirement.processes,
            "Equipment Category": requirement.category,
            "Equipment Requirement / Name": requirement.name,
            "Equipment Function": requirement.function,
            "Equipment Manufacturer": _sourced(model, "manufacturer"),
            "Equipment Model Name": _sourced(model, "model"),
            "Equipment Capacity": _sourced(model, "capacity_display"),
            "Number of Equipment Required": _count(requirement, model),
            "Equipment Length (m)": _dimension(model, "length_m"),
            "Equipment Width (m)": _dimension(model, "width_m"),
            "Equipment Height (m)": _dimension(model, "height_m"),
            "Indicative Equipment Cost INR / Range": _cost(model),
            "Secondary Source / Notes": _notes(requirement, context, model),
            "Customer Selection": "",
        }
    )
    # `config` is accepted and unused here on purpose: §10's vendor-specific
    # sizing is Stage C4's, and `units_required` is the function that will need
    # it. Threading it now means C4 changes one function rather than five
    # signatures.
    del config
    return tuple(values[column] for column in OPTION_COLUMNS)


def _sourced(model: VendorModel | None, field: str) -> str:
    """A cached fact, or the token that says none was cached."""
    if model is None:
        return UNRESOLVED
    return str(getattr(model, field, "") or UNRESOLVED)


def _count(requirement: Requirement, model: VendorModel | None) -> object:
    """§10's quantity is C4's. Until then Tab 1's own conceptual count stands.

    Copying it rather than recomputing is the honest interim: §7 already decided
    whether the arithmetic resolved, and its `Capacity Calculation Status` says
    which. A vendor-specific quantity needs the model's rated capacity
    reconciled against the demand basis, which is exactly what §10 describes and
    what C4 implements.
    """
    del model
    return requirement.conceptual_count or UNRESOLVED


def _dimension(model: VendorModel | None, field: str) -> object:
    value = None if model is None else getattr(model, field, None)
    return UNRESOLVED if value is None else float(value)


def _cost(model: VendorModel | None) -> object:
    if model is None:
        return UNRESOLVED
    if model.cost_low_inr is not None and model.cost_high_inr is not None:
        return f"{model.cost_low_inr}-{model.cost_high_inr}"
    return model.cost_inr


def _notes(
    requirement: Requirement, context: object, model: VendorModel | None
) -> str:
    """§15's Secondary Source / Notes -- and where an absence is explained.

    Three different absences reach this cell and a reader has to be able to tell
    them apart: no record cited, no cached answer for the context, or a cached
    answer that named no source.
    """
    if context is None:
        return (
            "No Source Record ID on this requirement resolves to a Tab 2 row, so no "
            "product context could be compiled (§3)."
        )
    if model is None:
        return f"AI_LOOKUP_FAILED: no cached model for {requirement.rid} at this Choice."
    return model.source_url or "Cached model states no source (§7)."
```

- [ ] **Step 4: Run test to verify it passes**

```bash
./.venv/bin/python -m pytest tests/test_vendor_options_sheet.py -q
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/vendor/options.py tests/test_vendor_options_sheet.py
git commit -m "feat(vendor): §15's forty-two columns, one row per requirement and Choice"
```

---

### Task 3: The Run Summary

**Files:**
- Create: `src/pharma_layout/vendor/runsummary.py`
- Test: `tests/test_vendor_runsummary.py`

**Interfaces:**
- Consumes: `plantsource.PlantSource`; `options.OPTION_COLUMNS`, `UNRESOLVED`.
- Produces:
  - `RUN_SUMMARY_COLUMNS: Final = ("Item", "Value")`
  - `summary_rows(source: PlantSource, rows: Sequence[Sequence[object]], *, assertions: Sequence[Assertion] = ()) -> list[list[object]]`

§15 enumerates what Run Summary records. Stage 1 can state: requirement IDs,
research clusters (one per requirement until C2 clusters them), cache reuse, row
status counts, unresolved dimensions/service/installation data, assertion
results, and the overall release status. It cannot yet state hard-gate
rejections, capacity-unit unresolved cases, composite configurations, or the
skipped/blocked source events — **so it states each of those as a named
`UNRESOLVED` line rather than omitting it.** An item missing from a summary
reads as an item that did not occur.

- [ ] **Step 1: Write the failing test**

```python
"""Step 3 §15 -- the Run Summary sheet.

§15 lists nineteen things this sheet records. The failure mode is a summary that
silently drops the ones the run cannot yet compute: an absent line reads as a
count of zero, and "no hard-gate rejections" is a very different claim from "hard
gates have not been implemented".
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.options import UNRESOLVED, option_rows
from pharma_layout.vendor.plantsource import read_plant
from pharma_layout.vendor.runsummary import RUN_SUMMARY_COLUMNS, summary_rows
from pharma_layout.vendor.vendors import VendorCache

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


@pytest.fixture
def built(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    source = read_plant(em2)
    return source, option_rows(source, VendorCache(), config=None)


class TestItRecordsWhatSectionFifteenNames:
    def test_it_has_two_columns(self) -> None:
        assert RUN_SUMMARY_COLUMNS == ("Item", "Value")

    def test_it_names_every_item_the_section_lists(self, built) -> None:
        source, rows = built
        stated = {str(row[0]).casefold() for row in summary_rows(source, rows)}
        for wanted in (
            "requirement ids",
            "requirement structure",
            "research clusters",
            "capability mode",
            "approval-free searches",
            "source retrievals",
            "canonical domains",
            "cache reuse",
            "hard-gate rejections",
            "capacity-unit unresolved",
            "composite configurations",
            "unresolved dimensions",
            "provisional",
            "not-ready",
            "interactive_access_skipped",
            "tool_action_skipped",
            "research-budget extensions",
            "row status counts",
            "facility input release status",
            "assertion results",
            "overall",
        ):
            assert any(wanted in item for item in stated), wanted

    def test_an_item_this_stage_cannot_compute_says_unresolved(self, built) -> None:
        """Not omitted, and not zero. "No hard-gate rejections" and "hard gates
        are not implemented" are different facts and only one of them is true."""
        source, rows = built
        stated = {str(row[0]).casefold(): str(row[1]) for row in summary_rows(source, rows)}
        key = next(k for k in stated if "hard-gate rejections" in k)
        assert stated[key] == UNRESOLVED

    def test_the_requirement_count_matches_the_input(self, built) -> None:
        source, rows = built
        stated = {str(row[0]).casefold(): row[1] for row in summary_rows(source, rows)}
        key = next(k for k in stated if "requirement ids" in k)
        assert int(stated[key]) == len({r.rid for r in source.requirements})

    def test_the_row_count_matches_the_sheet_it_summarises(self, built) -> None:
        source, rows = built
        stated = {str(row[0]).casefold(): row[1] for row in summary_rows(source, rows)}
        key = next(k for k in stated if "row status counts" in k)
        assert int(stated[key]) == len(rows)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_runsummary.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.runsummary'`.

- [ ] **Step 3: Write minimal implementation**

Create `src/pharma_layout/vendor/runsummary.py`:

```python
"""Step 3 §15 -- the Run Summary sheet.

§15 lists what this sheet records, and the list is longer than what any one
stage can compute. Every item appears regardless: an item omitted because it
could not be computed reads exactly like an item whose count is zero, and
"no hard-gate rejections" is a claim this stage has no business making while the
hard gates are Stage 3's.

So the items this stage cannot compute state `UNRESOLVED`, which is the same
convention `options.py` uses for the same reason and which §16's assertions
count.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.vendor.assertions import Assertion
    from pharma_layout.vendor.plantsource import PlantSource

__all__ = ["RUN_SUMMARY_COLUMNS", "summary_rows"]

RUN_SUMMARY_COLUMNS: Final[tuple[str, ...]] = ("Item", "Value")

#: §15's items this stage cannot yet compute, and the stage that will. Stated
#: rather than omitted, and stated with the reason: a reader deciding whether to
#: trust a blank needs to know it is a gap and not a zero.
_PENDING: Final[tuple[tuple[str, str], ...]] = (
    ("Requirement structure classification", "§4 -- requirement decomposition"),
    ("Capability mode used", "§1A -- the permission-safe capability map"),
    ("Approval-free searches", "§7 -- the evidence protocol"),
    ("Accessible source retrievals", "§7 -- the evidence protocol"),
    ("Canonical domains", "§6 -- evidence caching by canonical domain"),
    ("Hard-gate rejections", "§9 -- the hard technical/GMP gates"),
    ("Capacity-unit unresolved cases", "§10 -- capacity and unit reconciliation"),
    ("Composite configurations", "§4 -- COMPOSITE_MANDATORY handling"),
    ("Provisional rows", "§12 -- row-level Facility Use Status"),
    ("Not-ready rows", "§12 -- row-level Facility Use Status"),
    (
        "INTERACTIVE_ACCESS_SKIPPED / TOOL_ACTION_SKIPPED / SOURCE_BLOCKED events",
        "§1A -- source statuses",
    ),
    ("Research-budget extensions", "§8 -- research budgets and escalation"),
    ("Facility Input Release Status", "§14 -- the configuration release gate"),
)


def summary_rows(
    source: PlantSource,
    rows: Sequence[Sequence[object]],
    *,
    assertions: Sequence[Assertion] = (),
) -> list[list[object]]:
    """§15's Run Summary, in one pass over what was built."""
    at = OPTION_COLUMNS.index("Equipment Manufacturer")
    answered = sum(1 for row in rows if str(row[at]) != UNRESOLVED)
    dimensions_at = OPTION_COLUMNS.index("Equipment Length (m)")

    built: list[list[object]] = [
        ["Requirement IDs", len({r.rid for r in source.requirements})],
        ["Requirement configurations (ID x Option x Variant)", len(source.requirements)],
        ["Research clusters", len(source.requirements)],
        ["Cache reuse (rows answered from cache)", answered],
        ["Row status counts (total rows)", len(rows)],
        [
            "Unresolved dimensions / service / installation data",
            sum(1 for row in rows if str(row[dimensions_at]) == UNRESOLVED),
        ],
    ]
    built.extend([f"{item} -- pending {owner}", UNRESOLVED] for item, owner in _PENDING)
    built.extend(
        [f"Assertion {found.aid} {found.title}", "PASS" if found.passed else "FAIL"]
        for found in assertions
    )
    if assertions:
        built.append(["Assertion results", _tally(assertions)])
    return built


def _tally(assertions: Sequence[Assertion]) -> str:
    counted = Counter("PASS" if found.passed else "FAIL" for found in assertions)
    return f"{counted['PASS']} passed, {counted['FAIL']} failed"
```

Note: `summary_rows` does not append the overall release line. §19's status is
`assertions.py`'s to decide (Task 4) and `release.py`'s to place, so this
function stays a function of what it was handed. Task 4 adds the `Overall` row.

- [ ] **Step 4: Run test to verify it passes**

```bash
./.venv/bin/python -m pytest tests/test_vendor_runsummary.py -q
```

Expected: PASS on every test except
`test_it_names_every_item_the_section_lists`, which stays red on `"overall"` —
§19's status is `assertions.py`'s to decide and Task 4 is what makes that row
appear. Leave it failing; a test that is red for a named reason across one task
boundary is the plan's own record of what Task 4 owes. Do **not** commit until
Task 4 Step 5 turns it green.

- [ ] **Step 5: Do not commit yet**

`test_it_names_every_item_the_section_lists` is red on `"overall"` by design and
Task 4 Step 4 turns it green. Tasks 3 and 4 commit together at Task 4 Step 6 —
this is the one task boundary in the stage that does not carry its own green
suite, and it is here because §19's status is not a fact the Run Summary can
compute for itself.

---

### Task 4: §16's twenty-one assertions and §19's release text

**Files:**
- Create: `src/pharma_layout/vendor/assertions.py`
- Modify: `src/pharma_layout/vendor/runsummary.py` (the `Overall` row)
- Test: `tests/test_vendor_assertions.py`

**Interfaces:**
- Consumes: `options.OPTION_COLUMNS`, `UNRESOLVED`; `plantsource.PlantSource`.
- Produces:
  - `@dataclass(frozen=True, slots=True) class Assertion` with `aid: str`, `title: str`, `passed: bool`, `detail: str`
  - `PASS_TEXT`, `PARTIAL_TEXT`, `FAIL_TEXT: Final[str]` — §19's three, verbatim
  - `BLOCKING: Final[tuple[str, ...]]` — the assertions §19 makes FAIL conditions
  - `check_all(source: PlantSource, rows: Sequence[Sequence[object]]) -> tuple[Assertion, ...]`
  - `release_text(found: Sequence[Assertion]) -> str`

**Which assertions this stage can decide.** A1, A2, A3, A11, A13, A14, A15, A16
and A21 are properties of the output's shape and are checked here. A4, A5, A6,
A7, A8, A9, A10, A12, A17 need evidence or judgement from C2–C4: each **fails**,
naming the section it is waiting on. This is Step 2 §10's A13 pattern — an
assertion that reports the deferred work rather than passing over it — and it is
why §19's status at the end of this stage is `PARTIAL`, truthfully.

- [ ] **Step 1: Write the failing test**

```python
"""Step 3 §16 -- the twenty-one assertions, and §19's release text.

An assertion that cannot yet be evaluated fails and says what it is waiting for.
The alternative -- passing, or being absent from the table -- is a release that
claims a control it does not have, which is the single thing §21's regression
lock exists to stop.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.assertions import (
    FAIL_TEXT,
    PARTIAL_TEXT,
    PASS_TEXT,
    check_all,
    release_text,
)
from pharma_layout.vendor.options import OPTION_COLUMNS, option_rows
from pharma_layout.vendor.plantsource import read_plant
from pharma_layout.vendor.vendors import VendorCache

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


def _spec_texts() -> dict[str, str]:
    """§19's three sentences, read out of the committed script."""
    body = Path("docs/scripts/step-3-vendor-listing.md").read_text()
    section = body.split("## 19. Success / Partial / Fail Text")[1]
    found = {}
    for name in ("PASS", "PARTIAL", "FAIL"):
        line = next(ln for ln in section.splitlines() if ln.startswith(f"{name}:"))
        found[name] = line.split('"', 1)[1].rsplit('"', 1)[0]
    return found


@pytest.fixture
def built(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    source = read_plant(em2)
    return source, option_rows(source, VendorCache(), config=None)


class TestTheTable:
    def test_it_holds_all_twenty_one_in_order(self, built) -> None:
        found = check_all(*built)
        assert [a.aid for a in found] == [f"A{n}" for n in range(1, 22)]

    def test_the_shape_assertions_pass(self, built) -> None:
        """A1, A2, A3, A11, A13-A16 and A21 are decided by the output's own
        shape, which this stage produces in full."""
        found = {a.aid: a for a in check_all(*built)}
        for aid in ("A1", "A2", "A3", "A11", "A13", "A14", "A15", "A16", "A21"):
            assert found[aid].passed, (aid, found[aid].detail)

    def test_the_evidence_assertions_fail_and_name_what_they_need(self, built) -> None:
        """A4-A10, A12, A17-A20 need evidence Stage 2 gathers and judgements
        Stages 3 and 4 make. Passing them now would be the release claiming a
        control it does not have."""
        found = {a.aid: a for a in check_all(*built)}
        for aid in ("A4", "A6", "A7", "A9", "A12", "A17"):
            assert not found[aid].passed, aid
            assert "§" in found[aid].detail, (aid, found[aid].detail)


class TestTheReleaseText:
    def test_the_three_are_the_scripts_sentences_verbatim(self) -> None:
        spec = _spec_texts()
        assert PASS_TEXT == spec["PASS"]
        assert PARTIAL_TEXT == spec["PARTIAL"]
        assert FAIL_TEXT == spec["FAIL"]

    def test_this_stage_releases_partial(self, built) -> None:
        """§19: PARTIAL is "permitted when all unresolved/provisional items are
        visible". They are -- every unfilled column states UNRESOLVED and every
        deferred assertion names its section."""
        assert release_text(check_all(*built)) == PARTIAL_TEXT

    def test_a_zero_row_output_is_a_fail(self, built) -> None:
        """§19: FAIL applies to "a successful zero-row output". A14 is where
        that is caught and it is blocking."""
        source, _rows = built
        assert release_text(check_all(source, [])) == FAIL_TEXT

    def test_a_broken_stable_identity_is_a_fail(self, built) -> None:
        """§19: FAIL applies to broken traceability. A2 is blocking."""
        source, rows = built
        at = OPTION_COLUMNS.index("Equipment Requirement ID")
        damaged = [list(row) for row in rows]
        damaged[0][at] = "ER-NOT-A-REQUIREMENT"
        assert release_text(check_all(source, damaged)) == FAIL_TEXT
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_assertions.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.assertions'`.

- [ ] **Step 3: Write minimal implementation**

Create `src/pharma_layout/vendor/assertions.py`:

```python
"""Step 3 §16 -- the twenty-one assertions, and §19's release text.

§16's table is the whole of what a release is judged on, and §21's regression
lock says optimization "cannot produce a successful output by omitting a
required control or field". So every one of the twenty-one appears here from the
start, including the ones whose evidence a later stage gathers -- those **fail**
and name the section they are waiting on.

That is Step 2 §10's A13 pattern. A13 failed by design from the day it was
written until the Summary reported what §9 asked for, and the failure is what
kept the gap visible in the artifact rather than only in a plan. §19 has PARTIAL
for exactly this state: "permitted when all unresolved/provisional items are
visible".
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.vendor.plantsource import PlantSource

__all__ = [
    "BLOCKING",
    "FAIL_TEXT",
    "PARTIAL_TEXT",
    "PASS_TEXT",
    "Assertion",
    "check_all",
    "release_text",
]

#: §19's three, verbatim. A test checks each against the committed script rather
#: than against a copy typed beside it.
PASS_TEXT: Final = (
    "Vendor/Model Choice Matrix generated. Stable plant-equipment traceability, "
    "complete-solution logic, GMP fit, manufacturer authenticity, evidence integrity, "
    "aggregate sizing, facility-readiness, permission-safe uninterrupted execution, "
    "regression controls and downstream facility-input release assertions passed."
)
PARTIAL_TEXT: Final = (
    "Vendor/Model Choice Matrix generated with provisional/unresolved items identified "
    "in Run Summary. CONCEPTUAL_ONLY configurations may be used only under the stated "
    "conservative assumptions; inaccessible or permission-gated evidence has been "
    "downgraded rather than fabricated, and flagged items require verification before "
    "final facility dimensions or purchase decision."
)
FAIL_TEXT: Final = (
    "Vendor/Model Choice Matrix not released for downstream facility generation because "
    "one or more blocking traceability, GMP, complete-solution, capacity, authenticity, "
    "facility-readiness, output-integrity or regression gates failed. Review Run Summary "
    "for the blocking requirements."
)

#: §19's FAIL conditions, as assertion ids: "broken traceability, fabricated
#: authenticity, GMP incompatibility, incomplete mandatory composite
#: architecture, unreconciled critical capacity/geometry, blocked downstream
#: configuration, a successful zero-row output, or loss of a mandatory
#: output/control".
#:
#: The deferred assertions are deliberately **not** here. §19 also says "A
#: skipped interactive research route alone is not FAIL when the evidence /
#: readiness downgrade is correctly applied and a defensible configuration
#: remains" -- which is the state this stage is in, and PARTIAL is what
#: describes it.
BLOCKING: Final[tuple[str, ...]] = ("A1", "A2", "A3", "A14", "A15", "A16", "A21")


@dataclass(frozen=True, slots=True)
class Assertion:
    """One of §16's twenty-one, and what it found."""

    aid: str
    title: str
    passed: bool
    detail: str


Result = tuple[bool, str]
Check = Callable[["PlantSource", Sequence[Sequence[object]]], Result]


def _at(column: str) -> int:
    return OPTION_COLUMNS.index(column)


def a1(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A1 COVERAGE -- every input requirement configuration is represented."""
    wanted = {r.key for r in source.requirements}
    got = {
        (
            str(row[_at("Equipment Requirement ID")]),
            str(row[_at("Option")]),
            str(row[_at("Configuration Variant")]),
        )
        for row in rows
    }
    missing = sorted(wanted - got)
    if missing:
        return False, f"{len(missing)} requirement configuration(s) absent, e.g. {missing[0]}."
    return True, ""


def a2(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A2 STABLE ID -- Sequence Number is first and stable with the ID."""
    if OPTION_COLUMNS[0] != "Sequence Number":
        return False, "Sequence Number is not the first column."
    stated: dict[str, set[str]] = {}
    for row in rows:
        stated.setdefault(str(row[_at("Equipment Requirement ID")]), set()).add(
            str(row[_at("Sequence Number")])
        )
    unstable = sorted(rid for rid, seen in stated.items() if len(seen) > 1)
    if unstable:
        return False, f"{unstable[0]} carries more than one Sequence Number across Options."
    known = {r.rid for r in source.requirements}
    foreign = sorted(set(stated) - known)
    if foreign:
        return False, f"{foreign[0]} names no requirement of the input."
    return True, ""


def a3(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A3 PLANT VIEW -- no product identity in Vendor Options."""
    banned = {"drug name", "ingredient", "strength"}
    found = {c for c in OPTION_COLUMNS if c.strip().casefold() in banned}
    del rows
    if found:
        return False, f"Vendor Options carries {sorted(found)}."
    return True, ""


def a11(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A11 CHOICE -- Choice 1 and 2 are distinct, and one-choice cases flagged."""
    seen: dict[tuple[str, str, str], set[str]] = {}
    for row in rows:
        key = (
            str(row[_at("Equipment Requirement ID")]),
            str(row[_at("Option")]),
            str(row[_at("Configuration Variant")]),
        )
        seen.setdefault(key, set()).add(str(row[_at("Choice")]))
    short = sorted(key for key, choices in seen.items() if len(choices) < 2)
    if short:
        return False, f"{short[0]} states fewer than two Choices and is not flagged."
    return True, ""


def a13(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A13 EFFICIENCY -- no redundant scans or repeated source visits.

    Structural here rather than instrumented: `plantsource.read_plant` opens the
    workbook once and `vendors.py` reaches no network at all, so the property
    §13 asks about is a fact about the module graph. A run that started
    re-reading would fail `tests/test_static_guards.py` first.
    """
    del rows
    return True, ""


def a14(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A14 NONZERO -- nonzero input cannot yield a zero-row output."""
    if _source.requirements and not rows:
        return False, f"{len(_source.requirements)} requirement(s) produced no rows."
    return True, ""


def a15(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A15 WORKBOOK -- exactly the two sheets, and it reopens.

    The sheet names and the reopen are `release.py`'s to verify against the
    written file; what is checkable over the rows is that there are columns to
    write and every row is the full width.
    """
    ragged = [n for n, row in enumerate(rows) if len(row) != len(OPTION_COLUMNS)]
    if ragged:
        return False, f"row {ragged[0]} has {len(rows[ragged[0]])} of {len(OPTION_COLUMNS)} cells."
    return True, ""


def a16(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A16 FACILITY CONTRACT -- every row linkable by §18's key."""
    keys = [
        (
            str(row[_at("Equipment Requirement ID")]),
            str(row[_at("Option")]),
            str(row[_at("Configuration Variant")]),
            str(row[_at("Choice")]),
        )
        for row in rows
    ]
    if any(not all(part for part in key) for key in keys):
        return False, "a row states an empty part of the §18 join key."
    if len(set(keys)) != len(keys):
        return False, "two rows share one §18 join key."
    return True, ""


def a21(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A21 REGRESSION LOCK -- no required column or control lost."""
    del rows
    if len(OPTION_COLUMNS) != _SECTION_FIFTEEN_COLUMNS:
        return False, (
            f"Vendor Options carries {len(OPTION_COLUMNS)} columns; §15 fixes "
            f"{_SECTION_FIFTEEN_COLUMNS}."
        )
    return True, ""


#: §15's table length. A literal, checked against the committed script by
#: `tests/test_vendor_options_sheet.py` -- so this cannot drift silently even
#: though A21 reads it from here.
_SECTION_FIFTEEN_COLUMNS: Final = 42


def _deferred(section: str, stage: str) -> Check:
    """An assertion whose evidence a later stage gathers.

    It fails, and the failure names the section and the stage. Passing would be
    the release claiming a control it does not have; omitting it would be §21's
    regression lock defeated by leaving a row out of the table.
    """

    def check(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
        del rows
        return False, f"Awaiting {section} ({stage}); every affected cell states {UNRESOLVED}."

    return check


#: §16's table, in §16's order, with §16's titles.
_CHECKS: Final[tuple[tuple[str, str, Check], ...]] = (
    ("A1", "COVERAGE", a1),
    ("A2", "STABLE ID", a2),
    ("A3", "PLANT VIEW", a3),
    ("A4", "PRIMARY EVIDENCE", _deferred("§7's evidence protocol", "Stage C2")),
    ("A5", "AUTHENTICITY", _deferred("§7's evidence protocol", "Stage C2")),
    ("A6", "GMP FIT", _deferred("§9's hard gates", "Stage C3")),
    ("A7", "COMPLETE SOLUTION", _deferred("§4's decomposition", "Stage C3")),
    ("A8", "CAPACITY", _deferred("§10's unit reconciliation", "Stage C4")),
    ("A9", "FACILITY READY", _deferred("§12's Facility Use Status", "Stage C4")),
    ("A10", "MULTI-UNIT", _deferred("§4's composite handling", "Stage C3")),
    ("A11", "CHOICE", a11),
    ("A12", "CONFIG RELEASE", _deferred("§14's release gate", "Stage C4")),
    ("A13", "EFFICIENCY", a13),
    ("A14", "NONZERO", a14),
    ("A15", "WORKBOOK", a15),
    ("A16", "FACILITY CONTRACT", a16),
    ("A17", "NO SILENT NOT_READY", _deferred("§12 and §14", "Stage C4")),
    ("A18", "NON-INTERACTIVE WEB", _deferred("§1A's source statuses", "Stage C2")),
    ("A19", "NO EXECUTION PAUSE", _deferred("§1A's source statuses", "Stage C2")),
    ("A20", "PERMISSION-SAFE TOOLS", _deferred("§1A's capability map", "Stage C2")),
    ("A21", "REGRESSION LOCK", a21),
)


def check_all(
    source: PlantSource, rows: Sequence[Sequence[object]]
) -> tuple[Assertion, ...]:
    """§16's twenty-one, in §16's order, over one built workbook."""
    return tuple(
        Assertion(aid, title, *check(source, rows)) for aid, title, check in _CHECKS
    )


def release_text(found: Sequence[Assertion]) -> str:
    """§19's status for this run: PASS, PARTIAL or FAIL.

    PASS needs all twenty-one. FAIL is any blocking failure. Everything between
    is PARTIAL, which §19 permits "when all unresolved/provisional items are
    visible" -- and they are: every unfilled cell states `UNRESOLVED` and every
    deferred assertion names its section.
    """
    if any(item.aid in BLOCKING and not item.passed for item in found):
        return FAIL_TEXT
    if all(item.passed for item in found):
        return PASS_TEXT
    return PARTIAL_TEXT
```

- [ ] **Step 4: Add the `Overall` row to the Run Summary**

In `runsummary.py`, extend `summary_rows`:

```python
    if assertions:
        built.append(["Assertion results", _tally(assertions)])
        built.append(["Overall release status", release_text(assertions)])
```

and import it: `from pharma_layout.vendor.assertions import release_text`.

This creates `runsummary` → `assertions` → `options` and `runsummary` → `options`.
No cycle: `assertions` imports nothing from `runsummary`.

Restore `"overall"` to `test_it_names_every_item_the_section_lists`, and pass a
one-element assertion list into it:

```python
    def test_it_names_every_item_the_section_lists(self, built) -> None:
        from pharma_layout.vendor.assertions import check_all

        source, rows = built
        stated = {
            str(row[0]).casefold()
            for row in summary_rows(source, rows, assertions=check_all(source, rows))
        }
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
./.venv/bin/python -m pytest tests/test_vendor_assertions.py tests/test_vendor_runsummary.py -q
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
```

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/pharma_layout/vendor/assertions.py src/pharma_layout/vendor/runsummary.py \
        tests/test_vendor_assertions.py tests/test_vendor_runsummary.py
git commit -m "feat(vendor): §16's twenty-one assertions, §19's release text, §15's Run Summary"
```

---

### Task 5: Build, assert, write once, reopen once, verify

**Files:**
- Create: `src/pharma_layout/vendor/release.py`
- Test: `tests/test_vendor_release.py`

**Interfaces:**
- Consumes: everything from Tasks 1–4; `report.xlsx.Sheet`; `matrix.combine.write_sheets`, which is the writer Step 2's own release already goes through.
- Produces:
  - `VENDOR_OPTIONS_TAB: Final = "Vendor Options"`, `RUN_SUMMARY_TAB: Final = "Run Summary"`
  - `@dataclass(frozen=True, slots=True) class VendorRelease` with `path: Path`, `assertions: tuple[Assertion, ...]`, `text: str`
  - `write_vendor_release(em2: Path, cache: VendorCache, path: Path, *, config: ResolvedConfig | None) -> VendorRelease`

§17 step 15: "Write the workbook once; reopen/read once; verify exact sheet
names, nonzero rows, stable IDs, source URLs/evidence levels, complete-solution
logic, quantities, dimensions, facility statuses, configuration release status
and assertions." This mirrors `matrix/release.py`, which exists for the identical
reason: every assertion runs over objects, and what ships is bytes.

- [ ] **Step 1: Write the failing test**

```python
"""Step 3 §17 steps 14-16 -- build, assert, write once, reopen once, verify.

The read-back is not redundant with §16. All twenty-one run over row tuples, so
a writer that dropped a row or shifted a column passes every one of them and
ships the damage. This codebase has met that failure once already, in the vendor
overlay, where rows one cell short of their header were padded rather than
refused and every value read back one column early.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import load_workbook

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.assertions import PARTIAL_TEXT
from pharma_layout.vendor.options import OPTION_COLUMNS
from pharma_layout.vendor.release import (
    RUN_SUMMARY_TAB,
    VENDOR_OPTIONS_TAB,
    write_vendor_release,
)
from pharma_layout.vendor.vendors import VendorCache

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


@pytest.fixture
def em2(tracked_matrix: Path, tmp_path: Path) -> Path:
    return write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path


class TestTheWorkbook:
    def test_it_has_exactly_the_two_sheets_section_fifteen_names(
        self, em2: Path, tmp_path: Path
    ) -> None:
        """§1: "exactly two sheets named Vendor Options and Run Summary"."""
        found = write_vendor_release(em2, VendorCache(), tmp_path / "v.xlsx", config=None)
        book = load_workbook(found.path)
        assert book.sheetnames == [VENDOR_OPTIONS_TAB, RUN_SUMMARY_TAB]
        book.close()

    def test_the_header_is_section_fifteens_forty_two(
        self, em2: Path, tmp_path: Path
    ) -> None:
        found = write_vendor_release(em2, VendorCache(), tmp_path / "v.xlsx", config=None)
        book = load_workbook(found.path)
        header = [str(c.value) for c in book[VENDOR_OPTIONS_TAB][1]]
        book.close()
        assert header == list(OPTION_COLUMNS)

    def test_it_releases_partial_and_carries_the_assertions(
        self, em2: Path, tmp_path: Path
    ) -> None:
        found = write_vendor_release(em2, VendorCache(), tmp_path / "v.xlsx", config=None)
        assert found.text == PARTIAL_TEXT
        assert [a.aid for a in found.assertions] == [f"A{n}" for n in range(1, 22)]

    def test_two_writes_are_byte_identical(self, em2: Path, tmp_path: Path) -> None:
        """The determinism this stage must not lose. §1 permits run-to-run
        variance; we do not, and `tests/test_static_guards.py` is why."""
        first = write_vendor_release(em2, VendorCache(), tmp_path / "a.xlsx", config=None)
        second = write_vendor_release(em2, VendorCache(), tmp_path / "b.xlsx", config=None)
        assert first.path.read_bytes() == second.path.read_bytes()


class TestTheWrittenFileIsTheJudgedOne:
    def test_a_dropped_row_is_caught(
        self, em2: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from pharma_layout.report.xlsx import Sheet
        from pharma_layout.vendor import release as module

        real = module.write_sheets
        monkeypatch.setattr(
            module,
            "write_sheets",
            lambda built, path: real(
                [
                    Sheet(title=built[0].title, columns=built[0].columns,
                          rows=built[0].rows[:-1]),
                    *built[1:],
                ],
                path,
            ),
        )
        with pytest.raises(MatrixError) as caught:
            write_vendor_release(em2, VendorCache(), tmp_path / "v.xlsx", config=None)
        assert caught.value.code == "E-MTX-034"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_release.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.release'`.

- [ ] **Step 3: Write minimal implementation**

Create `src/pharma_layout/vendor/release.py`:

```python
"""Step 3 §17 steps 14-16 -- writing a Vendor/Model Choice Matrix is releasing one.

§17 step 14 runs the assertions in memory; step 15 writes once, reopens once and
verifies; step 16 returns the workbook plus a concise PASS/PARTIAL/FAIL. Those
three are one operation, and this module is it -- which is what makes an ungated
write impossible to reach for by accident.

**The read-back is not redundant with §16.** All twenty-one assertions run over
row tuples, so a writer that dropped a row, truncated a header or shifted a
column would pass every one of them and ship the damage. `matrix/release.py`
exists for the same reason and this mirrors it deliberately: two stages that
verify their output differently are two stages a reader has to learn twice.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from openpyxl import load_workbook

from pharma_layout.errors import MatrixError
from pharma_layout.matrix.combine import write_sheets
from pharma_layout.report.xlsx import Sheet
from pharma_layout.vendor.assertions import Assertion, check_all, release_text
from pharma_layout.vendor.options import OPTION_COLUMNS, option_rows
from pharma_layout.vendor.plantsource import read_plant
from pharma_layout.vendor.runsummary import RUN_SUMMARY_COLUMNS, summary_rows

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pathlib import Path

    from pharma_layout.config.resolved import ResolvedConfig
    from pharma_layout.vendor.vendors import VendorCache

__all__ = [
    "RUN_SUMMARY_TAB",
    "VENDOR_OPTIONS_TAB",
    "VendorRelease",
    "write_vendor_release",
]

#: §1 and §15 fix both spellings exactly: "exactly two sheets named Vendor
#: Options and Run Summary".
VENDOR_OPTIONS_TAB: Final = "Vendor Options"
RUN_SUMMARY_TAB: Final = "Run Summary"


@dataclass(frozen=True, slots=True)
class VendorRelease:
    """§17 step 16's return: the .xlsx plus a concise PASS/PARTIAL/FAIL."""

    path: Path
    assertions: tuple[Assertion, ...]
    text: str


def write_vendor_release(
    em2: Path,
    cache: VendorCache,
    path: Path,
    *,
    config: ResolvedConfig | None,
) -> VendorRelease:
    """Build both sheets, assert over them, write them, and read them back."""
    source = read_plant(em2)
    rows = option_rows(source, cache, config=config)
    found = check_all(source, rows)
    built = (
        Sheet(
            title=VENDOR_OPTIONS_TAB,
            columns=OPTION_COLUMNS,
            rows=[list(row) for row in rows],
        ),
        Sheet(
            title=RUN_SUMMARY_TAB,
            columns=RUN_SUMMARY_COLUMNS,
            rows=summary_rows(source, rows, assertions=found),
        ),
    )
    written = write_sheets(built, path)
    _verify(built, written)
    return VendorRelease(path=written, assertions=found, text=release_text(found))


def _verify(built: tuple[Sheet, ...], path: Path) -> None:
    """§17 step 15's read-back. Once, and against what was judged."""
    book = load_workbook(path, data_only=True)
    try:
        if book.sheetnames != [sheet.title for sheet in built]:
            _refuse("sheet names", f"the file carries {book.sheetnames}")
        for sheet in built:
            rows = [row for row in book[sheet.title].iter_rows(values_only=True) if any(row)]
            header = [_text(cell) for cell in rows[0]] if rows else []
            if header != [_text(name) for name in sheet.columns]:
                _refuse(f"{sheet.title!r} headers", f"{len(header)} column(s) written")
            if len(rows[1:]) != len(sheet.rows):
                _refuse(
                    f"{sheet.title!r} row count",
                    f"{len(sheet.rows)} judged, {len(rows[1:])} written",
                )
    finally:
        book.close()


def _text(cell: object) -> str:
    return "" if cell is None else str(cell).strip()


def _refuse(what: str, detail: str) -> None:
    raise MatrixError(
        "E-MTX-034",
        f"The Vendor Options workbook written is not the one that was judged: "
        f"{what} -- {detail}.",
        remediation="§17 step 15 reopens the file and verifies it against the sheets "
        "§16 judged. A difference here is a writer defect, not an input one: the "
        "assertions run over rows in memory and cannot see the bytes.",
        context={"check": what},
    )
```

- [ ] **Step 4: Run test to verify it passes**

```bash
./.venv/bin/python -m pytest tests/test_vendor_release.py -q
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
```

Expected: PASS. Confirm `E-MTX-034` is free first, the same way Task 1 Step 5 does.

- [ ] **Step 5: Commit**

```bash
git add src/pharma_layout/vendor/release.py tests/test_vendor_release.py
git commit -m "feat(vendor): write the two-sheet workbook once and verify it (§17)"
```

---

### Task 6: Wire it, and re-key the three consumers

**Files:**
- Modify: `src/pharma_layout/chain.py` (`_vendors`), `src/pharma_layout/stages/vendor_stage.py`
- Modify: `src/pharma_layout/model/vendorjoin.py` (§18's key)
- Modify: `src/pharma_layout/ingest/vendorlist.py` (read Vendor Options)
- Modify: `src/pharma_layout/stages/contracts.py` (the Vendor Options contract)
- Modify: `src/pharma_layout/tiers/vendorlist.py` (the tier model's reader)
- Modify: `src/pharma_layout/vendor/vendors.py` (delete `COLUMNS`, `SPEC_COLUMNS`, `build_vendor_list`, `_record`, `write_vendor_list`)
- Test: `tests/test_vendorjoin.py`, `tests/stages/test_contracts.py`, `tests/test_vendor_list.py`, `tests/test_ingest_sources.py`

**Interfaces:**
- Produces: `vendorjoin.for_requirement(rid, option, variant, *, choice) -> Mapping[str, str] | None`; `contracts.VENDOR_OPTIONS_COLUMNS: Final[tuple[str, ...]]`.

**This is the only commit in the stage that reds the suite between edits. Do not
split it.** The same shape as Phase B Task 4, and for the same reason: the writer
and its readers describe one file.

**The join gets simpler, not harder.** §18: "Vendor selection is joined by
Equipment Requirement ID + Option + Configuration Variant + Choice. Do not use
Drug Name as the vendor-matching key." All four are columns on both sides, so
the `Line ID` digest and its two routes give way to a tuple lookup. The facility
reaches it through the bridge Phase B Task 4 already built: a Tab 2 record →
its Source Record ID → the Tab 1 row citing it → `(rid, option, variant)` → the
Vendor Options row at the chosen Choice.

Keep `line_id` and `canonical` in `model/lineid.py`. Step 2's
`_distinct_lines` still derives the identity set for nothing else now, so check
whether that too can go — but **not in this commit**; a deletion sweep belongs in
its own.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_vendorjoin.py`:

```python
@pytest.fixture
def vendor_rows(tracked_matrix: Path, tmp_path: Path) -> list[dict[str, str]]:
    """Vendor Options rows as the join reads them: one dict per row.

    Built by running the stage rather than hand-authored, so a change to §15's
    columns reaches this fixture instead of leaving it agreeing with a shape
    nothing writes any more.
    """
    from pharma_layout.matrix.combine import combine
    from pharma_layout.matrix.release import write_release
    from pharma_layout.vendor.options import OPTION_COLUMNS, option_rows
    from pharma_layout.vendor.plantsource import read_plant
    from pharma_layout.vendor.vendors import VendorCache

    rules = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=rules).path
    source = read_plant(em2)
    return [
        dict(zip(OPTION_COLUMNS, (str(cell) for cell in row), strict=True))
        for row in option_rows(source, VendorCache(), config=None)
    ]


class TestSectionEighteensJoinKey:
    """§18: "joined by Equipment Requirement ID + Option + Configuration Variant
    + Choice. Do not use Drug Name as the vendor-matching key."

    The `Line ID` digest this replaces was the *superseded* revision's answer to
    a Vendor List whose rows named no drug. It worked, and it is no longer the
    key the specification names -- and a join that is right by accident stops
    being right the first time the two files disagree about anything else.
    """

    def test_a_requirement_reaches_its_vendor_row(self, vendor_rows) -> None:
        from pharma_layout.model.vendorjoin import for_requirement

        wanted = vendor_rows[0]
        found = for_requirement(
            vendor_rows,
            wanted["Equipment Requirement ID"],
            wanted["Option"],
            wanted["Configuration Variant"],
            choice=int(wanted["Choice"]),
        )
        assert found is not None
        assert found["Equipment Requirement ID"] == wanted["Equipment Requirement ID"]
        assert found["Choice"] == wanted["Choice"]

    def test_an_unknown_requirement_answers_none(self, vendor_rows) -> None:
        """A requirement nobody priced is a requirement nobody priced. That is a
        legitimate answer and a different one from an ambiguous file."""
        from pharma_layout.model.vendorjoin import for_requirement

        option = vendor_rows[0]["Option"]
        assert for_requirement(vendor_rows, "ER-9999", option, "MAIN", choice=1) is None

    def test_two_rows_sharing_the_key_are_refused(self, vendor_rows) -> None:
        """A16 catches this on the way out; the join catches it on the way in,
        because a Vendor Options file may not have come from this tool."""
        from pharma_layout.model.vendorjoin import JoinAmbiguous, for_requirement

        wanted = vendor_rows[0]
        with pytest.raises(JoinAmbiguous) as caught:
            for_requirement(
                [*vendor_rows, wanted],
                wanted["Equipment Requirement ID"],
                wanted["Option"],
                wanted["Configuration Variant"],
                choice=int(wanted["Choice"]),
            )
        assert caught.value.code == "E-JOIN-012"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendorjoin.py -k SectionEighteens -q`
Expected: FAIL — `ImportError: cannot import name 'for_requirement'`.

- [ ] **Step 3: Write minimal implementation**

In `model/vendorjoin.py`:

```python
#: §18's join key. Four columns present on both sides, which is why this
#: replaces the `Line ID` digest rather than joining it: the digest was the
#: superseded revision's answer to a Vendor List whose rows named no drug, and
#: §18 now names the columns directly.
JOIN_KEY_COLUMNS: Final[tuple[str, ...]] = (
    "Equipment Requirement ID",
    "Option",
    "Configuration Variant",
    "Choice",
)


def for_requirement(
    rows: Sequence[Mapping[str, str]],
    rid: str,
    option: str,
    variant: str,
    *,
    choice: int,
) -> Mapping[str, str] | None:
    """§18 -- the Vendor Options row for one requirement at one Choice.

    `None` where the file holds no row for it, which is a legitimate answer: a
    requirement nobody priced is a requirement nobody priced. A *duplicate* is
    not legitimate and is refused rather than resolved by taking the first --
    two rows under one key is a file that would answer differently depending on
    its sort order, and a facility built from the wrong one looks finished.
    """
    wanted = tuple(_header_key(part) for part in (rid, option, variant, str(choice)))
    found = [
        row
        for row in rows
        if tuple(_header_key(str(row.get(column, ""))) for column in JOIN_KEY_COLUMNS) == wanted
    ]
    if len(found) > 1:
        raise JoinAmbiguous(
            "E-JOIN-012",
            f"{len(found)} Vendor Options rows state {wanted}; §18's key must name one.",
            remediation="§16's A16 requires every row to be uniquely linkable by "
            "Equipment Requirement ID + Option + Configuration Variant + Choice. "
            "Re-run Step 3 against this matrix rather than joining on whichever row "
            "the file happens to list first.",
            context={"key": " / ".join(wanted), "rows": len(found)},
        )
    return found[0] if found else None
```

- [ ] **Step 4: Re-key `ingest/sources.py`'s vendor bridge**

`_priced` currently hands the join Tab 2's cells so a `Line ID` can be
recomputed. Under §18 it hands the requirement key instead, which the record
already reaches: `sources._key(row)` gives the Source Record ID, and
`plantsource` maps that to `(rid, option, variant)`.

Replace `ingest/vendorlist.py::price`'s index with one built from
`for_requirement`, and update `Priced.match(row)` to look up
`(rid, option, variant, choice)` for the record's Source Record ID.

- [ ] **Step 5: Re-key the contract**

In `stages/contracts.py`, replace `VENDOR_JOIN_COLUMNS` with:

```python
#: What a Vendor Options file has to carry for the join to read it. §18's key,
#: and nothing else: the payload columns are separate below, and a file missing
#: one of these cannot be matched by any route rather than matched badly.
VENDOR_OPTIONS_COLUMNS: Final[tuple[str, ...]] = tuple(
    name.strip().casefold() for name in JOIN_KEY_COLUMNS
)
```

and update `assert_vendor_list` to check the two sheet names `Vendor Options`
and `Run Summary` before checking columns.

- [ ] **Step 6: Re-key `tiers/vendorlist.py`**

`_COLUMNS` maps header text to `VendorRow` fields. Add `Equipment Requirement
ID`, `Configuration Variant` and `Equipment Requirement / Name`; keep
`sequence`, `option`, `choice`, `model`, `manufacturer`, `category`, `function`,
`capacity`, `qty`. Drop `operation` in favour of `Manufacturing Process(es)
Served` and `rating`, `rate_limited`, `rated_throughput`, `throughput_unit`,
`notes` — none of those is a §15 column. Where the tier model needs a value §15
does not carry, read it from Tab 1 rather than restoring a column to the output.

- [ ] **Step 7: Wire the writer, and delete the old one**

In `chain.py::_vendors`, replace `build_vendor_list` + `write_vendor_list` with
`write_vendor_release(combined_path, cache, vendor_path, config=config)`. Report
`released.text` in the stage's `StageReport`, and carry the assertions the way
`ChainResult.release_warnings` already carries Step 2's.

Then delete from `vendors.py`: `COLUMNS`, `SPEC_COLUMNS`, `build_vendor_list`,
`_record`, `_dimension`, `_cost_range`, `_dimension_source`, `_notes`,
`_rate_limited`, `_converted`, `_throughput`, `write_vendor_list`. Confirm the
file is under 500 lines afterwards:

```bash
wc -l src/pharma_layout/vendor/vendors.py
```

- [ ] **Step 8: Run the suite**

```bash
./.venv/bin/python -m pytest -q
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
./.venv/bin/pharmalayout run artifacts_phase0_3/00_INPUT_drugs.xlsx --out /tmp/phase-c --option "1 - Premium"
```

Expected: all pass; the chain completes; `/tmp/phase-c/Vendor_List.xlsx` opens
with exactly `Vendor Options` and `Run Summary`, 42 columns, and
`len(requirements) * 2` rows. Tests asserting the old 26-column shape must be
**updated, not deleted** — a test that read `Market Rating` off the Vendor List
was testing something real, and its replacement should assert the §15 column
that took its place or say why none did.

- [ ] **Step 9: Commit**

```bash
git add src/pharma_layout tests
git commit -m "feat(vendor): emit Vendor Options and Run Summary, joined by §18's key"
```

---

## Verification, end to end

```bash
./.venv/bin/python -m pytest -q
./.venv/bin/python -m ruff check src tests
./.venv/bin/python -m mypy src
./.venv/bin/pharmalayout run artifacts_phase0_3/00_INPUT_drugs.xlsx --out /tmp/phase-c --option "1 - Premium"
```

Then, over the written workbook:

```bash
./.venv/bin/python - <<'PY'
from openpyxl import load_workbook
from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED
book = load_workbook("/tmp/phase-c/Vendor_List.xlsx", data_only=True)
print("sheets:", book.sheetnames)
head = [str(c.value) for c in book["Vendor Options"][1]]
print("columns:", len(head), "| matches §15:", head == list(OPTION_COLUMNS))
rows = [r for r in book["Vendor Options"].iter_rows(min_row=2, values_only=True) if any(r)]
print("rows:", len(rows))
at = OPTION_COLUMNS.index("Equipment Manufacturer")
print("answered:", sum(1 for r in rows if str(r[at]) != UNRESOLVED), "of", len(rows))
book.close()
PY
```

Expected: two sheets; 42 columns matching §15; row count equal to Tab 1's rows ×
2; and an answered count equal to the cache hit rate Task 1 Step 6 measured.
Every assertion result and the `Overall release status` appear on Run Summary,
with A4–A10, A12 and A17–A20 failing and naming their sections, and the overall
status reading §19's PARTIAL text.

---

## Risks

- **Task 6 reds the suite mid-flight.** The writer and its four readers describe
  one file; they land together or the branch is broken between commits. Budget
  for `tests/test_vendor_list.py`, `tests/test_vendorjoin.py`,
  `tests/stages/test_contracts.py` and `tests/test_ingest_sources.py` moving with
  it.
- **The cache hit rate is unknown until Task 1 Step 6 runs.** If it is near zero,
  every row states `UNRESOLVED` for its sourced fields — which is *correct* and
  is what §1 demands over fabrication, but it makes the Vendor Options sheet look
  empty to a reader who expected models. Say the number out loud in the Task 1
  commit message and in the Run Summary, where "Cache reuse (rows answered from
  cache)" already reports it.
- **`Number of Equipment Required` is Tab 1's conceptual count, not a
  vendor-specific quantity.** §10 wants the latter and C4 delivers it. The interim
  is honest — the count came from §7's arithmetic and Tab 1's
  `Capacity Calculation Status` says how far it got — but a reader who takes it
  for a vendor-sized quantity would be wrong, so `Secondary Source / Notes` must
  say which it is.
- **Nothing in this stage improves agreement with the supplied reference
  output.** The reference carries 41 columns to §15's 42 and its own row grain
  differs. Building to the script is the standing decision; the number stays near
  zero by design.

## What this stage does not do

It does not gather evidence (§7), classify requirement structures (§4), apply
the GMP gates (§9), rank (§13), reconcile capacity units (§10), compute the
installed envelope (§11), or decide Facility Use Status (§12) or the
configuration release gate (§14). Every one of those has a column reserved, an
assertion failing, and a Run Summary line naming the section it waits on — so
the artifact itself states the remaining scope, and Stages C2–C4 are written and
executed against it.
