# Phase C Stage 4 — §10's capacity, §11's envelope, §12's status, §14's release gate

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every row states how many machines the plant needs and on what basis, how much floor the installed machine actually occupies, and whether that is solid enough to lay out a room from — so §16's last four assertions (A8 CAPACITY, A9 FACILITY READY, A12 CONFIG RELEASE, A17 NO SILENT NOT_READY) stop failing by name, §15's last twelve `UNRESOLVED` columns state values, and Step 3 is complete at **21 passed, 0 failed**.

**Architecture:** Everything this stage needs is already in the cache. Stage C3's re-fill answered dimensions and clearances for all 56 models, so §11 is a *normalisation* problem, not a research one; and `model.units_required` already returns the `Sizing` §10 needs, which C3 wired into `options._sizing_for` for the capacity gate. The new work is turning three things this repository computes but discards — the sizing, the clearance prose, and the gate report — into the twelve columns and two status ladders §12 and §14 define. No new network access, no new cache fields.

**Tech Stack:** Python 3.12, openpyxl, pytest, ruff, mypy. No new dependencies.

**Spec:** `docs/scripts/step-3-vendor-listing.md`, §10, §11, §12, §14, §16 (A8, A9, A12, A17); and `docs/scripts/step-2-plant-level-combined-matrix.md` §5's `C × Q` rule. Stage C3's plan is `docs/superpowers/plans/2026-08-21-phase-c-stage-3-structure-gates-ranking.md`; the roadmap is `/Users/heytherevibin/.claude/plans/hazy-pondering-fiddle.md`.

---

## Where this sits

| Stage | Sections | State |
|---|---|---|
| C1 | §1, §2, §3, §15, §16 (A1–A3, A11, A13–A16, A21), §17, §18, §19 | **Complete** — `f7886f1`..`db8a841` |
| C2 | §1A, §5 (M1–M3), §6, §7, §8 | **Complete** — `fa21abd`..`6efc5e7` |
| C3 | §4, §9, §13 | **Complete** — `5b21c8b`..`3d8e9a9`, plus `8a0faf0`; 17 passed, 4 failed |
| **C4 (this plan)** | §10, §11, §12, §14, Step 2 §5's `C × Q` | **Complete** — `4e0a91d`..`c384e9c`; Run Summary reports 21 passed, 0 failed |

This is the last stage. It turns the remaining four assertions green and fills
§15's last twelve columns. Expected end state: **21 passed, 0 failed**, and
§19's release text moves from PARTIAL to PASS on a configuration that earns it.

---

## Global Constraints

- Every source file stays under 500 lines (`CLAUDE.md`). **`vendor/options_report.py` is 534 and has been over since before C3.** No task may make it longer; a task that needs to touch it should take the opportunity to split it. `options.py` is 442 and `assertions.py` 418 — both have room, but not much.
- TDD is not optional: the failing test is written and **seen to fail** before the implementation.
- Conventional commits. **Never** add a `Co-Authored-By` trailer.
- `ruff check src tests` and `mypy src` clean before every commit. Do **not** run `ruff format`. `ruff check --fix` for import order is fine.
- **`vendor/vendors.py`, `vendor/options.py` and everything the chain imports reach no network.** Only `vendor/filler.py` does. This stage adds no network access at all: §11's clearances are already cached.
- **`ingest` and `tiers` may not import `vendor` or `matrix`.** `tests/test_static_guards.py::TestArchitecture` enforces it.
- This repo bans the `str(x or y)` idiom; `tests/test_static_guards.py::test_no_str_or_empty_idiom` matches it by AST.
- A new config value needs a `lut.schema.json` entry, a `lut-v2.0.json` value, an `assumptions.json` ledger row, and both `docs/CONFIG.md` and `docs/ASSUMPTIONS.md` regenerated. **§10's headroom threshold and §11's fallback clearance are genuine config values and must go through this**, unlike §13's weights which the spec fixes.
- Error codes taken: `E-MTX` through 034 plus 040; `E-STG` through 011; `E-JOIN` through 014. Grep before claiming one.

---

## Five facts measured before this plan was written

Measured against `/tmp/c3-cache.json` — the Stage C3 re-fill, 28 clusters and 56
models — and `/tmp/c3/Equipment_Matrix_2.xlsx`. Re-measure; do not take on trust.

**1. §11 is a normalisation problem, not a research one.** All 56 models carry a
full `length_m`/`width_m`/`height_m` **and** a `service_clearance` string. Every
one of those strings yields at least one face→metres pair to a simple regex: 46
give three (front/sides/rear), 3 give two, 7 give one (the "1.0 m all sides"
phrasing). Direction words present: `side` 50, `front` 49, `rear` 47, `end` 6,
`overhead`/`above`/`top` 7 between them.

```bash
./.venv/bin/python -c "
import json,re
from collections import Counter
m=[x for e in json.load(open('/tmp/c3-cache.json')).values() for x in e['models']]
p=re.compile(r'\b(front|rear|back|sides?|left|right|ends?)\b[^0-9]{0,40}?([0-9]+(?:\.[0-9]+)?)\s*m\b')
print('models:',len(m),'with clearance:',sum(1 for x in m if x.get('service_clearance')))
print('faces parsed per model:',dict(Counter(len(p.findall(str(x.get('service_clearance','')).casefold())) for x in m)))"
```

**2. No row on this cache can reach VERIFIED_FOR_LAYOUT, and that is correct.**
§12 requires body dimensions "verified from primary manufacturer evidence".
`dimension_source` is `professional estimate` on 50 models and `comparable model`
on 6 — **no manufacturer datasheet anywhere** — and evidence is E5 on 55, E4 on 1,
with **zero E1**. So the achievable ceiling is PROVISIONAL_FOR_LAYOUT.

**This does not block the stage.** §14's FACILITY_INPUT_READY explicitly admits
"conservatively bounded PROVISIONAL_FOR_LAYOUT such that no unresolved fact is
reasonably expected to invalidate conceptual room sizing". So A9 and A12 can pass
on estimates — provided the bound is conservative and *labelled*. A task that
makes VERIFIED_FOR_LAYOUT reachable by relaxing what counts as primary evidence
has broken §12, not implemented it.

**3. §10's unit reconciliation has no failing case in this data.** Over all 180
rows, 174 have a model and **all 174 size cleanly — zero `unit_mismatch`**. The
researcher answered `production_units_per_hour` in the demand's own unit for
every one of the 38 rate-limited models. So `CAPACITY_UNIT_UNRESOLVED` ships as a
rule with no positive case in the tracked register, exactly as
COMPOSITE_MANDATORY did in C3. Do not "fix" the zero by loosening the comparison.

**4. §10 turns on A10's real path, which is currently vacuous.** The computed
sizing wants **2 units on 6 rows** and 1 on the other 168 — but
`options._count` still copies Tab 1's `conceptual_count`, which is `1` on 86
requirements and `TBD-VENDOR-SIZING` on 4. So `Number of Equipment Required` is
Tab 1's figure, A10 counts zero multi-unit rows, and its pass is empty. Task 1
makes the column the computed figure and A10 starts checking something.

**5. Tab 1 and the vendor sizing disagree about four requirements, on purpose.**
Tab 1 carries `capacity_status=UNIT_BASIS_UNRESOLVED` and
`conceptual_count=TBD-VENDOR-SIZING` on 4 of its 90 requirements — Step 2 §5's
"defer vendor-specific sizing rather than fabricating conversions". The vendor
stage now *can* size them, because the cache supplies the model rate Step 2
lacked. That is the deferral being honoured, not a contradiction: §10 is where
the deferred answer arrives. The Run Summary must state both figures so a reader
can see the deferral closing.

---

## The readiness question, settled

§12's three statuses and §14's three release states are the stage's real content,
and the temptation is to derive one from the other by counting. §14 forbids it
outright: the gate "must not be replaced by a simple average of row statuses".

| Reading | Verdict |
|---|---|
| Configuration status = worst row status | **Rejected.** §14's EFFICIENCY RULE: "Do not require every rejected alternate vendor row to reach VERIFIED_FOR_LAYOUT... The configuration release gate is based on equipment that may actually be selected." A rejected Choice 2 must not block the configuration. |
| Configuration status = average of row statuses | **Rejected by name.** §14's own sentence. |
| Configuration status = worst status among **selected/leading** rows, plus the four named blockers | **Taken.** §14 lists what BLOCKED means explicitly — unresolved hard GMP gate, incomplete composite, unresolved critical capacity, unsafely-bounded NOT_READY geometry — and those are checks, not a tally. |

"Selected/leading" is Choice 1 where §13 released one, and nothing where it
released none. That is already computable: C3's `choices_for` knows which
candidates released, and `fit_score` ranks them.

---

## File Structure

| File | Responsibility | Δ |
|---|---|---|
| `vendor/capacity.py` | **new** — §10's basis, margin, quantity, `C × Q` | +170 |
| `vendor/envelope.py` | **new** — §11's clearance parse and installed envelope | +200 |
| `vendor/readiness.py` | **new** — §12's row status and §14's release gate | +180 |
| `vendor/options.py` | fills the twelve columns; `_PENDING` empties | +60 |
| `vendor/gmpchecks.py` | `a8`, `a9`, `a12`, `a17` join `a6`, `a7`, `a10` | +120 |
| `vendor/assertions.py` | four `_deferred` entries retire; `_deferred` itself goes | −20 |
| `vendor/runsummary.py` | `_PENDING` empties; four items become computed | +40 |
| `config/lut-v2.0.json` + schema + ledger | §10's headroom, §11's fallback clearance | +2 values |

`gmpchecks.py` is 189 lines and takes four more assertions — it will land near
420. If it passes 500, split it by section (§9's three, §10–§14's four) rather
than by size.

---

## Task ordering, and why

§10 first, because §12 reads "capacity/quantity is resolved" and §11's envelope
is per *unit* — both need the quantity settled. §11 second, because §12's
"service/installation uncertainties are manufacturer-verified or conservatively
bounded" is a question about the envelope. §12 third. §14 last of the four,
because it reads row statuses. Assertions and Run Summary close the stage, when
there is something real for them to check.

---

### Task 1: §10's capacity basis, margin and quantity

**Files:**
- Create: `src/pharma_layout/vendor/capacity.py`
- Modify: `src/pharma_layout/vendor/options.py` (`_count`, `_PENDING` loses two), `src/pharma_layout/config/packs/lut-v2.0.json`, `lut.schema.json`, `assumptions.json`
- Test: `tests/test_vendor_capacity.py`, `tests/test_vendor_options_sheet.py`

**Interfaces:**
- Produces: `BASES: tuple[str, ...]`, `CapacityReport(basis, margin_pct, units, installed, flags)`, `capacity_report(requirement, model, sizing) -> CapacityReport`, `CAPACITY_UNIT_UNRESOLVED`, `CAPACITY_MARGIN_LOW`.
- Consumes: C3's `options._sizing_for` and `model.Sizing`; nothing from later tasks.
- New config: `limits.capacity_headroom_min` (§10's "practical headroom" floor).

**§10's quantity replaces Tab 1's, and that is the point.** Measured fact 4:
`_count` currently copies `conceptual_count`, so the column reads `1` on 86
requirements and `TBD-VENDOR-SIZING` on 4 — Step 2's figure, computed without a
vendor. The vendor sizing wants **2 units on 6 rows**. §10 says "Calculate Number
of Equipment Required per complete Option/Variant/Choice", and Step 2 §5 defers
to exactly this. Keep Tab 1's figure in the Run Summary so the deferral closing
is visible; do not keep it in the column.

**`C × Q` is Step 2 §5's blocking check and applies here.** "If a per-unit
effective capacity C and conceptual quantity Q are both numerically supported,
Installed Group Capacity = C × Q. No other multiplier is allowed." And: "Never
multiply capacity by number of source records." `installed` on the report is
that product and nothing else.

- [x] **Step 1: Write the failing test**

```python
"""Step 3 §10 -- capacity, quantity and unit reconciliation.

The failure this guards is the fabricated conversion. §10: "Do not convert
incomparable units by guess. If the conversion cannot be proven, flag
CAPACITY_UNIT_UNRESOLVED and do not claim final quantity." A count derived from
dividing vials by kilograms looks exactly like a count that means something.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from pharma_layout.vendor.capacity import (
    CAPACITY_MARGIN_LOW,
    CAPACITY_UNIT_UNRESOLVED,
    capacity_report,
)


class TestTheQuantity:
    def test_a_clean_sizing_states_its_units(self, sterile) -> None:
        found = capacity_report(sterile, _model(), _sizing(units=2))
        assert found.units == 2
        assert CAPACITY_UNIT_UNRESOLVED not in found.flags

    def test_an_unreconciled_unit_basis_claims_no_quantity(self, sterile) -> None:
        """§10: "flag CAPACITY_UNIT_UNRESOLVED and do not claim final quantity"."""
        found = capacity_report(
            sterile, _model(), _sizing(unit_mismatch="kg/h against vials/day")
        )
        assert found.units is None
        assert CAPACITY_UNIT_UNRESOLVED in found.flags

    def test_no_sizing_claims_no_quantity(self, sterile) -> None:
        assert capacity_report(sterile, _model(), None).units is None


class TestInstalledGroupCapacity:
    """Step 2 §5: "Installed Group Capacity = C x Q. No other multiplier is
    allowed." and "Never multiply capacity by number of source records"."""

    def test_it_is_capacity_times_quantity(self, sterile) -> None:
        found = capacity_report(
            sterile, _model(), _sizing(effective_capacity=Decimal(500), units=3)
        )
        assert found.installed == Decimal(1500)

    def test_it_is_absent_when_either_factor_is(self, sterile) -> None:
        """§5: "Do not write an installed-group-capacity statement when C or Q
        is unresolved"."""
        assert capacity_report(sterile, _model(), _sizing(effective_capacity=None)).installed is None
        assert capacity_report(
            sterile, _model(), _sizing(unit_mismatch="kg")
        ).installed is None

    def test_the_source_record_count_is_not_a_multiplier(self, sterile) -> None:
        """Traceability, not arithmetic. A requirement served by six records
        does not need six machines."""
        many = replace(sterile, source_record_ids=tuple(f"SR-{n}" for n in range(6)))
        one = replace(sterile, source_record_ids=("SR-1",))
        sizing = _sizing(effective_capacity=Decimal(500), units=1)
        assert capacity_report(many, _model(), sizing).installed == (
            capacity_report(one, _model(), sizing).installed
        )


class TestTheMargin:
    def test_headroom_is_reported_as_a_percentage(self, sterile) -> None:
        found = capacity_report(
            sterile, _model(), _sizing(demand_per_day=Decimal(1000),
                                       effective_capacity=Decimal(1200), units=1)
        )
        assert found.margin_pct == pytest.approx(20.0, abs=0.01)

    def test_a_marginal_configuration_is_flagged(self, sterile) -> None:
        """§10: "Require practical headroom; flag CAPACITY_MARGIN_LOW for
        marginal configurations"."""
        found = capacity_report(
            sterile, _model(), _sizing(demand_per_day=Decimal(1000),
                                       effective_capacity=Decimal(1010), units=1)
        )
        assert CAPACITY_MARGIN_LOW in found.flags

    def test_ample_headroom_is_not_flagged(self, sterile) -> None:
        found = capacity_report(
            sterile, _model(), _sizing(demand_per_day=Decimal(1000),
                                       effective_capacity=Decimal(1400), units=1)
        )
        assert CAPACITY_MARGIN_LOW not in found.flags

    def test_no_margin_is_claimed_without_a_capacity(self, sterile) -> None:
        assert capacity_report(sterile, _model(), _sizing(effective_capacity=None)).margin_pct is None


class TestTheBasis:
    """§10 names the bases and asks that the one used be recorded."""

    def test_a_rate_limited_machine_states_a_throughput_basis(self, sterile) -> None:
        found = capacity_report(sterile, _model(), _sizing(rate_limited=True))
        assert "hour" in found.basis

    def test_a_non_rate_limited_machine_states_why_it_takes_one(self, sterile) -> None:
        """§8/§10: storage, a QC workflow or a sampling booth takes one unit
        whatever the volume, and the basis has to say so rather than implying
        a rate nobody used."""
        found = capacity_report(sterile, _model(), _sizing(rate_limited=False, units=1))
        assert "not rate-limited" in found.basis.casefold()
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_capacity.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.capacity'`

- [x] **Step 3: Write `capacity.py`**

```python
"""Step 3 §10 -- capacity, quantity and unit reconciliation.

`model.units_required` already does the arithmetic and returns a `Sizing`; this
turns that into §15's two capacity columns and the quantity, and applies the two
rules §10 states as refusals rather than calculations:

* "Do not convert incomparable units by guess. If the conversion cannot be
  proven, flag CAPACITY_UNIT_UNRESOLVED and **do not claim final quantity**."
* "Require practical headroom; flag CAPACITY_MARGIN_LOW for marginal
  configurations."

**Installed Group Capacity is `C x Q` and nothing else.** Step 2 §5 states it as
a blocking check -- "No other multiplier is allowed", and "Never multiply
capacity by number of source records. Source-record count is traceability, not
installed-capacity arithmetic." A requirement served by six Source Record IDs
needs the machines its demand needs, not six of them.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.config.resolved import ResolvedConfig
    from pharma_layout.matrix.plantsource import Requirement
    from pharma_layout.vendor.model import Sizing, VendorModel

__all__ = [
    "CAPACITY_MARGIN_LOW",
    "CAPACITY_UNIT_UNRESOLVED",
    "CapacityReport",
    "capacity_report",
]

#: §10's two flags, verbatim.
CAPACITY_UNIT_UNRESOLVED: Final = "CAPACITY_UNIT_UNRESOLVED"
CAPACITY_MARGIN_LOW: Final = "CAPACITY_MARGIN_LOW"

#: Fallback for §10's "practical headroom" where no config is in scope. The
#: configured value is `limits.capacity_headroom_min`; this is what the rule
#: means when nobody has set one, and it is stated rather than defaulted to zero
#: because zero headroom would flag nothing and read as "every row is fine".
_DEFAULT_HEADROOM: Final = Decimal("0.10")


@dataclass(frozen=True, slots=True)
class CapacityReport:
    """§15's capacity cells, and the flags §10 raises rather than guessing.

    ``units`` is ``None`` rather than a number wherever §10 forbids claiming
    one: a count nobody could derive is not zero and not one, and either would
    be read as a decision somebody made.
    """

    basis: str
    margin_pct: float | None
    units: int | None
    installed: Decimal | None
    flags: tuple[str, ...]


def _headroom(config: ResolvedConfig | None) -> Decimal:
    """§10's practical-headroom floor.

    `ResolvedConfig.raw` raises on an absent key rather than returning `None`,
    which is right: once Step 4 adds `limits.capacity_headroom_min` to the pack,
    a missing key means a broken config and should say so rather than silently
    falling back. The fallback is for the `config is None` caller only.
    """
    if config is None:
        return _DEFAULT_HEADROOM
    return Decimal(str(config.raw("limits.capacity_headroom_min")))


def capacity_report(
    requirement: Requirement,
    model: VendorModel | None,
    sizing: Sizing | None,
    *,
    config: ResolvedConfig | None = None,
) -> CapacityReport:
    """§10's capacity cells for one row.

    ``requirement`` is taken for its demand basis and Source Record IDs -- the
    latter only so this module can be the place that *does not* multiply by
    them, which is Step 2 §5's blocking check and easier to keep true where the
    temptation lives than in a note somewhere else.
    """
    if sizing is None:
        return CapacityReport(
            basis="UNRESOLVED -- no sizing was computed for this row.",
            margin_pct=None,
            units=None,
            installed=None,
            flags=(),
        )
    if sizing.unit_mismatch:
        return CapacityReport(
            basis=(
                f"UNRESOLVED -- rate stated in {sizing.unit_mismatch}, demand counted "
                f"in the plant's own unit; §10 forbids converting by guess."
            ),
            margin_pct=None,
            units=None,
            installed=None,
            flags=(CAPACITY_UNIT_UNRESOLVED,),
        )
    if not sizing.rate_limited:
        return CapacityReport(
            basis=(
                "One unit -- not rate-limited: this equipment handles a sample, a "
                "workflow or a store rather than the full output, so daily volume "
                "does not decide how many the plant buys."
            ),
            margin_pct=None,
            units=sizing.units,
            installed=None,
            flags=(),
        )
    if sizing.effective_capacity is None:
        return CapacityReport(
            basis="UNRESOLVED -- rate-limited but no effective capacity was stated.",
            margin_pct=None,
            units=None,
            installed=None,
            flags=(CAPACITY_UNIT_UNRESOLVED,),
        )
    # Step 2 §5: C x Q, and no other multiplier. `requirement.source_record_ids`
    # is deliberately not in this expression.
    installed = sizing.effective_capacity * Decimal(sizing.units)
    demand = sizing.demand_per_day
    margin = (installed - demand) / demand if demand > 0 else Decimal(0)
    flags = (CAPACITY_MARGIN_LOW,) if margin < _headroom(config) else ()
    return CapacityReport(
        basis=(
            f"units/hour derated to {sizing.effective_capacity} per day per unit x "
            f"{sizing.units} unit(s) = {installed} against aggregate plant demand "
            f"{demand} per day, over {len(requirement.source_record_ids)} Source "
            f"Record ID(s) (traceability, not a multiplier)."
        ),
        margin_pct=float(margin * 100),
        units=sizing.units,
        installed=installed,
        flags=flags,
    )
```

- [x] **Step 4: Add the config value through all five files**

`lut.schema.json` under `limits`:

```json
"capacity_headroom_min": {
  "type": "number", "minimum": 0, "maximum": 1,
  "description": "§10's practical-headroom floor; a configuration under it is flagged CAPACITY_MARGIN_LOW."
}
```

`lut-v2.0.json` under `limits`: `"capacity_headroom_min": 0.10`.

`assumptions.json`, taking the next free id:

```json
{
  "id": "A-0NN",
  "key": "limits.capacity_headroom_min",
  "tag": "ASSUMED",
  "spec_ref": "step-3 §10",
  "rationale": "§10 requires 'practical headroom' and flags CAPACITY_MARGIN_LOW for 'marginal configurations' without naming a threshold. 10% is one shift's derating on a 16-hour day at the 0.80 OEE §6 already assumes -- below it a single unplanned stoppage puts the plant under demand, which is what 'marginal' means operationally."
}
```

Then regenerate `docs/CONFIG.md` and `docs/ASSUMPTIONS.md`, or
`tests/test_assumptions.py` fails.

- [x] **Step 5: Fill §15's two capacity columns and replace `_count`**

Remove `"Capacity Basis"` and `"Capacity Margin (%)"` from `options._PENDING`,
and in `_row`:

```python
            "Capacity Basis": report_c.basis,
            "Capacity Margin (%)": UNRESOLVED if report_c.margin_pct is None
            else round(report_c.margin_pct, 1),
            "Number of Equipment Required": UNRESOLVED if report_c.units is None
            else report_c.units,
```

`_count` is deleted, not left unused — its docstring says "§10's quantity is
C4's. Until then Tab 1's own conceptual count stands", and this is C4.

- [x] **Step 6: Run tests, measure, and commit**

```bash
./.venv/bin/python -m pytest -q && ./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
./.venv/bin/python -c "
from collections import Counter; from pathlib import Path
from openpyxl import load_workbook
from pharma_layout.vendor.options import OPTION_COLUMNS
b=load_workbook('/tmp/c4/Vendor_List.xlsx',data_only=True)
r=[x for x in b['Vendor Options'].iter_rows(min_row=2,values_only=True) if any(x)]
at=OPTION_COLUMNS.index('Number of Equipment Required')
print('quantities:',dict(Counter(str(x[at]) for x in r)))"
```

Expected against the C3 cache: **2 units on 6 rows**, 1 on the rest, and no
`TBD-VENDOR-SIZING` anywhere — Step 2's deferral has been answered. Put the
counts in the commit message.

```bash
git add src/pharma_layout tests docs
git commit -m "feat(vendor): §10's capacity basis, margin and the quantity Step 2 deferred"
```

---

### Task 2: §11's clearances, installed envelope and installation requirement

**Files:**
- Create: `src/pharma_layout/vendor/envelope.py`
- Modify: `src/pharma_layout/vendor/options.py` (`_PENDING` loses eight)
- Test: `tests/test_vendor_envelope.py`

**Interfaces:**
- Produces: `Clearances(front, rear, left, right, determinable)`, `Envelope(length_m, width_m, area_m2, clearances, installation)`, `clearances_of(model) -> Clearances`, `envelope_of(model) -> Envelope | None`.
- Consumes: Task 1's nothing; `VendorModel.service_clearance`, `length_m`, `width_m`.
- New config: `dimensions.default_service_clearance_m` (§11's conservative fallback).

**Measured fact 1 is what makes this a parse rather than a research task.** All
56 models carry a clearance string and every one yields at least one face→metres
pair. The vocabulary is small: `front` 49, `side` 50, `rear` 47, `end` 6, plus 7
mentioning `overhead`/`above`/`top`, and 6 using the "1.0 m all sides" phrasing.

**Three rules from §11 that a naive parser breaks:**

1. *"Normalize these into Front, Rear, Left and Right fields **only when
   direction is determinable** from source/model orientation."* So "1.0 m all
   sides" fills all four; "front 1.5 m, sides 1.0 m, rear 0.8 m" fills all four
   with left = right = sides; a string naming only a single unattributed number
   sets `determinable=False` and the four cells stay `UNRESOLVED`.
2. *"do not flatten it into an inaccurate generic clearance"* — overhead
   withdrawal, door-opening zones, trolley aisles and component-removal space go
   to `Transport / Installation Requirement`, **not** into a horizontal face.
   Seven models mention overhead; putting 1.2 m of overhead into "Front" would
   grow a room by a metre it does not need.
3. *"Installed Layout Envelope L/W equals physical body plus applicable
   **opposing** service/operation zones."* Front + rear on the length, left +
   right on the width. Not four-times-the-largest, and *"Keep one envelope per
   physical unit. Never merge multiple machines into one fictitious block."* —
   so the envelope is per unit and the quantity from Task 1 does not multiply it.

**§11's site-configured case.** "For site-configured systems such as
racking/storage, capture positions/capacity, rack/bay geometry... instead of
inventing a machine footprint." C3's `structure_of` already identifies these (15
requirements). `envelope_of` returns `None` for them and the columns state
`SITE_CONFIGURED` rather than a fabricated block.

- [x] **Step 1: Write the failing test**

```python
"""Step 3 §11 -- the facility-engineering physical envelope.

The failures this guards, in the order they cost floor area:

* **Flattening overhead into a face.** §11: "do not flatten it into an
  inaccurate generic clearance". 1.2 m of agitator withdrawal read as front
  clearance grows every room carrying that vessel by a metre it does not need.
* **Adding all four faces to both dimensions.** §11 says "opposing" zones:
  front+rear on length, left+right on width.
* **Multiplying the envelope by the quantity.** §11: "Keep one envelope per
  physical unit." The room needs two footprints, not one twice as wide.
* **Inventing a footprint for a racking system.** §11 forbids it by name.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from pharma_layout.vendor.envelope import clearances_of, envelope_of


class TestTheClearanceParse:
    def test_front_sides_rear_fills_all_four(self) -> None:
        found = clearances_of(_model(service_clearance="front 1.5 m, sides 1.0 m, rear 0.8 m"))
        assert found.determinable is True
        assert (found.front, found.rear) == (Decimal("1.5"), Decimal("0.8"))
        assert found.left == found.right == Decimal("1.0")

    def test_all_sides_fills_all_four_equally(self) -> None:
        found = clearances_of(_model(service_clearance="1.0 m all sides"))
        assert found.determinable is True
        assert found.front == found.rear == found.left == found.right == Decimal("1.0")

    def test_ends_are_left_and_right(self) -> None:
        found = clearances_of(_model(service_clearance="front 1.2 m, rear 1.0 m, ends 1.0 m"))
        assert found.left == found.right == Decimal("1.0")

    def test_a_parenthetical_reason_does_not_break_the_face(self) -> None:
        """A real string from the cache."""
        found = clearances_of(
            _model(service_clearance="front (manway/valve face) 1.5 m, sides 1.0 m, rear 0.8 m")
        )
        assert found.front == Decimal("1.5")

    def test_an_undirected_number_is_not_determinable(self) -> None:
        """§11: normalize "only when direction is determinable"."""
        found = clearances_of(_model(service_clearance="allow about 1 m somewhere"))
        assert found.determinable is False

    def test_no_clearance_string_is_not_determinable(self) -> None:
        assert clearances_of(_model(service_clearance="")).determinable is False


class TestOverheadIsNotAFace:
    """§11: "overhead withdrawal... preserve that requirement in Transport /
    Installation Requirement... do not flatten it into an inaccurate generic
    clearance"."""

    def test_overhead_does_not_become_a_horizontal_clearance(self) -> None:
        found = clearances_of(
            _model(
                service_clearance="1.0 m all sides, plus 1.2 m overhead for agitator withdrawal"
            )
        )
        assert found.front == Decimal("1.0")
        assert all(v == Decimal("1.0") for v in (found.rear, found.left, found.right))

    def test_it_reaches_the_installation_requirement_instead(self) -> None:
        found = envelope_of(
            _model(
                service_clearance="1.0 m all sides, plus 1.2 m overhead for agitator withdrawal",
                length_m=2.0, width_m=1.0,
            )
        )
        assert found is not None
        assert "overhead" in found.installation.casefold()


class TestTheInstalledEnvelope:
    def test_length_adds_the_opposing_front_and_rear(self) -> None:
        found = envelope_of(
            _model(service_clearance="front 1.5 m, sides 1.0 m, rear 0.5 m",
                   length_m=3.0, width_m=2.0)
        )
        assert found is not None
        assert found.length_m == Decimal("5.0")  # 3.0 + 1.5 + 0.5

    def test_width_adds_the_opposing_left_and_right(self) -> None:
        found = envelope_of(
            _model(service_clearance="front 1.5 m, sides 1.0 m, rear 0.5 m",
                   length_m=3.0, width_m=2.0)
        )
        assert found is not None
        assert found.width_m == Decimal("4.0")  # 2.0 + 1.0 + 1.0

    def test_the_area_is_the_product_of_the_two(self) -> None:
        found = envelope_of(
            _model(service_clearance="1.0 m all sides", length_m=2.0, width_m=1.0)
        )
        assert found is not None
        assert found.area_m2 == Decimal("12.0")  # 4.0 x 3.0

    def test_it_is_one_unit_not_the_whole_quantity(self) -> None:
        """§11: "Keep one envelope per physical unit. Never merge multiple
        machines into one fictitious block." `envelope_of` takes no quantity,
        which is how that stays true."""
        import inspect  # noqa: PLC0415

        assert "units" not in inspect.signature(envelope_of).parameters
        assert "quantity" not in inspect.signature(envelope_of).parameters

    def test_an_undeterminable_clearance_yields_no_envelope(self) -> None:
        """A body plus an unknown zone is not a number, and a room sized from
        the body alone would be too small."""
        assert envelope_of(
            _model(service_clearance="", length_m=2.0, width_m=1.0)
        ) is None

    def test_a_model_with_no_body_yields_no_envelope(self) -> None:
        assert envelope_of(
            _model(service_clearance="1.0 m all sides", length_m=None, width_m=None)
        ) is None
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_envelope.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.envelope'`

- [x] **Step 3: Write `envelope.py`**

```python
"""Step 3 §11 -- the facility-engineering physical envelope.

Every model in the Stage C3 cache states a body and a clearance, so this is a
normalisation rather than a lookup. §11 constrains it in three ways that a
straightforward parser gets wrong:

* **Direction has to be determinable.** "Normalize these into Front, Rear, Left
  and Right fields *only when direction is determinable*". An unattributed
  number is not a clearance for any particular face, and spreading it over four
  is an invention.
* **Overhead is not a face.** "Where manufacturer wording defines... overhead
  withdrawal, preserve that requirement in Transport / Installation Requirement
  and/or structured clearance notes; do not flatten it into an inaccurate
  generic clearance." Vertical space is not floor area.
* **The envelope is per unit and adds opposing zones.** "Installed Layout
  Envelope L/W equals physical body plus applicable opposing service/operation
  zones... Keep one envelope per physical unit. Never merge multiple machines
  into one fictitious block." So length gains front and rear, width gains left
  and right, and quantity is not an argument to this module.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.vendor.model import VendorModel

__all__ = ["Clearances", "Envelope", "clearances_of", "envelope_of"]

#: A face word, then up to a short parenthetical reason, then a figure in
#: metres. The gap is bounded because "front 1.5 m, sides 1.0 m" must not let
#: `front` reach past `sides` to the second number.
_FACE = re.compile(
    r"\b(front|rear|back|sides?|left|right|ends?)\b[^0-9]{0,40}?([0-9]+(?:\.[0-9]+)?)\s*m\b"
)

#: The "1.0 m all sides" phrasing -- a figure that governs every face.
_ALL_SIDES = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*m\b[^.,;]{0,20}\ball (?:sides|round)\b")

#: Vertical and access wording §11 says to preserve rather than flatten.
_INSTALLATION_WORDS: Final[tuple[str, ...]] = (
    "overhead",
    "above",
    "top",
    "withdrawal",
    "removal",
    "door",
    "trolley",
    "aisle",
    "swing",
    "rotation",
    "maneuver",
    "manoeuvre",
    "crane",
    "hoist",
)

#: Which face each word fills. "sides" and "ends" fill two.
_LEFT_RIGHT: Final[frozenset[str]] = frozenset(("side", "sides", "end", "ends"))


@dataclass(frozen=True, slots=True)
class Clearances:
    """§15's four clearance cells, and whether §11 allowed them to be filled."""

    front: Decimal | None
    rear: Decimal | None
    left: Decimal | None
    right: Decimal | None
    determinable: bool


@dataclass(frozen=True, slots=True)
class Envelope:
    """§11's installed footprint, for **one** physical unit."""

    length_m: Decimal
    width_m: Decimal
    area_m2: Decimal
    clearances: Clearances
    installation: str


def _strip_overhead(text: str) -> str:
    """The clause list with any overhead/access clause removed.

    Split on commas and `plus`, because that is how the cache's strings join
    clauses -- "1.0 m all sides, plus 1.2 m overhead for agitator withdrawal".
    Dropping the clause rather than the sentence is what keeps 1.0 m a real
    all-sides figure while 1.2 m never becomes one.
    """
    clauses = re.split(r",|\bplus\b|;", text)
    return ", ".join(
        clause
        for clause in clauses
        if not any(word in clause.casefold() for word in _INSTALLATION_WORDS)
    )


def _installation_note(text: str) -> str:
    """The clauses §11 says to preserve rather than flatten."""
    clauses = re.split(r",|\bplus\b|;", text)
    kept = [
        clause.strip()
        for clause in clauses
        if any(word in clause.casefold() for word in _INSTALLATION_WORDS)
    ]
    return "; ".join(kept)


def clearances_of(model: VendorModel) -> Clearances:
    """§11's four faces, or `determinable=False` where direction is not stated."""
    stated = model.service_clearance.strip()
    if not stated:
        return Clearances(None, None, None, None, determinable=False)
    horizontal = _strip_overhead(stated).casefold()

    everywhere = _ALL_SIDES.search(horizontal)
    faces: dict[str, Decimal] = {}
    if everywhere:
        value = Decimal(everywhere.group(1))
        faces = dict.fromkeys(("front", "rear", "left", "right"), value)
    for word, figure in _FACE.findall(horizontal):
        value = Decimal(figure)
        if word in _LEFT_RIGHT:
            faces["left"] = faces["right"] = value
        elif word == "back":
            faces["rear"] = value
        else:
            faces[word] = value
    if not faces:
        return Clearances(None, None, None, None, determinable=False)
    return Clearances(
        front=faces.get("front"),
        rear=faces.get("rear"),
        left=faces.get("left"),
        right=faces.get("right"),
        determinable=True,
    )


def envelope_of(model: VendorModel) -> Envelope | None:
    """§11's installed envelope for one unit, or ``None`` where it is not derivable.

    ``None`` rather than the bare body: a room sized from a machine with no
    service zone is a room the machine cannot be maintained in, and it is
    smaller than the truth -- which is the one direction §11 forbids erring in.
    """
    found = clearances_of(model)
    if not found.determinable or model.length_m is None or model.width_m is None:
        return None
    sides = (found.front, found.rear, found.left, found.right)
    if any(side is None for side in sides):
        return None
    front, rear, left, right = (side for side in sides if side is not None)
    length = model.length_m + front + rear
    width = model.width_m + left + right
    return Envelope(
        length_m=length,
        width_m=width,
        area_m2=length * width,
        clearances=found,
        installation=_installation_note(model.service_clearance),
    )
```

- [x] **Step 4: Fill §15's eight envelope columns**

Remove all eight from `options._PENDING` — the four `Service Clearance` cells,
the three `Installed Layout Envelope` cells, and `Transport / Installation
Requirement`. In `_row`, with `envelope = envelope_of(model)` where the model
exists:

```python
            "Service Clearance Front (m)": _face(envelope, "front"),
            "Service Clearance Rear (m)": _face(envelope, "rear"),
            "Service Clearance Left (m)": _face(envelope, "left"),
            "Service Clearance Right (m)": _face(envelope, "right"),
            "Installed Layout Envelope L (m)": _metres(envelope, "length_m"),
            "Installed Layout Envelope W (m)": _metres(envelope, "width_m"),
            "Installed Layout Envelope Area per Unit (m2)": _metres(envelope, "area_m2"),
            "Transport / Installation Requirement": _installation(envelope, structure),
```

`_installation` states `SITE_CONFIGURED` for a SITE_CONFIGURED_SYSTEM row rather
than a footprint, which is §11's "instead of inventing a machine footprint".

- [x] **Step 5: Add the fallback clearance through all five config files**

`dimensions.default_service_clearance_m`, value `1.0`, with an
`assumptions.json` row whose rationale cites §11's "a conservative E5
engineering bound may support PROVISIONAL_FOR_LAYOUT only when it demonstrably
bounds conceptual room size and is clearly labelled". Regenerate both docs.

**It is a fallback for the status ladder, not for the columns.** A row with no
determinable clearance still states `UNRESOLVED` in the four cells; the default
is what Task 3 uses to decide whether a conservative bound exists.

- [x] **Step 6: Run tests, measure, and commit**

```bash
./.venv/bin/python -m pytest -q && ./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
```

Expected against the C3 cache: the four clearance columns filled on **at least
46 of 56 models' rows** (measured fact 1: 46 parse three faces, 7 parse one via
"all sides", 3 parse two), the envelope columns filled wherever all four faces
are, and `SITE_CONFIGURED` on the 15 site-configured requirements' rows. Put the
filled counts in the commit message.

```bash
git add src/pharma_layout tests docs
git commit -m "feat(vendor): §11's clearances and installed envelope, with overhead kept out of the floor"
```

---

### Task 3: §12's row-level Facility Use Status

**Files:**
- Create: `src/pharma_layout/vendor/readiness.py`
- Modify: `src/pharma_layout/vendor/options.py` (`_PENDING` loses `Facility Use Status`)
- Test: `tests/test_vendor_readiness.py`

**Interfaces:**
- Produces: `STATUSES: tuple[str, ...]` (§12's three, best first), `status_of(requirement, model, *, report, capacity, envelope, structure) -> tuple[str, str]` returning the status and the reason.
- Consumes: Task 1's `CapacityReport`, Task 2's `Envelope | None`, C3's `GateReport` and `structure_of`.

**Measured fact 2 governs this task.** §12's VERIFIED_FOR_LAYOUT requires
"[e]xact selected manufacturer/model identity and body dimensions... verified
from primary manufacturer evidence". On the C3 cache `dimension_source` is
`professional estimate` on 50 models and `comparable model` on 6, and evidence
is E5/E4 with **no E1 at all**. So **every row will be PROVISIONAL_FOR_LAYOUT or
NOT_READY_FOR_LAYOUT, and none will be VERIFIED.** That is the correct report on
estimated dimensions, and §14 still admits it — the release gate accepts
"conservatively bounded PROVISIONAL_FOR_LAYOUT".

**A task that makes VERIFIED reachable here has broken §12.** The rule is
`dimension_source` naming a manufacturer datasheet *and* `evidence_level` E1.
Both, because §12 asks for identity and dimensions to be verified and the two
fields answer different halves.

**§12's last sentence is a veto, not a factor.** "No row can be
VERIFIED_FOR_LAYOUT while unresolved quantity, missing mandatory composite
component, or unbounded installation/service requirement could enlarge the
room." So the three demotions are checked after the evidence test, and any one
of them alone caps the row.

- [x] **Step 1: Write the failing test**

```python
"""Step 3 §12 -- row-level Facility Use Status.

The failure this guards is the optimistic status. A row marked
VERIFIED_FOR_LAYOUT on an estimated dimension tells the facility stage a room
size is settled when it rests on a professional estimate -- and §12's whole
purpose is that the downstream reader can tell those apart. §12's ladder errs
downward: PROVISIONAL "must not understate likely space".
"""

from __future__ import annotations

from pharma_layout.vendor.readiness import STATUSES, status_of


class TestTheLadder:
    def test_it_is_section_twelves_three_best_first(self) -> None:
        assert STATUSES == (
            "VERIFIED_FOR_LAYOUT",
            "PROVISIONAL_FOR_LAYOUT",
            "NOT_READY_FOR_LAYOUT",
        )


class TestWhatVerifiedRequires:
    def test_a_datasheet_dimension_at_e1_verifies(self, sterile) -> None:
        found, _ = _status(
            sterile,
            _model(dimension_source="manufacturer datasheet", evidence_level="E1"),
        )
        assert found == "VERIFIED_FOR_LAYOUT"

    def test_an_estimated_dimension_does_not(self, sterile) -> None:
        """Measured: every model in the tracked cache is here."""
        found, reason = _status(
            sterile,
            _model(dimension_source="professional estimate", evidence_level="E5"),
        )
        assert found == "PROVISIONAL_FOR_LAYOUT"
        assert "estimate" in reason.casefold()

    def test_a_datasheet_without_e1_evidence_does_not(self, sterile) -> None:
        """§12 asks for identity *and* dimensions verified; the two fields
        answer different halves and one alone is not both."""
        found, _ = _status(
            sterile,
            _model(dimension_source="manufacturer datasheet", evidence_level="E4"),
        )
        assert found == "PROVISIONAL_FOR_LAYOUT"


class TestTheThreeVetoes:
    """§12: "No row can be VERIFIED_FOR_LAYOUT while unresolved quantity,
    missing mandatory composite component, or unbounded installation/service
    requirement could enlarge the room"."""

    def test_an_unresolved_quantity_caps_the_row(self, sterile) -> None:
        found, reason = _status(
            sterile,
            _model(dimension_source="manufacturer datasheet", evidence_level="E1"),
            capacity=_capacity(units=None),
        )
        assert found != "VERIFIED_FOR_LAYOUT"
        assert "quantity" in reason.casefold()

    def test_an_unbounded_envelope_caps_the_row(self, sterile) -> None:
        found, reason = _status(
            sterile,
            _model(dimension_source="manufacturer datasheet", evidence_level="E1"),
            envelope=None,
        )
        assert found != "VERIFIED_FOR_LAYOUT"
        assert "envelope" in reason.casefold() or "clearance" in reason.casefold()

    def test_a_composite_caps_the_row(self, sterile) -> None:
        found, reason = _status(
            sterile,
            _model(dimension_source="manufacturer datasheet", evidence_level="E1"),
            structure="COMPOSITE_MANDATORY",
        )
        assert found != "VERIFIED_FOR_LAYOUT"
        assert "component" in reason.casefold()


class TestWhatIsNotReady:
    def test_an_ungated_candidate_is_not_ready(self, sterile) -> None:
        """§12: "Critical capacity, physical geometry, configuration...
        information is missing/contradictory". A candidate whose GMP gates did
        not release is not a layout input at all."""
        found, _ = _status(sterile, _model(supports_utilities="unknown"))
        assert found == "NOT_READY_FOR_LAYOUT"

    def test_no_candidate_is_not_ready(self, sterile) -> None:
        assert _status(sterile, None)[0] == "NOT_READY_FOR_LAYOUT"

    def test_no_envelope_and_no_quantity_is_not_ready(self, sterile) -> None:
        """Two unresolved facility-defining facts is not a bound, it is a gap.
        PROVISIONAL is "permitted only when a conservative, transparent,
        technically defensible bound makes conceptual facility planning safe"."""
        found, _ = _status(sterile, _model(), envelope=None, capacity=_capacity(units=None))
        assert found == "NOT_READY_FOR_LAYOUT"


class TestTheReasonIsAlwaysStated:
    def test_every_status_carries_why(self, sterile) -> None:
        """A status without a reason is a verdict a reader cannot act on, and
        §12's whole ladder is about what a reader may rely on."""
        for model in (None, _model(), _model(evidence_level="E1")):
            _, reason = _status(sterile, model)
            assert reason.strip()
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_readiness.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.readiness'`

- [x] **Step 3: Write `readiness.py`'s row half**

```python
"""Step 3 §12 and §14 -- row-level Facility Use Status and the release gate.

§12 asks one question of every row: may the facility stage size a room from
this. Three answers, and the ladder errs downward by design -- PROVISIONAL's
bound "must not understate likely space", and NOT_READY "must not silently drive
final room dimensions".

**VERIFIED_FOR_LAYOUT is unreachable on an estimated dimension, and that is the
point.** §12 requires body dimensions "verified from primary manufacturer
evidence". Measured on the Stage C3 cache, `dimension_source` is a professional
estimate on 50 of 56 models and a comparable model on the other 6, with no E1
evidence anywhere -- so every row lands PROVISIONAL or NOT_READY. §14 still
admits the configuration, because it accepts "conservatively bounded
PROVISIONAL_FOR_LAYOUT"; what it does not admit is a row claiming more than it
has.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import Requirement
    from pharma_layout.vendor.capacity import CapacityReport
    from pharma_layout.vendor.envelope import Envelope
    from pharma_layout.vendor.gates import GateReport
    from pharma_layout.vendor.model import VendorModel

__all__ = ["STATUSES", "status_of"]

#: §12's table, best first.
STATUSES: Final[tuple[str, ...]] = (
    "VERIFIED_FOR_LAYOUT",
    "PROVISIONAL_FOR_LAYOUT",
    "NOT_READY_FOR_LAYOUT",
)

#: What `dimension_source` has to say before §12 calls a dimension verified.
_PRIMARY_DIMENSION: Final = "manufacturer datasheet"

#: §7's level at which a fact is about the named model rather than a family or
#: an estimate. §12 wants identity *and* dimensions verified, so both this and
#: `_PRIMARY_DIMENSION` must hold.
_PRIMARY_EVIDENCE: Final = "E1"


def status_of(
    requirement: Requirement,
    model: VendorModel | None,
    *,
    report: GateReport,
    capacity: CapacityReport,
    envelope: Envelope | None,
    structure: str,
) -> tuple[str, str]:
    """§12's status for one row, and the reason it landed there."""
    del requirement  # everything §12 weighs is already in the four findings
    if model is None:
        return STATUSES[2], "No candidate was researched for this cluster."
    if not report.released:
        return STATUSES[2], (
            f"§9 gates did not release this candidate ({report.status}); it is not a "
            "layout input."
        )

    # §12's closing veto, checked before the promotion rather than after: any one
    # of the three "could enlarge the room", so none of them may be outvoted.
    vetoes: list[str] = []
    if capacity.units is None:
        vetoes.append("quantity is unresolved")
    if envelope is None:
        vetoes.append("no bounded installed envelope -- clearance direction is not determinable")
    if structure == "COMPOSITE_MANDATORY":
        vetoes.append("a mandatory composite component is not separately established")

    if len(vetoes) > 1:
        return STATUSES[2], (
            "Two or more facility-defining facts are unresolved: "
            + "; ".join(vetoes)
            + ". §12 permits PROVISIONAL only where a conservative bound makes "
            "conceptual planning safe."
        )
    verified = (
        model.dimension_source.strip().casefold() == _PRIMARY_DIMENSION
        and model.evidence_level == _PRIMARY_EVIDENCE
    )
    if vetoes:
        return STATUSES[1], (
            f"Bounded for conceptual planning, but {vetoes[0]} -- §12 forbids "
            "VERIFIED while it could enlarge the room."
        )
    if not verified:
        return STATUSES[1], (
            f"Dimensions rest on {model.dimension_source or 'no stated basis'} at "
            f"evidence {model.evidence_level}, not primary manufacturer evidence; the "
            "envelope is a conservative bound and is labelled as one."
        )
    return STATUSES[0], "Model identity and body dimensions verified from primary evidence."
```

- [x] **Step 4: Fill §15's Facility Use Status**

Remove **both** `"Facility Use Status"` and `"Status / Flags"` from
`options._PENDING`, which empties it — delete the tuple and the
`dict.fromkeys(_PENDING, UNRESOLVED)` line with it, so every column is set
explicitly and a future gap is a `KeyError` rather than a silent `UNRESOLVED`.

`Status / Flags` becomes the join of everything this row has to declare, in
this order and comma-separated: C3's `ONLY_ONE_VERIFIED_CHOICE`, Task 1's
capacity flags, and Task 3's status reason. §15 makes that column the place
"every unresolved fact is named", and a row with nothing to declare states
`UNRESOLVED` rather than blank — §1's rule, unchanged.

- [x] **Step 5: Run tests, measure, and commit**

```bash
./.venv/bin/python -m pytest -q && ./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
```

Expected against the C3 cache: **zero VERIFIED_FOR_LAYOUT**, the released rows
PROVISIONAL, the rest NOT_READY. A VERIFIED row here means the evidence test was
loosened — fix that rather than accepting the count.

```bash
git add src/pharma_layout tests
git commit -m "feat(vendor): §12's Facility Use Status, which an estimate cannot reach the top of"
```

---

### Task 4: §14's configuration release gate

**Files:**
- Modify: `src/pharma_layout/vendor/readiness.py` (gains the configuration half)
- Test: `tests/test_vendor_readiness.py`

**Interfaces:**
- Produces: `RELEASES: tuple[str, ...]` (§14's three, best first), `release_of(rows) -> dict[tuple[str, str, str], tuple[str, str]]` keyed by §18's requirement configuration.
- Consumes: Task 3's `STATUSES` as they reached the sheet.

**§14 forbids the obvious implementation by name.** "This gate is mandatory and
**must not be replaced by a simple average of row statuses**." And its EFFICIENCY
RULE: "Do not require every rejected alternate vendor row to reach
VERIFIED_FOR_LAYOUT... The configuration release gate is based on equipment that
**may actually be selected**."

So the gate reads **the leading row only** — Choice 1 — and applies §14's four
named BLOCKED conditions as checks rather than as a tally. A Choice 2 that is
NOT_READY is not a finding about the configuration; it is a rejected alternate.

- [x] **Step 1: Write the failing test**

```python
class TestSectionFourteenIsNotATally:
    """§14: "must not be replaced by a simple average of row statuses"."""

    def test_a_not_ready_alternate_does_not_block_the_configuration(self) -> None:
        """§14's EFFICIENCY RULE: the gate is "based on equipment that may
        actually be selected". Choice 2 is not selected."""
        found = release_of([
            _row(choice=1, status="PROVISIONAL_FOR_LAYOUT"),
            _row(choice=2, status="NOT_READY_FOR_LAYOUT"),
        ])
        assert _only(found)[0] == "CONCEPTUAL_ONLY"

    def test_a_not_ready_leading_row_blocks(self) -> None:
        found = release_of([
            _row(choice=1, status="NOT_READY_FOR_LAYOUT"),
            _row(choice=2, status="VERIFIED_FOR_LAYOUT"),
        ])
        assert _only(found)[0] == "BLOCKED"


class TestTheThreeReleases:
    def test_a_verified_leading_row_is_ready(self) -> None:
        found = release_of([_row(choice=1, status="VERIFIED_FOR_LAYOUT")])
        assert _only(found)[0] == "FACILITY_INPUT_READY"

    def test_a_bounded_provisional_leading_row_is_conceptual_only(self) -> None:
        """§14: CONCEPTUAL_ONLY covers "one or more selected rows remain
        PROVISIONAL_FOR_LAYOUT... requiring vendor confirmation before final
        room freeze". This is where the tracked cache lands."""
        found = release_of([_row(choice=1, status="PROVISIONAL_FOR_LAYOUT")])
        assert _only(found)[0] == "CONCEPTUAL_ONLY"

    def test_an_unresolved_hard_gate_blocks_even_when_provisional(self) -> None:
        """§14: CONCEPTUAL_ONLY requires "No selected row may have an unresolved
        hard GMP gate"."""
        found = release_of([
            _row(choice=1, status="PROVISIONAL_FOR_LAYOUT", fit="HARD_GATE_UNRESOLVED"),
        ])
        assert _only(found)[0] == "BLOCKED"

    def test_a_configuration_with_no_row_blocks(self) -> None:
        assert release_of([])== {}


class TestTheReasonNamesTheBlocker:
    def test_it_says_which_condition_fired(self) -> None:
        found = release_of([_row(choice=1, status="NOT_READY_FOR_LAYOUT")])
        assert "NOT_READY" in _only(found)[1]
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_readiness.py -k Fourteen -q`
Expected: FAIL — `ImportError: cannot import name 'release_of'`

- [x] **Step 3: Add the configuration half to `readiness.py`**

```python
#: §14's table, best first.
RELEASES: Final[tuple[str, ...]] = (
    "FACILITY_INPUT_READY",
    "CONCEPTUAL_ONLY",
    "BLOCKED",
)

#: The Choice §14 calls "selected/leading". §13 ranks Choice 1 highest, and a
#: requirement that released only one states that one -- so the leading row is
#: always Choice 1 where a row exists at all.
_LEADING: Final = 1


def release_of(
    rows: Sequence[Sequence[object]],
) -> dict[tuple[str, str, str], tuple[str, str]]:
    """§14's release status per requirement configuration, and why.

    Reads **only the leading row**. §14's EFFICIENCY RULE is explicit that the
    gate "is based on equipment that may actually be selected", and its opening
    forbids the alternative directly: the gate "must not be replaced by a simple
    average of row statuses". A NOT_READY Choice 2 is a rejected alternate, not a
    finding about the plant.
    """
    leading: dict[tuple[str, str, str], Sequence[object]] = {}
    for row in rows:
        if int(str(row[_at("Choice")])) == _LEADING:
            leading[_row_key(row)] = row
    found: dict[tuple[str, str, str], tuple[str, str]] = {}
    for key, row in leading.items():
        status = str(row[_at("Facility Use Status")])
        fit = str(row[_at("Technical Fit Score")])
        if not fit.isdigit():
            found[key] = (RELEASES[2], f"Leading row has an unresolved hard GMP gate ({fit}).")
        elif status == STATUSES[2]:
            found[key] = (RELEASES[2], "Leading row is NOT_READY_FOR_LAYOUT and cannot be bounded.")
        elif status == STATUSES[1]:
            found[key] = (
                RELEASES[1],
                "Leading row is a labelled conservative bound; vendor confirmation is "
                "required before final room freeze.",
            )
        else:
            found[key] = (RELEASES[0], "Leading row is verified for layout.")
    return found
```

- [x] **Step 4: Run tests and commit**

```bash
./.venv/bin/python -m pytest -q && ./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
git add src/pharma_layout tests
git commit -m "fix(vendor): §14's gate reads the leading row, not an average of statuses"
```

---

### Task 5: Turn A8, A9, A12 and A17 real, and close the Run Summary

**Files:**
- Modify: `src/pharma_layout/vendor/gmpchecks.py`, `src/pharma_layout/vendor/assertions.py`, `src/pharma_layout/vendor/runsummary.py`
- Test: `tests/test_vendor_assertions.py`, `tests/test_vendor_runsummary.py`

**Interfaces:**
- `gmpchecks.a8`, `a9`, `a12`, `a17` join `a6`, `a7`, `a10`.
- `assertions._deferred` is **deleted** — nothing defers any more. `assertions._CHECKS` names twenty-one real checks.
- `runsummary._PENDING` empties and is deleted with its `built.extend` line.

**A17 is the one that is not a restatement.** "No NOT_READY_FOR_LAYOUT
selected/leading row is permitted to drive a FACILITY_INPUT_READY
configuration." Task 4's `release_of` makes that structurally impossible — a
NOT_READY leading row returns BLOCKED — so A17 is checking that the
implementation of §14 did not drift from §14, over the sheet as written. That is
worth checking precisely *because* it should never fire.

**A9's second half is a research obligation, not a status check.** §12: "Class A
leading candidates should not remain NOT_READY merely because one source lacks
dimensions; perform targeted approval-free source deepening first." This stage
performs no research, so A9 checks the reportable half: that no Class A leading
row is NOT_READY *for a reason a deepening pass would have fixed* — i.e. missing
dimensions alone — and names those rows so the operator can run a `--search`
re-fill. §8's `budget_of` already identifies Class A (51 of 90 requirements).

- [x] **Step 1: Write the failing test**

```python
class TestA8:
    def test_a_row_claiming_quantity_on_an_unreconciled_basis_fails(self) -> None:
        """§16 A8: "unit reconciliation is traceable; unresolved units are
        flagged rather than guessed"."""
        rows = [_row(quantity="3", flags="CAPACITY_UNIT_UNRESOLVED")]
        passed, detail = a8(_source(), rows)
        assert passed is False
        assert "CAPACITY_UNIT_UNRESOLVED" in detail

    def test_a_flagged_row_claiming_no_quantity_passes(self) -> None:
        rows = [_row(quantity=UNRESOLVED, flags="CAPACITY_UNIT_UNRESOLVED")]
        assert a8(_source(), rows)[0] is True

    def test_a_row_with_a_quantity_and_no_basis_fails(self) -> None:
        """A8: "Vendor quantity is based on aggregate plant requirement" -- a
        number with no stated basis is not traceable to one."""
        passed, _ = a8(_source(), [_row(quantity="2", basis=UNRESOLVED)])
        assert passed is False


class TestA9:
    def test_a_class_a_row_not_ready_only_for_dimensions_is_named(self) -> None:
        """§12 asks for targeted deepening before NOT_READY is accepted on a
        Class A leader. This stage cannot research, so it reports."""
        passed, detail = a9(_source(), [_row(status="NOT_READY_FOR_LAYOUT", flags="no bounded installed envelope")])
        assert passed is False
        assert "deepening" in detail.casefold()

    def test_provisional_class_a_rows_pass(self) -> None:
        assert a9(_source(), [_row(status="PROVISIONAL_FOR_LAYOUT")])[0] is True


class TestA12:
    def test_every_configuration_receives_a_release_status(self) -> None:
        """A12: "Every potential downstream plant configuration receives
        FACILITY_INPUT_READY, CONCEPTUAL_ONLY or BLOCKED according to
        Section 14"."""
        passed, detail = a12(_source(), _rows_for_every_requirement())
        assert passed is True, detail

    def test_a_configuration_with_no_leading_row_fails(self) -> None:
        passed, detail = a12(_source(), [_row(choice=2)])
        assert passed is False
        assert "no leading row" in detail.casefold()


class TestA17:
    def test_a_not_ready_leader_driving_ready_fails(self) -> None:
        """The invariant §14 makes structurally impossible -- checked over the
        sheet, because that is where a drift between §14 and its implementation
        would show."""
        rows = [_row(choice=1, status="NOT_READY_FOR_LAYOUT", release="FACILITY_INPUT_READY")]
        passed, detail = a17(_source(), rows)
        assert passed is False
        assert "NOT_READY" in detail

    def test_the_real_sheet_satisfies_it(self, built) -> None:
        assert a17(*built)[0] is True


class TestNothingDefersAnyMore:
    def test_the_deferred_helper_is_gone(self) -> None:
        """§21's regression lock is satisfied by twenty-one real checks, not by
        a table with placeholders in it."""
        import pharma_layout.vendor.assertions as module  # noqa: PLC0415

        assert not hasattr(module, "_deferred")

    def test_all_twenty_one_are_real(self, built) -> None:
        found = check_all(*built)
        assert len(found) == 21
        assert not any("Awaiting" in a.detail for a in found)


class TestTheRunSummaryHasNoPendingItems:
    def test_pending_is_gone(self) -> None:
        import pharma_layout.vendor.runsummary as module  # noqa: PLC0415

        assert not hasattr(module, "_PENDING")

    def test_no_item_says_pending(self, built) -> None:
        source, rows = built
        assert not any("pending" in str(r[0]) for r in summary_rows(source, rows))
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_assertions.py -k "A8 or A9 or A12 or A17 or Defers" -q`
Expected: FAIL — `ImportError: cannot import name 'a8'`

- [x] **Step 3: Write the four assertions in `gmpchecks.py`**

```python
def a8(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A8 CAPACITY -- quantity rests on aggregate demand; unresolved units flagged.

    Two ways to fail, and they are opposites: a row that claims a quantity its
    basis cannot support, and a row that states a basis but no quantity while
    flagging nothing. §10 permits withholding the number -- it does not permit
    withholding the reason.
    """
    del source
    for row in rows:
        quantity = str(row[_at("Number of Equipment Required")])
        flags = str(row[_at("Status / Flags")])
        basis = str(row[_at("Capacity Basis")])
        if quantity.isdigit() and CAPACITY_UNIT_UNRESOLVED in flags:
            return False, (
                f"{_row_key(row)} claims {quantity} unit(s) while flagging "
                f"{CAPACITY_UNIT_UNRESOLVED}; §10 forbids claiming a quantity on an "
                "unreconciled basis."
            )
        if quantity.isdigit() and basis == UNRESOLVED:
            return False, f"{_row_key(row)} states a quantity with no capacity basis."
    return True, f"{len(rows)} row(s) state a traceable quantity or an explicit flag."


def a9(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A9 FACILITY READY -- §12's ladder, and Class A leaders get deepening first.

    §12: "Class A leading candidates should not remain NOT_READY merely because
    one source lacks dimensions; perform targeted approval-free source deepening
    first." This stage performs no research, so the check is reportable rather
    than remedial: a Class A leading row that is NOT_READY *only* for want of
    dimensions is a row a `--search` re-fill would rescue, and it is named.
    """
    budgets = {r.key: budget_of(r) for r in source.requirements}
    stranded = [
        row
        for row in rows
        if str(row[_at("Choice")]) == "1"
        and budgets.get(_row_key(row)) == "A"
        and str(row[_at("Facility Use Status")]) == "NOT_READY_FOR_LAYOUT"
        and "envelope" in str(row[_at("Status / Flags")]).casefold()
    ]
    if stranded:
        return False, (
            f"{len(stranded)} Class A leading row(s) are NOT_READY only for want of "
            f"dimensions, e.g. {_row_key(stranded[0])}; §12 requires targeted "
            "approval-free source deepening before that is accepted. Re-run the vendor "
            "stage with --fill --search."
        )
    return True, "no Class A leading row is NOT_READY for want of dimensions alone."


def a12(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A12 CONFIG RELEASE -- every configuration receives one of §14's three."""
    released = release_of(rows)
    wanted = {r.key for r in source.requirements}
    missing = sorted(wanted - set(released))
    if missing:
        return False, (
            f"{len(missing)} configuration(s) have no leading row and so no release "
            f"status, the first being {missing[0]}."
        )
    counted = Counter(status for status, _ in released.values())
    return True, ", ".join(f"{status} {counted[status]}" for status in RELEASES if counted[status])


def a17(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A17 NO SILENT NOT_READY -- a NOT_READY leader cannot drive a READY config.

    §14 makes this structurally impossible, so the check exists to catch the
    implementation drifting from the section rather than to catch a plant. It
    reads the sheet, which is where such a drift would surface.
    """
    del source
    released = release_of(rows)
    for row in rows:
        if str(row[_at("Choice")]) != "1":
            continue
        status = str(row[_at("Facility Use Status")])
        stated, _ = released.get(_row_key(row), ("", ""))
        if status == "NOT_READY_FOR_LAYOUT" and stated == RELEASES[0]:
            return False, (
                f"{_row_key(row)} is NOT_READY_FOR_LAYOUT and drives a "
                f"{RELEASES[0]} configuration."
            )
    return True, "no NOT_READY leading row drives a released configuration."
```

Replace the four `_deferred` entries in `assertions._CHECKS`, then **delete
`_deferred` itself** and the `UNRESOLVED` import if it becomes unused.

- [x] **Step 4: Compute the Run Summary's last four items**

Delete `runsummary._PENDING` and its `built.extend` line, and compute:

```python
        ["Capacity-unit unresolved cases", sum(1 for row in rows if _flagged(row, CAPACITY_UNIT_UNRESOLVED))],
        ["Provisional rows", _statuses(rows)["PROVISIONAL_FOR_LAYOUT"]],
        ["Not-ready rows", _statuses(rows)["NOT_READY_FOR_LAYOUT"]],
        ["Facility Input Release Status", _releases(rows)],
```

where `_releases` renders §14's tally per status — `CONCEPTUAL_ONLY 27,
BLOCKED 3` — rather than one word, because a plant has many configurations and
a single status would be a claim about the worst of them stated as a fact about
all.

Also add Tab 1's own figure beside the computed quantity, per measured fact 5:

```python
        ["Requirements Step 2 deferred to vendor sizing", _deferred_count(source)],
```

- [x] **Step 5: Run the suite and the chain**

```bash
./.venv/bin/python -m pytest -q > /tmp/c4.log 2>&1; echo "EXIT=$?"; grep -cE "^FAILED" /tmp/c4.log
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
mkdir -p /tmp/c4 && cp artifacts_phase0_3/04_PHASE3_vendor_cache.clustered.json /tmp/c4/vendor_cache.json
./.venv/bin/pharmalayout run artifacts_phase0_3/00_INPUT_drugs.xlsx --out /tmp/c4 --option "1 - Premium"
```

Expected: all pass; the chain completes; the Run Summary reports **21 passed,
0 failed** where C3 reported 17 and 4.

**A9 may legitimately fail on the current cache**, and if it does the detail
line names how many Class A leaders lack dimensions and says to re-run with
`--search`. That is a true report about the evidence, not a defect — but it
means the stage lands at 20/1 rather than 21/0 until a search re-fill runs.
**Do not weaken A9 to reach 21.** Record which it was in the commit message.

- [x] **Step 6: Commit**

```bash
git add src/pharma_layout tests
git commit -m "feat(vendor): check A8, A9, A12 and A17; nothing defers any more"
```

---

## Verification, end to end

```bash
./.venv/bin/python -m pytest -q
./.venv/bin/python -m ruff check src tests
./.venv/bin/python -m mypy src
./.venv/bin/pharmalayout run artifacts_phase0_3/00_INPUT_drugs.xlsx --out /tmp/c4 --option "1 - Premium"
```

Then over the written workbook:

```bash
./.venv/bin/python - <<'PY'
from collections import Counter
from openpyxl import load_workbook
from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED
book = load_workbook("/tmp/c4/Vendor_List.xlsx", data_only=True)
rows = [r for r in book["Vendor Options"].iter_rows(min_row=2, values_only=True) if any(r)]
unfilled = [c for c in OPTION_COLUMNS
            if all(str(r[OPTION_COLUMNS.index(c)]) == UNRESOLVED for r in rows)]
print(f"rows: {len(rows)}")
print("columns still wholly UNRESOLVED:", unfilled or "none")
at = OPTION_COLUMNS.index("Facility Use Status")
print("Facility Use Status:", dict(Counter(str(r[at]) for r in rows)))
summary = {str(r[0]): str(r[1]) for r in book["Run Summary"].iter_rows(values_only=True) if r and r[0]}
print("assertions:", summary.get("Assertion results"))
print("release   :", summary.get("Facility Input Release Status"))
print("pending items:", [k for k in summary if "pending" in k] or "none")
book.close()
PY
```

Expected: **no column wholly `UNRESOLVED`** except where a genuine per-row gap
explains it, **no Run Summary item saying "pending"**, `Facility Use Status`
split between PROVISIONAL and NOT_READY with **zero VERIFIED** (measured fact
2), and assertions at **21 passed, 0 failed** — or 20/1 with A9 naming the
deepening it wants.

---

## Risks

- **Task 1 changes a number the whole chain reads.** `Number of Equipment
  Required` goes from Tab 1's conceptual count to §10's computed one, and six
  rows go from 1 to 2. The facility generator sizes rooms from this. Budget for
  `tests/test_matrix_plant.py`, `tests/test_vendor_list.py` and the facility
  tests moving with it, and check the room count before and after — a plant
  that suddenly needs six more machines needs six more footprints, which is
  correct but is a visible change in the drawing.
- **§11's parser meets prose, and prose varies.** The 56 strings in the tracked
  cache are consistent because one model wrote them all in one session. A cache
  filled another day, or by the API route, will phrase them differently.
  `clearances_of` must return `determinable=False` rather than a wrong number
  when it does not recognise a shape, and the test for that
  (`test_an_undirected_number_is_not_determinable`) is the load-bearing one.
- **Nothing on this cache reaches VERIFIED_FOR_LAYOUT** (measured fact 2). Every
  §12 and §14 promotion path above PROVISIONAL is covered by unit tests only.
  Their fixtures must state a manufacturer datasheet and E1 explicitly rather
  than being built from the tracked cache, or the top of both ladders ships
  untested.
- **A9 may fail honestly and the temptation is to soften it.** It names Class A
  leaders that a `--search` re-fill would rescue. Weakening it to reach 21/0
  would be the release claiming a control it does not have — the same failure
  §21's regression lock exists to prevent.
- **`gmpchecks.py` takes four more assertions** on top of 189 lines and will
  land near 420. If it passes 500, split §9's three from §10–§14's four rather
  than trimming the reasons — the detail lines are what make a red diagnosable
  from the Run Summary alone.

## What this stage does not do

It performs no research. §12's "targeted approval-free facility-deepening" for
Class A leaders is an operator action (`vendors --fill --search`), and A9
reports where it is wanted rather than doing it. It also does not revisit §13's
weights, §9's gates or §4's structures — those are C3's and are complete.

After this stage Step 3 is fully implemented against the committed script, and
the remaining gap to the supplied reference outputs is the one the roadmap
records as a spec-amendment question, not an implementation one.
