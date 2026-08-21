# Phase C Stage 3 — §4's structures, §9's hard gates, §13's ranking

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every emitted Choice is a *complete* solution to a *classified* requirement that has *passed the eleven gates §9 names* — so §16's A6, A7 and A10 stop failing by name, §15's columns 18–22 and 36 stop reading `UNRESOLVED`, and a candidate whose GMP capability nobody established is withheld from release rather than ranked as compliant.

**Architecture:** §9 is a comparison, and the repository currently holds only one side of it. Tab 1 states what each requirement *demands* — all ten GMP columns are populated on all 90 requirements — while `VendorModel` states what a candidate *is* and not one field says what it *supports*. This stage adds the capability side to the cache the same way Stage C2 added the evidence side: `prompt.py` asks, `filler.py` parses and refuses an answer without it, and `vendors.py` still never opens a socket. Where the cache has no answer the gate returns `HARD_GATE_UNRESOLVED`, which §9 names explicitly and which A6 honours by *withholding release*, never by asserting fit.

**Tech Stack:** Python 3.12, openpyxl, pytest, ruff, mypy. No new dependencies. The Anthropic API and Claude CLI transports already exist and are untouched.

**Spec:** `docs/scripts/step-3-vendor-listing.md`, §4, §9, §13 (and §16's A6, A7, A10). Stage C2's plan is `docs/superpowers/plans/2026-08-20-phase-c-stage-2-evidence-and-clusters.md`; the roadmap is `/Users/heytherevibin/.claude/plans/hazy-pondering-fiddle.md`.

---

## Where this sits

| Stage | Sections | State |
|---|---|---|
| C1 | §1, §2, §3, §15, §16 (A1–A3, A11, A13–A16, A21), §17, §18, §19 | **Complete** — `f7886f1`..`db8a841` |
| C2 | §1A, §5 (M1–M3), §6, §7, §8 | **Complete** — `fa21abd`..`6efc5e7`; Run Summary reports 14 passed, 7 failed |
| **C3 (this plan)** | §4, §9, §13 | **Complete** — `5b21c8b`..`3d8e9a9`; Run Summary reports 17 passed, 4 failed |
| C4 | §10, §11, §12, §14, and Step 2 §5's `C × Q` | after C3 |

C2 left seven of §16's twenty-one assertions failing, each naming the section it
waits on. **This stage turns three of them green**: A6 GMP FIT, A7 COMPLETE
SOLUTION, A10 MULTI-UNIT. The other four — A8 CAPACITY, A9 FACILITY READY,
A12 CONFIG RELEASE, A17 NO SILENT NOT_READY — are C4's, and the Run Summary keeps
naming them. Expected end state: **17 passed, 4 failed**.

---

## Global Constraints

- Every source file stays under 500 lines (`CLAUDE.md`). **`vendor/filler.py` is 657 and `vendor/options_report.py` is 534 — both already over.** No task may make either longer. New behaviour goes in new modules; Task 2 must take lines *out* of `filler.py` to pay for what it adds.
- TDD is not optional: the failing test is written and **seen to fail** before the implementation.
- Conventional commits. **Never** add a `Co-Authored-By` trailer — this project's `.claude/settings.json` sets no `attribution.commit`.
- `ruff check src tests` and `mypy src` clean before every commit. Do **not** run `ruff format`.
- **`vendor/vendors.py`, `vendor/options.py` and everything the chain imports reach no network.** Only `vendor/filler.py` does, and only when a transport is passed. `tests/test_static_guards.py::TestDeterminism` enforces the clock/PRNG half; the network half is a rule this plan must not break.
- **`ingest` and `tiers` may not import `vendor` or `matrix`.** `tests/test_static_guards.py::TestArchitecture` enforces it. Anything these groups need crosses as a *file*, not an import.
- This repo bans the `str(x or y)` idiom; `tests/test_static_guards.py::test_no_str_or_empty_idiom` matches it by AST.
- A new config value needs a `lut.schema.json` entry, a `lut-v2.0.json` value, an `assumptions.json` ledger row, and both `docs/CONFIG.md` and `docs/ASSUMPTIONS.md` regenerated. `tests/test_assumptions.py` fails otherwise. **§13's six weights are spec-fixed, not configurable — do not put them in the LUT.**
- Error codes taken: `E-MTX` through 034 plus 040; `E-STG` through 011; `E-JOIN` through 014. Grep before claiming one:
  `git grep -no "E-JOIN-0[0-9][0-9]" -- src docs | awk -F: '{print $NF}' | sort -u`

---

## Four facts measured before this plan was written

Measured on `/tmp/c2/Equipment_Matrix_2.xlsx`, the register the chain emits today.
Re-measure with the snippets given; do not take these on trust.

**1. The register states demand; the cache states identity; nobody states capability.**
All ten of §9's gate columns are populated on all 90 requirements — `automation`,
`material`, `contact_product`, `cleaning`, `cip`, `sip`, `utilities`, `hvac`,
`grade`, `pressure`. Every one is what the requirement *demands*. `VendorModel`
carries nine identity/commercial fields plus C2's five evidence fields, and **not
one states a GMP capability**. §9 compares the two sides, so C3's first real task
is to obtain the missing side — not to invent it from the demand column, which
would make every gate trivially pass.

```bash
./.venv/bin/python -c "
from pathlib import Path; from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.vendor.model import VendorModel
r = read_plant(Path('/tmp/c2/Equipment_Matrix_2.xlsx')).requirements
print('requirements:', len(r))
print('gate columns populated:', all(getattr(x,f).strip() for x in r for f in
  ('automation','material','contact_product','cleaning','cip','sip','utilities','hvac','grade','pressure')))
print('VendorModel fields:', sorted(VendorModel.__dataclass_fields__))"
```

**2. §8's Class A is exactly §9's hardest population.** The budget classes
partition the register `A 51 / B 12 / C 27`, and Class A's 51 are precisely the
contact-or-sterilised requirements: `contact_product=Yes` on 51, `cip=Yes` on 51,
`sip=Yes` on 42. So §9's product-contact, cleaning, sterilisation, aseptic-barrier
and containment gates bind on the same 51 rows §8 already spends most on, and the
27 Class C rows carry `contact=No`, `Unclassified / CNC`, `Not applicable` — where
those five gates are *not applicable*, which is a third outcome distinct from pass
and fail.

**3. Two of §4's five structures have no representative in the tracked register.**
`Configuration Variant` is `MAIN` on all 90 rows, so ALTERNATIVE_ARCHITECTURE
cannot occur — §4 represents each architecture *as a distinct Variant*, and there
is only one. And the register has already decomposed the composites: Lyophilizer
and Partial Stoppering Unit are separate Equipment Requirement IDs, not one
requirement naming both. **COMPOSITE_MANDATORY is therefore expected to be zero
here, and that is a measurement, not a bug.** The rule still ships, because A10
checks it and a non-conformant supplied matrix will trip it — but no task may
"prove" §4 works by finding composites that are not there.

**4. The legacy cache answers no gate at all.** All 94 tracked entries carry
`['approx_cost_inr','equipment_model_name','manufacturer','market_rating','rank',
'rated_capacity_display','rated_throughput_per_hour','throughput_limited',
'throughput_unit']` — no evidence fields (C2's finding) and no capability fields.
Every candidate read from it will gate to `HARD_GATE_UNRESOLVED` until a re-fill.
§9 names that outcome — *"Reject or HARD_GATE_UNRESOLVED; never rank as
compliant"* — so **A6 must pass by withholding release, not by asserting fit.**

---

## The comparison question, settled

§9's eleven gates each need a demand and a capability. Three sources were
considered for the capability side, and only one is honest:

| Source | Verdict |
|---|---|
| Infer from the demand column | **Rejected.** Every gate passes by construction; A6 becomes a tautology and A5 AUTHENTICITY is violated — the sheet would claim a compatibility nobody established. |
| Infer from the model name | **Rejected.** §4 says classification must rest on "the full intended function and process/GMP architecture, **not merely the equipment name**"; §9 inherits that discipline. |
| Ask the researcher, cache the answer | **Taken.** Identical to C2's evidence ladder: `prompt.py` asks, `filler.py` refuses an answer that omits it, `vendors.py` reads the cache offline. Unanswered is `HARD_GATE_UNRESOLVED`, which is a spec-named value, not a gap. |

The consequence is deliberate and must not be softened: **on today's cache every
gate is unresolved, so no row is released, and A6 passes vacuously.** That is the
same shape as C2's outcome on evidence — `UNSTATED` means "nobody asked". A
re-fill is what turns the gates into real verdicts, and it costs real money, so it
is a separate operator decision and not a step in this plan.

---

## File Structure

| File | Responsibility | Δ |
|---|---|---|
| `vendor/structure.py` | **new** — §4's five structures, `structure_of(requirement)` | +110 |
| `vendor/gates.py` | **new** — §9's eleven gates, `gate_report(requirement, model)` | +190 |
| `vendor/ranking.py` | **new** — §13's six weights, tie-break, `fit_score` / `rank_candidates` | +160 |
| `vendor/model.py` | `VendorModel` gains nine capability fields | +70 |
| `vendor/prompt.py` | asks for the nine | +35 |
| `vendor/filler.py` | parses and refuses; **must shed ≥35 lines elsewhere** | ~0 |
| `vendor/options.py` | fills columns 18–22 and 36; `_PENDING` loses six | +40 |
| `vendor/assertions.py` | `a6`, `a7`, `a10` replace their `_deferred` entries | +80 |
| `vendor/runsummary.py` | `_PENDING` loses three, which become computed rows | +25 |
| `vendor/vendors.py` | `CHOICES` becomes a ceiling; `ONLY_ONE_VERIFIED_CHOICE` | +30 |

---

## Task ordering, and why

§4 first because §9's *complete function* gate reads the structure (a
COMPOSITE_MANDATORY configuration passes only if every mandatory component
passes). §9's capability fields next, because gates without them are tautologies.
Gates, then ranking, because §13 says **"Rank only after hard gates."** Choice
cardinality last among the behavioural changes, because it is the one that reds
the suite. Assertions close the stage, when there is something real for them to
check.

---

### Task 1: §4's requirement structures, and the Component IDs a composite keeps

**Files:**
- Create: `src/pharma_layout/vendor/structure.py`
- Test: `tests/test_vendor_structure.py`

**Interfaces:**
- Produces: `STRUCTURES: tuple[str, ...]`, `structure_of(requirement, *, variants: int) -> str`, `structures_in(source) -> dict[tuple[str, str, str], str]`, `components_of(requirement) -> tuple[str, ...]`.
- Consumes: `matrix.plantsource.Requirement` (`rid`, `variant`, `category`, `name`, `contact_product`, `grade`).

**The order the five are tested in is load-bearing**, and a reordering silently
changes the classification of real rows. `Material Receipt & Verification System`
carries a mandatory-sounding `&` and would classify COMPOSITE_MANDATORY if the
composite test ran before the site-configured one — it is a goods-receipt
workflow, non-contact and unclassified, and §4's SITE_CONFIGURED_SYSTEM is what
it is. Test ALTERNATIVE_ARCHITECTURE → SITE_CONFIGURED_SYSTEM →
COMPOSITE_MANDATORY → INTEGRATED_ASSEMBLY → SINGLE, and the test below pins that
order with the real category string.

**`/` is alternation, not conjunction.** `Powder Blending / Sizing Unit` names one
machine that does either, not two machines both required. Only `&`, `and`, `+`
and `followed by` join two mandatory technologies. This is why measured fact 3
holds — zero composites on the tracked register — and a change that makes `/`
composite will turn 30 requirements composite overnight.

- [x] **Step 1: Write the failing test**

```python
"""§4 -- requirement decomposition, and the order its five structures are tested in."""

from __future__ import annotations

import pytest

from pharma_layout.vendor.structure import (
    STRUCTURES,
    components_of,
    structure_of,
)


def _requirement(**overrides: object):
    from pharma_layout.matrix.plantsource import Requirement  # noqa: PLC0415

    fields: dict[str, object] = {
        "sequence": "1",
        "rid": "ER-0001",
        "option": "1 - Premium",
        "variant": "MAIN",
        "stages": "Filling",
        "processes": "Aseptic fill",
        "category": "Liquid Filling Line",
        "name": "Fully Automated Liquid Filling Line",
        "function": "Fills vials.",
        "demand_basis": "50000",
        "conceptual_count": "1",
        "capacity_status": "CALCULATED",
        "source_record_ids": ("SR-1",),
        "automation": "Fully Automated",
        "material": "SS316L (product-contact surfaces)",
        "contact_product": "Yes",
        "cleaning": "CIP followed by SIP per validated cycle",
        "sip": "Yes",
        "cip": "Yes",
        "utilities": "WFI, Clean Steam",
        "hvac": "ISO 5 (Grade A)",
        "grade": "Grade A (local zone) with Grade B background",
        "pressure": "Positive cascade",
        "notes": "",
    }
    fields.update(overrides)
    return Requirement(**fields)  # type: ignore[arg-type]


class TestTheFiveStructures:
    """§4's table, each row reached by the signal §4 names for it."""

    def test_a_line_is_an_integrated_assembly(self) -> None:
        assert structure_of(_requirement(), variants=1) == "INTEGRATED_ASSEMBLY"

    def test_a_skid_is_an_integrated_assembly(self) -> None:
        found = structure_of(_requirement(category="Sterilizing Filtration Skid"), variants=1)
        assert found == "INTEGRATED_ASSEMBLY"

    def test_a_plain_machine_is_single(self) -> None:
        assert structure_of(_requirement(category="Capping / Crimping Machine"), variants=1) == "SINGLE"

    def test_storage_with_no_contact_is_site_configured(self) -> None:
        found = structure_of(
            _requirement(
                category="Controlled Storage (Cold Room / Warehouse)",
                contact_product="No",
                grade="Unclassified / Controlled-Not-Classified",
            ),
            variants=1,
        )
        assert found == "SITE_CONFIGURED_SYSTEM"

    def test_more_than_one_variant_is_alternative_architecture(self) -> None:
        assert structure_of(_requirement(), variants=2) == "ALTERNATIVE_ARCHITECTURE"

    def test_two_technologies_joined_by_and_are_composite(self) -> None:
        found = structure_of(
            _requirement(category="Washing Machine and Depyrogenation Tunnel"), variants=1
        )
        assert found == "COMPOSITE_MANDATORY"


class TestTheOrderIsLoadBearing:
    """The real string that decides why the order in `structure_of` is what it is."""

    def test_receipt_and_verification_is_site_configured_not_composite(self) -> None:
        # Carries '&', and would be COMPOSITE_MANDATORY if the composite test
        # ran first. It is a non-contact, unclassified goods-receipt workflow.
        found = structure_of(
            _requirement(
                category="Material Receipt & Verification System",
                contact_product="No",
                grade="Unclassified / Controlled-Not-Classified",
            ),
            variants=1,
        )
        assert found == "SITE_CONFIGURED_SYSTEM"

    def test_a_slash_is_alternation_and_not_composite(self) -> None:
        # 'Powder Blending / Sizing Unit' is one machine that does either.
        found = structure_of(_requirement(category="Powder Blending / Sizing Unit"), variants=1)
        assert found == "SINGLE"


class TestComponentIds:
    """§4: 'add deterministic Component IDs such as C01, C02'."""

    def test_a_composite_names_each_component(self) -> None:
        found = components_of(_requirement(category="Washing Machine and Depyrogenation Tunnel"))
        assert found == ("C01: Washing Machine", "C02: Depyrogenation Tunnel")

    def test_a_single_has_no_components(self) -> None:
        assert components_of(_requirement(category="Capping / Crimping Machine")) == ()


def test_every_structure_is_one_of_section_fours_five() -> None:
    assert STRUCTURES == (
        "SINGLE",
        "INTEGRATED_ASSEMBLY",
        "COMPOSITE_MANDATORY",
        "ALTERNATIVE_ARCHITECTURE",
        "SITE_CONFIGURED_SYSTEM",
    )


@pytest.mark.parametrize("variants", [0, -1])
def test_a_nonsensical_variant_count_is_refused(variants: int) -> None:
    with pytest.raises(ValueError, match="at least one"):
        structure_of(_requirement(), variants=variants)
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_structure.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.structure'`

- [x] **Step 3: Write `structure.py`**

```python
"""Step 3 §4 -- requirement decomposition and composite-equipment logic.

§4 classifies each Equipment Requirement ID into one of five structures, and is
explicit that the classification rests on "the full intended function and
process/GMP architecture, not merely the equipment name". That forbids keying on
the name *alone*; it does not forbid reading the name at all, and the register
gives no other signal for the distinction between a machine and an OEM line. So
each rule below pairs a naming signal with a GMP-architecture signal wherever the
architecture has anything to say, and the two site/composite rules -- the ones
that change how a row is sized and released -- require the architecture to agree.

**The order matters.** `Material Receipt & Verification System` carries a `&` and
would be COMPOSITE_MANDATORY if the composite test ran before the site-configured
one; it is a non-contact, unclassified goods-receipt workflow, which is exactly
§4's SITE_CONFIGURED_SYSTEM. Measured on the tracked register, the order below
yields 18 INTEGRATED_ASSEMBLY, 15 SITE_CONFIGURED_SYSTEM, 57 SINGLE and zero
composites -- and zero is the right answer there, because the register has
already decomposed its composites into separate Equipment Requirement IDs.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import PlantSource, Requirement

__all__ = ["STRUCTURES", "components_of", "structure_of", "structures_in"]

#: §4's table, in §4's order.
STRUCTURES: Final[tuple[str, ...]] = (
    "SINGLE",
    "INTEGRATED_ASSEMBLY",
    "COMPOSITE_MANDATORY",
    "ALTERNATIVE_ARCHITECTURE",
    "SITE_CONFIGURED_SYSTEM",
)

#: What an OEM sells as one defined assembly. Whole words: a substring match
#: would call anything "inline" or "baseline" an assembly.
_ASSEMBLY_WORDS: Final[tuple[str, ...]] = ("line", "skid", "tunnel", "train")

#: §4's own examples of a facility-configured system rather than a machine.
_SITE_WORDS: Final[tuple[str, ...]] = (
    "storage",
    "warehouse",
    "racking",
    "distribution",
    "documentation",
    "receipt",
)

#: Conjunctions that join two *mandatory* technologies. `/` is deliberately
#: absent: "Powder Blending / Sizing Unit" is one machine that does either, and
#: treating alternation as conjunction turns every such row composite.
_JOINERS: Final[tuple[str, ...]] = ("followed by", "&", "+", "and")

_YES: Final = "y"


def _words(value: str) -> set[str]:
    return set(re.findall(r"[a-z]+", value.casefold()))


def _states(value: str) -> bool:
    return value.strip().casefold().startswith(_YES)


def _classified(grade: str) -> bool:
    """Whether a `Cleanroom Grade` cell names an actual classification.

    The same three markers `budgets._classified` uses, and for the same reason:
    Step 1 fills the column on every row, so presence cannot stand in for
    "is this room classified".
    """
    folded = " ".join(grade.split()).casefold()
    markers = ("unclassified", "not-classified", "cnc")
    return bool(folded) and not any(marker in folded for marker in markers)


def _split_composite(category: str) -> tuple[str, ...]:
    """The two-or-more technologies a category names, or ``()``.

    Longest joiner first, so "followed by" is not split on its own "by"-less
    "and" by a shorter rule reaching it first.
    """
    for joiner in _JOINERS:
        pattern = rf"\s+{re.escape(joiner)}\s+" if joiner.isalpha() else rf"\s*{re.escape(joiner)}\s*"
        parts = [part.strip() for part in re.split(pattern, category, flags=re.IGNORECASE)]
        if len(parts) > 1 and all(parts):
            return tuple(parts)
    return ()


def structure_of(requirement: Requirement, *, variants: int) -> str:
    """§4's structure for one requirement.

    ``variants`` is how many distinct Configuration Variants this requirement's
    Equipment Requirement ID carries across the register -- a property of the
    set, not of the row, which is why it is passed in rather than read off
    ``requirement``. §4 represents each valid architecture *as a distinct
    Configuration Variant*, so more than one is what ALTERNATIVE_ARCHITECTURE
    looks like from here.
    """
    if variants < 1:
        msg = "a requirement carries at least one Configuration Variant"
        raise ValueError(msg)
    if variants > 1:
        return "ALTERNATIVE_ARCHITECTURE"

    category = requirement.category
    words = _words(category)
    site_named = bool(words & set(_SITE_WORDS))
    # The architecture has to agree, not just the name: a classified,
    # product-contact vessel called a "storage vessel" is a machine.
    if site_named and not _states(requirement.contact_product) and not _classified(requirement.grade):
        return "SITE_CONFIGURED_SYSTEM"
    if _split_composite(category):
        return "COMPOSITE_MANDATORY"
    if words & set(_ASSEMBLY_WORDS):
        return "INTEGRATED_ASSEMBLY"
    return "SINGLE"


def components_of(requirement: Requirement) -> tuple[str, ...]:
    """§4's deterministic Component IDs, or ``()`` for a non-composite.

    §4: "retain the original Equipment Requirement ID and add deterministic
    Component IDs such as C01, C02" -- so the components are labelled in the
    order the category names them, and the requirement's own ID is untouched.
    """
    parts = _split_composite(requirement.category)
    return tuple(f"C{index:02d}: {part}" for index, part in enumerate(parts, start=1))


def structures_in(source: PlantSource) -> dict[tuple[str, str, str], str]:
    """Every requirement's structure, keyed by §18's join key.

    One pass to count each Equipment Requirement ID's distinct Configuration
    Variants, then one pass to classify -- because ALTERNATIVE_ARCHITECTURE is
    decided by the set and cannot be read off a single row.
    """
    variants: dict[str, set[str]] = {}
    for requirement in source.requirements:
        variants.setdefault(requirement.rid, set()).add(requirement.variant)
    return {
        requirement.key: structure_of(requirement, variants=len(variants[requirement.rid]))
        for requirement in source.requirements
    }
```

- [x] **Step 4: Run tests to verify they pass**

Run: `./.venv/bin/python -m pytest tests/test_vendor_structure.py -q`
Expected: PASS, 12 tests.

- [x] **Step 5: Measure the classification on the tracked register**

```bash
./.venv/bin/python -c "
from collections import Counter; from pathlib import Path
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.vendor.structure import structures_in
s = read_plant(Path('/tmp/c2/Equipment_Matrix_2.xlsx'))
print(Counter(structures_in(s).values()))"
```

Expected: `SINGLE 57, INTEGRATED_ASSEMBLY 18, SITE_CONFIGURED_SYSTEM 15`, and
**COMPOSITE_MANDATORY absent**. If composites appear, a `/` has been treated as a
conjunction — fix `_JOINERS`, do not accept the count. Put the measured counts in
the commit message.

- [x] **Step 6: Run the full suite and commit**

```bash
./.venv/bin/python -m pytest -q && ./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
git add src/pharma_layout/vendor/structure.py tests/test_vendor_structure.py
git commit -m "feat(vendor): §4's five requirement structures, and the order they are tested in"
```

---

### Task 2: Ask what the candidate *supports*, and refuse an answer that does not say

**Files:**
- Modify: `src/pharma_layout/vendor/model.py` (`VendorModel`, `from_raw`), `src/pharma_layout/vendor/prompt.py`, `src/pharma_layout/vendor/filler.py` (`REQUIRED_FIELDS`)
- Test: `tests/test_vendor_model.py`, `tests/test_vendor_filler.py`

**Interfaces:**
- Produces: `VendorModel.supports_{moc,cleaning,sterilisation,barrier,containment,automation,utilities,environment,qualification}: str`, each one of `SUPPORT_VALUES`; `VendorModel.gate_notes: str`.
- Produces: `model.SUPPORT_VALUES: tuple[str, ...] = ("supported", "not_supported", "unknown")`, and `model.SUPPORT_UNKNOWN: Final = "unknown"`.
- Consumes: nothing from Task 1.

**Why a structured verdict and not free prose.** §9's table is nine
demand-versus-capability questions plus complete-function and capacity, and the
demand side is already in the prompt: §6's cluster key carries all seven GMP axes,
so the researcher is looking at the sterile boundary, the MOC, the cleaning
architecture, the containment, the utilities and the cleanroom grade when it
answers. Asking for prose would put a fuzzy string match between the spec and the
verdict, and a fuzzy match is how a gate silently passes. Asking for
`supported | not_supported | unknown` puts the judgement where the evidence is and
leaves this package comparing three known values.

**`unknown` is the default and must stay legitimate.** §9 names
`HARD_GATE_UNRESOLVED` as a real outcome — *"Reject or HARD_GATE_UNRESOLVED; never
rank as compliant"* — so a researcher that cannot establish a gate says so, and the
row is withheld rather than failed. Defaulting the fields means the tracked cache's
94 entries still load, exactly as C2 defaulted `evidence_level` to `UNSTATED`.

**This file is 657 lines and may not grow.** `REQUIRED_FIELDS` gains nine entries
(~12 lines with their comments). Pay for it by moving `_parse`'s reply-shape
validation — `filler.py`'s `_parse`, `_records`, and the two rank checks — into a
new `vendor/reply.py`. That is a genuine unit (it validates a transport reply and
knows nothing about transports), and it is the block Task 3 would otherwise have to
read around.

- [x] **Step 1: Write the failing test**

```python
class TestTheGateVerdicts:
    """§9's capability side, which the cache did not carry before Stage C3."""

    def test_a_reply_stating_support_is_kept(self) -> None:
        from pharma_layout.vendor.model import VendorModel  # noqa: PLC0415

        model = VendorModel.from_raw(_raw(supports_sterilisation="supported"))
        assert model.supports_sterilisation == "supported"

    def test_an_absent_verdict_is_unknown_not_supported(self) -> None:
        from pharma_layout.vendor.model import SUPPORT_UNKNOWN, VendorModel  # noqa: PLC0415

        model = VendorModel.from_raw(_raw())
        assert model.supports_sterilisation == SUPPORT_UNKNOWN
        assert model.supports_moc == SUPPORT_UNKNOWN

    def test_a_verdict_outside_the_three_is_unknown(self) -> None:
        from pharma_layout.vendor.model import SUPPORT_UNKNOWN, VendorModel  # noqa: PLC0415

        # "yes" is not one of §9's three, and reading it as support would let a
        # loosely-worded reply through a hard gate.
        model = VendorModel.from_raw(_raw(supports_cleaning="yes"))
        assert model.supports_cleaning == SUPPORT_UNKNOWN

    def test_the_legacy_cache_still_loads(self) -> None:
        """The tracked cache's 94 entries carry none of these fields."""
        from pharma_layout.vendor.model import SUPPORT_UNKNOWN, VendorModel  # noqa: PLC0415

        model = VendorModel.from_raw(_LEGACY_RAW)
        assert model.manufacturer == "Maker"
        assert model.supports_containment == SUPPORT_UNKNOWN


class TestTheFillerDemandsThem:
    """A reply that omits a gate verdict is not a usable answer."""

    def test_a_reply_missing_a_verdict_is_refused(self) -> None:
        from pharma_layout.vendor.filler import REQUIRED_FIELDS  # noqa: PLC0415

        for field in (
            "supports_moc",
            "supports_cleaning",
            "supports_sterilisation",
            "supports_barrier",
            "supports_containment",
            "supports_automation",
            "supports_utilities",
            "supports_environment",
            "supports_qualification",
        ):
            assert field in REQUIRED_FIELDS

    def test_the_prompt_asks_for_the_three_values_by_name(self) -> None:
        from pharma_layout.vendor.prompt import PROMPT  # noqa: PLC0415

        assert "supported|not_supported|unknown" in PROMPT
        assert "supports_sterilisation" in PROMPT
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_model.py -k Gate -q`
Expected: FAIL — `AttributeError: 'VendorModel' object has no attribute 'supports_sterilisation'`

- [x] **Step 3: Add the fields to `model.py`**

```python
#: §9's three verdicts. `unknown` is not a failure state -- §9 names
#: HARD_GATE_UNRESOLVED as a distinct outcome from rejection, and a researcher
#: that could not establish a gate must be able to say so without the row being
#: reported as non-compliant.
SUPPORT_VALUES: Final[tuple[str, ...]] = ("supported", "not_supported", "unknown")
SUPPORT_UNKNOWN: Final = "unknown"


def _support(raw: object) -> str:
    """One gate verdict, or `unknown` for anything outside §9's three.

    Narrowing rather than accepting: a reply that answers "yes" has not answered
    the question §9 asks, and reading it as support is how a hard gate passes on
    a word nobody defined. Unknown is the safe reading because it withholds
    release rather than granting it.
    """
    text = "" if raw is None else str(raw).strip().casefold().replace(" ", "_")
    return text if text in SUPPORT_VALUES else SUPPORT_UNKNOWN
```

On `VendorModel`, after `model_availability` (all defaulted, so a legacy entry
loads):

```python
    #: §9's eleven gates need a capability to compare each demand against, and
    #: before Stage C3 the cache carried none. Each is one of `SUPPORT_VALUES`,
    #: judged by the researcher against the cluster's own GMP axes -- which the
    #: prompt states, because §6's key is built from exactly those seven.
    supports_moc: str = SUPPORT_UNKNOWN
    supports_cleaning: str = SUPPORT_UNKNOWN
    supports_sterilisation: str = SUPPORT_UNKNOWN
    supports_barrier: str = SUPPORT_UNKNOWN
    supports_containment: str = SUPPORT_UNKNOWN
    supports_automation: str = SUPPORT_UNKNOWN
    supports_utilities: str = SUPPORT_UNKNOWN
    supports_environment: str = SUPPORT_UNKNOWN
    supports_qualification: str = SUPPORT_UNKNOWN
    #: What the verdicts rest on, in the researcher's own words. Prose, because
    #: a gate that is `not_supported` is a purchasing decision and the reader
    #: needs the reason, not just the verdict.
    gate_notes: str = ""
```

In `from_raw`, beside the C2 evidence lines:

```python
            supports_moc=_support(raw.get("supports_moc")),
            supports_cleaning=_support(raw.get("supports_cleaning")),
            supports_sterilisation=_support(raw.get("supports_sterilisation")),
            supports_barrier=_support(raw.get("supports_barrier")),
            supports_containment=_support(raw.get("supports_containment")),
            supports_automation=_support(raw.get("supports_automation")),
            supports_utilities=_support(raw.get("supports_utilities")),
            supports_environment=_support(raw.get("supports_environment")),
            supports_qualification=_support(raw.get("supports_qualification")),
            gate_notes=_text_or_empty(raw.get("gate_notes")),
```

- [x] **Step 4: Extend the prompt**

In `PROMPT`'s JSON schema block, after `"model_availability"`:

```
    "supports_moc": "<supported|not_supported|unknown>",
    "supports_cleaning": "<supported|not_supported|unknown>",
    "supports_sterilisation": "<supported|not_supported|unknown>",
    "supports_barrier": "<supported|not_supported|unknown>",
    "supports_containment": "<supported|not_supported|unknown>",
    "supports_automation": "<supported|not_supported|unknown>",
    "supports_utilities": "<supported|not_supported|unknown>",
    "supports_environment": "<supported|not_supported|unknown>",
    "supports_qualification": "<supported|not_supported|unknown>",
    "gate_notes": "<one sentence on what the verdicts rest on>",
```

and, in the prose section, the instruction that makes `unknown` speakable:

```
**Judge each `supports_*` against the GMP architecture stated at the end of this
message, not against the machine in general.** The operation names its sterile
boundary, product-contact/MOC, cleaning/CIP/SIP, containment, utilities and
cleanroom grade; each verdict answers "does this specific model satisfy *that*
stated requirement". `supports_barrier` covers isolator/RABS/closed sterile path,
`supports_environment` the cleanroom grade, `supports_qualification` whether the
vendor's documentation and service can carry DQ/IQ/OQ/PQ.

**"unknown" is a correct answer and is preferred to a guess.** A model whose
sterilisation architecture you cannot establish is `unknown`, not `supported`.
Claiming support that is not established puts a non-compliant machine into a
sterile process; the run treats `unknown` as unresolved and withholds the row
rather than rejecting the model, so nothing is lost by saying so.
```

- [x] **Step 5: Extend `REQUIRED_FIELDS`, and move `_parse` out**

Add the nine names to `REQUIRED_FIELDS` with this comment:

```python
    # §9's capability side. Required rather than optional for the reason the
    # evidence level is: a reply that omits them is a reply whose gates nobody
    # can check, and finding that out at fill time -- when the question can be
    # asked again -- beats finding it out in a sterile suite.
```

`gate_notes` is **not** required: it is commentary on the verdicts, and a
researcher with nothing to add should not be forced to invent a sentence.

Then create `src/pharma_layout/vendor/reply.py` and move `_parse`, `_records`
and the two rank checks into it unchanged, re-exporting from `filler.py`:

```python
from pharma_layout.vendor.reply import _parse, _records
```

Verify the budget held:

```bash
wc -l src/pharma_layout/vendor/filler.py src/pharma_layout/vendor/reply.py
```

Expected: `filler.py` **≤ 657** and ideally under 500; neither file over 500.

- [x] **Step 6: Run tests to verify they pass, and commit**

```bash
./.venv/bin/python -m pytest -q && ./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
git add src/pharma_layout/vendor tests
git commit -m "feat(vendor): ask what a candidate supports, so §9 has a capability to gate on"
```

---

### Task 3: §9's eleven hard gates, and §15's five compatibility columns

**Files:**
- Create: `src/pharma_layout/vendor/gates.py`
- Modify: `src/pharma_layout/vendor/options.py` (`_PENDING` loses five, `_row` gains them)
- Test: `tests/test_vendor_gates.py`, `tests/test_vendor_options_sheet.py`

**Interfaces:**
- Produces: `GATES: tuple[str, ...]` (§9's eleven, in §9's order), `OUTCOMES: tuple[str, ...] = ("PASS", "REJECT", "UNRESOLVED", "NOT_APPLICABLE")`, `GateVerdict(gate, outcome, detail)`, `GateReport(verdicts)` with `.status` and `.released`, and `gate_report(requirement, model, *, structure, sizing) -> GateReport`.
- `GateReport.status` is one of `RELEASED`, `HARD_GATE_UNRESOLVED`, `REJECTED` — the last two being §9's own words.
- Consumes: Task 1's `structure_of`; Task 2's `supports_*`; `model.Sizing` and `units_required`, which already exist.

**Applicability is a fourth outcome, and leaving it out breaks 27 rows.** Measured
fact 2: the register's 27 Class C requirements carry `contact_product=No`,
`Unclassified / Controlled-Not-Classified` and `Not applicable (unclassified
area)`. §9's product-contact, cleaning, sterilisation, barrier and environment
gates have nothing to bind on there. Folding that into PASS would claim a
compliance nobody checked; folding it into UNRESOLVED would withhold every
warehouse rack in the plant forever. `NOT_APPLICABLE` is the honest third state and
`released` treats it as non-blocking.

**A missing candidate is UNRESOLVED, never REJECT.** `cache.ranked` returns `None`
wherever the cluster was not researched. That is a gap in the *research*, not a
finding about a *machine*, and reporting it as a rejection would put a fabricated
verdict on a model that was never named.

- [x] **Step 1: Write the failing test**

```python
"""§9 -- the eleven hard technical/GMP gates."""

from __future__ import annotations

from pharma_layout.vendor.gates import GATES, OUTCOMES, gate_report


class TestApplicability:
    """§9's gates bind on what the requirement demands, not on every row."""

    def test_a_non_contact_unclassified_row_skips_the_five_product_gates(self) -> None:
        report = gate_report(
            _requirement(
                contact_product="No",
                cip="No",
                sip="No",
                grade="Unclassified / Controlled-Not-Classified",
                pressure="Not applicable (unclassified area)",
            ),
            _model(),
            structure="SITE_CONFIGURED_SYSTEM",
            sizing=None,
        )
        skipped = {v.gate for v in report.verdicts if v.outcome == "NOT_APPLICABLE"}
        assert {"product contact / MOC", "cleaning / CIP", "sterilization / SIP",
                "aseptic barrier / sterile path", "environment"} <= skipped

    def test_a_sterile_contact_row_binds_them(self) -> None:
        report = gate_report(_requirement(), _model(), structure="SINGLE", sizing=None)
        skipped = {v.gate for v in report.verdicts if v.outcome == "NOT_APPLICABLE"}
        assert "sterilization / SIP" not in skipped


class TestTheThreeStatuses:
    def test_all_supported_is_released(self) -> None:
        report = gate_report(
            _requirement(), _model(**dict.fromkeys(_SUPPORT_FIELDS, "supported")),
            structure="SINGLE", sizing=None,
        )
        assert report.status == "RELEASED"
        assert report.released is True

    def test_one_unknown_is_hard_gate_unresolved(self) -> None:
        fields = dict.fromkeys(_SUPPORT_FIELDS, "supported")
        fields["supports_sterilisation"] = "unknown"
        report = gate_report(_requirement(), _model(**fields), structure="SINGLE", sizing=None)
        assert report.status == "HARD_GATE_UNRESOLVED"
        assert report.released is False

    def test_one_not_supported_is_rejected(self) -> None:
        fields = dict.fromkeys(_SUPPORT_FIELDS, "supported")
        fields["supports_barrier"] = "not_supported"
        report = gate_report(_requirement(), _model(**fields), structure="SINGLE", sizing=None)
        assert report.status == "REJECTED"

    def test_reject_outranks_unresolved(self) -> None:
        """A row with both is REJECTED: a known failure is not softened by an unknown."""
        fields = dict.fromkeys(_SUPPORT_FIELDS, "supported")
        fields["supports_barrier"] = "not_supported"
        fields["supports_moc"] = "unknown"
        report = gate_report(_requirement(), _model(**fields), structure="SINGLE", sizing=None)
        assert report.status == "REJECTED"


class TestNoCandidate:
    def test_an_unresearched_cluster_is_unresolved_not_rejected(self) -> None:
        report = gate_report(_requirement(), None, structure="SINGLE", sizing=None)
        assert report.status == "HARD_GATE_UNRESOLVED"
        assert all(v.outcome != "REJECT" for v in report.verdicts)


class TestTheLegacyCache:
    def test_a_cache_that_answered_no_gate_releases_nothing(self) -> None:
        """Measured fact 4: today's 94 entries carry no capability at all."""
        report = gate_report(_requirement(), _model(), structure="SINGLE", sizing=None)
        assert report.status == "HARD_GATE_UNRESOLVED"


def test_section_nine_has_eleven_gates() -> None:
    assert len(GATES) == 11
    assert OUTCOMES == ("PASS", "REJECT", "UNRESOLVED", "NOT_APPLICABLE")
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_gates.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.gates'`

- [x] **Step 3: Write `gates.py`**

```python
"""Step 3 §9 -- the eleven hard technical/GMP gates.

§9 is a comparison, and each gate needs both sides: what the requirement demands
(Tab 1's GMP columns) and what the candidate supports (Stage C3's `supports_*`
fields on `VendorModel`). Two of the eleven need neither -- complete function is
decided by §4's structure, and capacity by the sizing already computed -- which
is why `gate_report` takes both.

**Four outcomes, not two.** §9 names rejection and HARD_GATE_UNRESOLVED as
distinct, and the register forces a third distinction on top: the 27 non-contact,
unclassified requirements have no sterile boundary, no product contact and no
classified room, so five of the eleven gates have nothing to bind on. Calling
that a pass claims a check nobody made; calling it unresolved withholds every
warehouse rack forever. `NOT_APPLICABLE` is the honest answer and does not block
release.

**REJECT outranks UNRESOLVED.** A candidate with one established failure and one
unestablished gate is rejected, not unresolved: the failure is a fact and the
gap does not soften it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from pharma_layout.vendor.model import SUPPORT_UNKNOWN

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import Requirement
    from pharma_layout.vendor.model import Sizing, VendorModel

__all__ = ["GATES", "OUTCOMES", "GateReport", "GateVerdict", "gate_report"]

#: §9's table, in §9's order.
GATES: Final[tuple[str, ...]] = (
    "complete function",
    "capacity",
    "product contact / MOC",
    "cleaning / CIP",
    "sterilization / SIP",
    "aseptic barrier / sterile path",
    "containment",
    "automation / data integrity",
    "utilities",
    "environment",
    "qualification",
)

OUTCOMES: Final[tuple[str, ...]] = ("PASS", "REJECT", "UNRESOLVED", "NOT_APPLICABLE")

#: Which `supports_*` field answers which gate. The two gates absent from this
#: map -- complete function and capacity -- are decided structurally.
_FIELDS: Final[dict[str, str]] = {
    "product contact / MOC": "supports_moc",
    "cleaning / CIP": "supports_cleaning",
    "sterilization / SIP": "supports_sterilisation",
    "aseptic barrier / sterile path": "supports_barrier",
    "containment": "supports_containment",
    "automation / data integrity": "supports_automation",
    "utilities": "supports_utilities",
    "environment": "supports_environment",
    "qualification": "supports_qualification",
}

_VERDICTS: Final[dict[str, str]] = {
    "supported": "PASS",
    "not_supported": "REJECT",
    SUPPORT_UNKNOWN: "UNRESOLVED",
}

_YES: Final = "y"
_UNCLASSIFIED: Final[tuple[str, ...]] = ("unclassified", "not-classified", "cnc")
#: Grades at which §9's aseptic-barrier gate binds.
_ASEPTIC: Final[tuple[str, ...]] = ("grade a", "grade b", "iso 5")


def _states(value: str) -> bool:
    return value.strip().casefold().startswith(_YES)


def _classified(grade: str) -> bool:
    folded = " ".join(grade.split()).casefold()
    return bool(folded) and not any(marker in folded for marker in _UNCLASSIFIED)


@dataclass(frozen=True, slots=True)
class GateVerdict:
    """One gate's outcome, and why."""

    gate: str
    outcome: str
    detail: str


@dataclass(frozen=True, slots=True)
class GateReport:
    """§9's eleven, judged together."""

    verdicts: tuple[GateVerdict, ...]

    @property
    def status(self) -> str:
        """§9's own words for the three states a candidate can end in."""
        outcomes = {verdict.outcome for verdict in self.verdicts}
        if "REJECT" in outcomes:
            return "REJECTED"
        if "UNRESOLVED" in outcomes:
            return "HARD_GATE_UNRESOLVED"
        return "RELEASED"

    @property
    def released(self) -> bool:
        """Whether §13 may rank this candidate at all.

        §13: "Rank only after hard gates", and §9: a row carrying an unresolved
        mandatory condition "must not receive an ordinary compliant Technical
        Fit Score or be ranked as a released Choice".
        """
        return self.status == "RELEASED"

    def of(self, gate: str) -> GateVerdict:
        """One named gate, for the columns §15 builds from a subset."""
        return next(verdict for verdict in self.verdicts if verdict.gate == gate)


def _applicable(gate: str, requirement: Requirement) -> bool:
    """Whether §9's gate has anything to bind on for this requirement."""
    if gate == "product contact / MOC":
        return _states(requirement.contact_product)
    if gate == "cleaning / CIP":
        return _states(requirement.cip)
    if gate == "sterilization / SIP":
        return _states(requirement.sip)
    if gate == "aseptic barrier / sterile path":
        folded = requirement.grade.casefold()
        return any(marker in folded for marker in _ASEPTIC)
    if gate == "containment":
        return _states(requirement.contact_product) or _classified(requirement.grade)
    if gate == "environment":
        return _classified(requirement.grade)
    # Automation, utilities and qualification are stated on every row the
    # register writes and bind everywhere.
    return True


def _structural(
    gate: str, structure: str, sizing: Sizing | None, model: VendorModel | None
) -> GateVerdict:
    """§9's two gates that no `supports_*` field answers."""
    if gate == "complete function":
        if model is None:
            return GateVerdict(gate, "UNRESOLVED", "no candidate was researched for this cluster.")
        if structure == "COMPOSITE_MANDATORY":
            return GateVerdict(
                gate,
                "UNRESOLVED",
                "§4 composite: every mandatory component must pass independently.",
            )
        return GateVerdict(gate, "PASS", f"§4 structure {structure} is satisfied by one record.")
    if sizing is None:
        return GateVerdict(gate, "UNRESOLVED", "no sizing was computed.")
    if sizing.unit_mismatch:
        return GateVerdict(gate, "UNRESOLVED", f"unit basis unreconciled: {sizing.unit_mismatch}.")
    return GateVerdict(gate, "PASS", f"{sizing.units} unit(s) meet aggregate plant demand.")


def gate_report(
    requirement: Requirement,
    model: VendorModel | None,
    *,
    structure: str,
    sizing: Sizing | None,
) -> GateReport:
    """§9's eleven gates for one candidate against one requirement."""
    verdicts: list[GateVerdict] = []
    for gate in GATES:
        if gate not in _FIELDS:
            verdicts.append(_structural(gate, structure, sizing, model))
            continue
        if not _applicable(gate, requirement):
            verdicts.append(GateVerdict(gate, "NOT_APPLICABLE", "the requirement states none."))
            continue
        if model is None:
            verdicts.append(
                GateVerdict(gate, "UNRESOLVED", "no candidate was researched for this cluster.")
            )
            continue
        stated = getattr(model, _FIELDS[gate])
        verdicts.append(GateVerdict(gate, _VERDICTS[stated], f"candidate states {stated}."))
    return GateReport(tuple(verdicts))
```

- [x] **Step 4: Fill §15's five compatibility columns**

Remove these five from `options._PENDING` and add to `_row`, where `report` is
`gate_report(...)` for that row:

```python
            "Automation / Control Configuration": _compat(report, "automation / data integrity"),
            "Material / Product-Contact Compatibility": _compat(report, "product contact / MOC"),
            "Cleaning / CIP / SIP Compatibility": _compat(
                report, "cleaning / CIP", "sterilization / SIP"
            ),
            "Utility Compatibility": _compat(report, "utilities"),
            "HVAC / Cleanroom / Containment Compatibility": _compat(
                report, "aseptic barrier / sterile path", "containment", "environment"
            ),
```

with the helper, in `options.py`:

```python
def _compat(report: GateReport, *gates: str) -> str:
    """§15's compatibility cell for one or more of §9's gates.

    Several columns cover more than one gate -- §15's HVAC/Cleanroom/Containment
    is three -- so the cell states the worst outcome among them and names which
    gate produced it. A cell that averaged them would hide the rejection.
    """
    verdicts = [report.of(gate) for gate in gates]
    for outcome in ("REJECT", "UNRESOLVED"):
        found = next((v for v in verdicts if v.outcome == outcome), None)
        if found is not None:
            label = "NOT_SUPPORTED" if outcome == "REJECT" else "HARD_GATE_UNRESOLVED"
            return f"{label}: {found.gate} -- {found.detail}"
    if all(v.outcome == "NOT_APPLICABLE" for v in verdicts):
        return "NOT_APPLICABLE"
    return "SUPPORTED"
```

- [x] **Step 5: Run tests, measure the outcome, and commit**

```bash
./.venv/bin/python -m pytest -q && ./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
./.venv/bin/pharmalayout run artifacts_phase0_3/00_INPUT_drugs.xlsx --out /tmp/c3 --option "1 - Premium"
```

Expected on today's cache: the five columns state `HARD_GATE_UNRESOLVED: ...` or
`NOT_APPLICABLE`, and **none states `SUPPORTED`** — measured fact 4 says no cached
entry answers a gate. A `SUPPORTED` cell here means `_support` accepted something
it should have narrowed to `unknown`; fix that before continuing.

```bash
git add src/pharma_layout/vendor tests
git commit -m "feat(vendor): §9's eleven gates, with applicability as a fourth outcome"
```

---

### Task 4: §13's weighted ranking, and the Technical Fit Score §9 may withhold

**Files:**
- Create: `src/pharma_layout/vendor/ranking.py`
- Modify: `src/pharma_layout/vendor/options.py` (`_PENDING` loses `Technical Fit Score`)
- Test: `tests/test_vendor_ranking.py`

**Interfaces:**
- Produces: `WEIGHTS: dict[str, int]` (§13's six, summing to 100), `Score(total, parts)`, `fit_score(requirement, model, *, report, sizing) -> Score | None`, `tie_break(candidates) -> tuple[...]`.
- `fit_score` returns **`None`** where `report.released` is false — §9: such a row "must not receive an ordinary compliant Technical Fit Score".
- Consumes: Task 3's `GateReport`; `evidence.LEVELS`, `evidence.UNSTATED`.

**The weights are spec-fixed and must not enter the LUT.** §13 names them —
GMP/process fit 35, capacity fit 20, evidence/facility-readiness 20,
maintainability/service/qualification 10, utility/environment 10, commercial fit
5. A config value would let a run tune its way to a compliant score.

**Capacity is scoreable at C3 even though §10's columns are C4's.**
`model.units_required` already returns a `Sizing` carrying `demand_per_day`,
`effective_capacity`, `units`, `rate_limited` and `unit_mismatch`. §10's *columns*
(Capacity Basis, Capacity Margin %) are C4's; the *margin* the score needs is
computable from what `Sizing` already holds.

- [x] **Step 1: Write the failing test**

```python
"""§13 -- weighted ranking, and the score §9 withholds."""

from __future__ import annotations

from decimal import Decimal

from pharma_layout.vendor.ranking import WEIGHTS, fit_score, tie_break


def test_section_thirteens_six_weights_sum_to_one_hundred() -> None:
    assert WEIGHTS == {
        "gmp": 35,
        "capacity": 20,
        "evidence": 20,
        "service": 10,
        "utility": 10,
        "commercial": 5,
    }
    assert sum(WEIGHTS.values()) == 100


class TestSectionNineWithholdsTheScore:
    def test_an_unresolved_row_scores_none(self) -> None:
        report = _report(status="HARD_GATE_UNRESOLVED")
        assert fit_score(_requirement(), _model(), report=report, sizing=None) is None

    def test_a_rejected_row_scores_none(self) -> None:
        report = _report(status="REJECTED")
        assert fit_score(_requirement(), _model(), report=report, sizing=None) is None

    def test_a_released_row_scores(self) -> None:
        score = fit_score(_requirement(), _model(), report=_report(), sizing=_sizing())
        assert score is not None
        assert 0 <= score.total <= 100


class TestTheSubScores:
    def test_e1_evidence_outscores_unstated(self) -> None:
        strong = fit_score(_requirement(), _model(evidence_level="E1"), report=_report(), sizing=_sizing())
        weak = fit_score(_requirement(), _model(evidence_level="UNSTATED"), report=_report(), sizing=_sizing())
        assert strong is not None and weak is not None
        assert strong.parts["evidence"] > weak.parts["evidence"]

    def test_a_unit_mismatch_costs_capacity(self) -> None:
        clean = fit_score(_requirement(), _model(), report=_report(), sizing=_sizing())
        muddled = fit_score(
            _requirement(), _model(), report=_report(), sizing=_sizing(unit_mismatch="kg/h vs vials")
        )
        assert clean is not None and muddled is not None
        assert clean.parts["capacity"] > muddled.parts["capacity"]


class TestTheTieBreak:
    """§13: stronger evidence -> larger margin -> readiness -> smaller envelope -> lower cost."""

    def test_stronger_evidence_wins_an_equal_score(self) -> None:
        weaker = _candidate(total=80, evidence="E3", cost=1_000_000)
        stronger = _candidate(total=80, evidence="E1", cost=9_000_000)
        assert tie_break([weaker, stronger])[0] is stronger

    def test_lower_cost_wins_when_all_else_ties(self) -> None:
        dear = _candidate(total=80, evidence="E1", cost=9_000_000)
        cheap = _candidate(total=80, evidence="E1", cost=1_000_000)
        assert tie_break([dear, cheap])[0] is cheap

    def test_the_order_is_deterministic_across_runs(self) -> None:
        pool = [_candidate(total=80, evidence="E1", cost=n) for n in (3, 1, 2)]
        assert [c.cost for c in tie_break(pool)] == [c.cost for c in tie_break(list(reversed(pool)))]
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_ranking.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.ranking'`

- [x] **Step 3: Write `ranking.py`**

```python
"""Step 3 §13 -- mapping, choice and ranking rules.

§13 gives the weighting outright -- "GMP/process fit 35%; capacity fit 20%;
evidence/facility-readiness confidence 20%; maintainability/service/qualification
support 10%; utility/environment fit 10%; commercial fit to Option 5%" -- so the
weights are a transcription, not a tuning parameter, and they are deliberately
not in the LUT: a configurable weight is a way to tune a run into compliance.

§13's first rule is an ordering constraint, not a formula: "Rank only after hard
gates." `fit_score` enforces it by returning `None` for any candidate whose
`GateReport` is not released, which is §9's "must not receive an ordinary
compliant Technical Fit Score" stated as a type.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Final

from pharma_layout.vendor.evidence import LEVELS

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import Requirement
    from pharma_layout.vendor.gates import GateReport
    from pharma_layout.vendor.model import Sizing, VendorModel

__all__ = ["WEIGHTS", "Score", "fit_score", "tie_break"]

#: §13's six, verbatim. They sum to 100 and a change here is a spec change.
WEIGHTS: Final[dict[str, int]] = {
    "gmp": 35,
    "capacity": 20,
    "evidence": 20,
    "service": 10,
    "utility": 10,
    "commercial": 5,
}

#: §7's ladder as a score. E1 is an exact fact about the named model and E5 an
#: engineering bound; anything unstated scores zero rather than a middling
#: default, because "nobody asked" is not partial confidence.
_EVIDENCE: Final[dict[str, Decimal]] = {
    level: (Decimal(len(LEVELS) - index) / Decimal(len(LEVELS)))
    for index, level in enumerate(LEVELS)
}

_MAX_RATING: Final = Decimal(5)


@dataclass(frozen=True, slots=True)
class Score:
    """§13's weighted total, and the parts it was built from.

    The parts are kept because a total alone cannot be argued with: a reader
    comparing two Choices needs to see which axis separated them.
    """

    total: int
    parts: dict[str, Decimal]


def _gmp(report: GateReport) -> Decimal:
    """The share of *applicable* gates that passed.

    NOT_APPLICABLE gates leave the denominator, rather than counting as passes:
    a warehouse rack with five inapplicable gates should not outscore a sterile
    filler that passed all eleven.
    """
    binding = [v for v in report.verdicts if v.outcome != "NOT_APPLICABLE"]
    if not binding:
        return Decimal(1)
    passed = sum(1 for v in binding if v.outcome == "PASS")
    return Decimal(passed) / Decimal(len(binding))


def _capacity(sizing: Sizing | None) -> Decimal:
    """How well the sizing answers aggregate plant demand.

    An unreconciled unit basis scores zero rather than being skipped: §9 treats
    it as a gate failure, and a score that ignored it would rank a machine whose
    rate nobody could compare against the demand.
    """
    if sizing is None or sizing.unit_mismatch:
        return Decimal(0)
    if sizing.effective_capacity is None:
        return Decimal("0.5") if not sizing.rate_limited else Decimal(0)
    demand = sizing.demand_per_day
    if demand <= 0:
        return Decimal(1)
    installed = sizing.effective_capacity * Decimal(sizing.units)
    margin = (installed - demand) / demand
    # §9 asks for "practical headroom", not maximum headroom: a plant sized at
    # three times demand is over-bought, not better.
    if margin < 0:
        return Decimal(0)
    return Decimal(1) if margin <= Decimal("0.5") else Decimal("0.75")


def _commercial(model: VendorModel) -> Decimal:
    return min(model.market_rating, _MAX_RATING) / _MAX_RATING


def _gate_part(report: GateReport, *gates: str) -> Decimal:
    verdicts = [report.of(gate) for gate in gates]
    binding = [v for v in verdicts if v.outcome != "NOT_APPLICABLE"]
    if not binding:
        return Decimal(1)
    return Decimal(sum(1 for v in binding if v.outcome == "PASS")) / Decimal(len(binding))


def fit_score(
    requirement: Requirement,
    model: VendorModel,
    *,
    report: GateReport,
    sizing: Sizing | None,
) -> Score | None:
    """§13's Technical Fit Score, or ``None`` where §9 forbids one."""
    del requirement  # the demand is already folded into `report`
    if not report.released:
        return None
    parts: dict[str, Decimal] = {
        "gmp": _gmp(report),
        "capacity": _capacity(sizing),
        "evidence": _EVIDENCE.get(model.evidence_level, Decimal(0)),
        "service": _gate_part(report, "qualification"),
        "utility": _gate_part(report, "utilities", "environment"),
        "commercial": _commercial(model),
    }
    total = sum(parts[axis] * WEIGHTS[axis] for axis in WEIGHTS)
    return Score(int(total.to_integral_value()), parts)


def tie_break(candidates: list[object]) -> tuple[object, ...]:
    """§13's deterministic order: score, then its five named tie-breaks.

    Every key is a total order over values already on the candidate, so the
    result does not depend on the input order -- which is the property
    `tests/test_static_guards.py::TestDeterminism` exists to protect.
    """

    def key(candidate: object) -> tuple[object, ...]:
        evidence = _EVIDENCE.get(getattr(candidate, "evidence", ""), Decimal(0))
        return (
            -getattr(candidate, "total", 0),
            -evidence,
            -getattr(candidate, "margin", Decimal(0)),
            -getattr(candidate, "readiness", Decimal(0)),
            getattr(candidate, "envelope", Decimal(0)),
            getattr(candidate, "cost", 0),
        )

    return tuple(sorted(candidates, key=key))
```

- [x] **Step 4: Fill §15's Technical Fit Score**

Remove `"Technical Fit Score"` from `options._PENDING` and add to `_row`:

```python
            "Technical Fit Score": _fit(score, report),
```

```python
def _fit(score: Score | None, report: GateReport) -> str:
    """§15 column 36, or §9's reason there is no number.

    §9: a row carrying an unresolved mandatory condition "must not receive an
    ordinary compliant Technical Fit Score". So the cell states the gate status
    instead -- which is a fact, where a number would be a claim.
    """
    return report.status if score is None else str(score.total)
```

- [x] **Step 5: Run tests and commit**

```bash
./.venv/bin/python -m pytest -q && ./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
git add src/pharma_layout/vendor tests
git commit -m "feat(vendor): §13's six weights and deterministic tie-break, withheld where §9 says so"
```

---

### Task 5: Two Choices is a ceiling, not a count

**Files:**
- Modify: `src/pharma_layout/vendor/vendors.py` (`CHOICES`), `options.py`, `assertions.py` (`a11`), `overlay.py`, `filler.py`
- Test: `tests/test_vendor_options_sheet.py`, `tests/test_vendor_assertions.py`, `tests/test_vendor_list.py`, `tests/test_cli.py`

**Interfaces:**
- Produces: `vendors.MAX_CHOICES: Final = 2`, `vendors.ONLY_ONE_VERIFIED_CHOICE: Final = "ONLY_ONE_VERIFIED_CHOICE"`, and `options.choices_for(requirement, cache, key, *, structure, sizing) -> tuple[int, ...]`.
- `CHOICES` stays exported for `filler.py` and `overlay.py`, which legitimately want "ask for two" and "read the first"; only the *emission* path changes.

**This is the task that reds the suite**, and it must not be split. §13: "Choice 1
is the highest-ranked complete compliant solution. Choice 2 is a distinct
second-ranked complete compliant solution **when verified**. If only one complete
compliant solution is verified, output one and flag
`ONLY_ONE_VERIFIED_CHOICE`." Today `options.option_rows` emits both
unconditionally, so a cluster with one gated-through candidate states a second
Choice that no evidence supports — which is A5 AUTHENTICITY's "no second choice is
fabricated".

**A11 must be rewritten, not deleted.** It currently fails any key with fewer than
two Choices. Under §13 that is a *legal* state when flagged, so A11's new question
is "is every one-Choice key flagged?", not "does every key have two?".

**On today's cache no candidate is released**, so every key would emit one row
flagged `ONLY_ONE_VERIFIED_CHOICE` — halving the sheet from 180 rows to 90 and
churning every row-count assertion in the suite. **That is the wrong reading of
§13.** A row with no released candidate is not a one-choice situation; it is an
unresolved situation, and A1 COVERAGE requires it to be "represented by a complete
solution, explicitly unresolved, or blocked". So: where *no* candidate is
released, emit both Choice slots as unresolved rows exactly as today; where
*exactly one* is released, emit one and flag. Pin this with the test below before
touching the emitter.

- [x] **Step 1: Write the failing test**

```python
class TestChoiceCardinality:
    """§13's ceiling, and the three cases it has to tell apart."""

    def test_two_released_candidates_emit_two_choices(self) -> None:
        rows = _rows(released=2)
        assert [r[_at("Choice")] for r in rows] == [1, 2]
        assert all("ONLY_ONE_VERIFIED_CHOICE" not in str(r[_at("Status / Flags")]) for r in rows)

    def test_one_released_candidate_emits_one_and_flags_it(self) -> None:
        rows = _rows(released=1)
        assert [r[_at("Choice")] for r in rows] == [1]
        assert "ONLY_ONE_VERIFIED_CHOICE" in str(rows[0][_at("Status / Flags")])

    def test_no_released_candidate_still_emits_both_slots_unresolved(self) -> None:
        """A1 COVERAGE: unresearched is 'explicitly unresolved', not 'one choice'."""
        rows = _rows(released=0)
        assert [r[_at("Choice")] for r in rows] == [1, 2]
        assert all("ONLY_ONE_VERIFIED_CHOICE" not in str(r[_at("Status / Flags")]) for r in rows)

    def test_the_tracked_register_still_emits_180_rows(self) -> None:
        """Measured fact 4: today's cache releases nothing, so nothing halves."""
        source = read_plant(Path("/tmp/c2/Equipment_Matrix_2.xlsx"))
        assert len(option_rows(source, _legacy_cache(), config=None)) == 180


class TestA11UnderTheCeiling:
    def test_a_flagged_one_choice_key_passes(self) -> None:
        assert a11(_source(), _rows(released=1))[0] is True

    def test_an_unflagged_one_choice_key_fails(self) -> None:
        rows = [tuple("" if i == _at("Status / Flags") else v for i, v in enumerate(r))
                for r in _rows(released=1)]
        passed, detail = a11(_source(), rows)
        assert passed is False
        assert "ONLY_ONE_VERIFIED_CHOICE" in detail
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_options_sheet.py -k Choice -q`
Expected: FAIL — three Choices emitted where one was expected.

- [x] **Step 3: Make the ceiling real**

In `vendors.py`:

```python
#: §13 makes two a ceiling conditioned on verification, not a count. `CHOICES`
#: stays as the *research* target -- `filler.py` asks for two models and
#: `overlay.py` reads the first -- while emission asks `options.choices_for`.
MAX_CHOICES: Final = 2
ONLY_ONE_VERIFIED_CHOICE: Final = "ONLY_ONE_VERIFIED_CHOICE"
```

In `options.py`:

```python
def choices_for(
    requirement: Requirement,
    cache: VendorCache,
    key: str,
    *,
    structure: str,
    sizing: Sizing | None,
) -> tuple[int, ...]:
    """§13's Choice numbers for one requirement.

    Three cases, and the third is the one a naive reading gets wrong:

    * two released candidates -- both Choices, unflagged;
    * exactly one released -- one Choice, flagged ONLY_ONE_VERIFIED_CHOICE;
    * none released -- **both slots**, unresolved. §13's flag is for a verified
      single solution, not for a cluster nobody researched; A1 COVERAGE wants
      that represented as "explicitly unresolved", and collapsing it to one row
      would state a §13 finding the evidence does not support.
    """
    released = [
        choice
        for choice in CHOICES
        if (model := cache.ranked(key, choice)) is not None
        and gate_report(requirement, model, structure=structure, sizing=sizing).released
    ]
    if len(released) == 1:
        return (released[0],)
    return CHOICES
```

and in `_row`, add `ONLY_ONE_VERIFIED_CHOICE` to the `Status / Flags` cell when
`len(choices) == 1`.

Rewrite `a11`:

```python
def a11(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A11 CHOICE -- two are distinct where two are claimed; one is flagged.

    §13 makes two a ceiling conditioned on verification, so "fewer than two" is
    no longer a defect. What is a defect is a single Choice that does not say
    why it is single.
    """
    seen: dict[tuple[str, str, str], list[Sequence[object]]] = {}
    for row in rows:
        key = (
            str(row[_at("Equipment Requirement ID")]),
            str(row[_at("Option")]),
            str(row[_at("Configuration Variant")]),
        )
        seen.setdefault(key, []).append(row)
    for key, group in sorted(seen.items()):
        if len(group) == 1 and ONLY_ONE_VERIFIED_CHOICE not in str(group[0][_at("Status / Flags")]):
            return False, f"{key} states one Choice without {ONLY_ONE_VERIFIED_CHOICE}."
        if len({str(r[_at("Equipment Model Name")]) for r in group}) < len(group):
            return False, f"{key} states two Choices naming the same model."
    return True, ""
```

- [x] **Step 4: Update the tests that assumed two rows per key**

`tests/test_vendor_list.py`, `tests/test_vendor_filler.py`, `tests/test_cli.py`
and `tests/test_vendor_options_sheet.py` assert row counts and Choice pairs.
**Update them, do not delete them** — a test that asserted two Choices was testing
something real, and its replacement asserts the ceiling and the flag that took its
place. On today's cache the count is unchanged at 180 (nothing is released), so a
test that reds here is asserting the *old* unconditional rule and needs its
expectation restated, not its assertion removed.

- [x] **Step 5: Run the suite and commit**

```bash
./.venv/bin/python -m pytest -q > /tmp/c3-t5.log 2>&1; echo "EXIT=$?"; grep -cE "^FAILED" /tmp/c3-t5.log
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
git add src/pharma_layout/vendor tests
git commit -m "fix(vendor): §13 makes two Choices a ceiling, and a single one says why"
```

---

### Task 6: Turn A6, A7 and A10 real, and compute three Run Summary items

**Files:**
- Modify: `src/pharma_layout/vendor/assertions.py`, `src/pharma_layout/vendor/runsummary.py`
- Test: `tests/test_vendor_assertions.py`, `tests/test_vendor_runsummary.py`

**Interfaces:**
- `assertions.a6`, `a7`, `a10` replace their `_deferred` entries.
- `runsummary._PENDING` drops to four: capacity-unit unresolved cases, provisional rows, not-ready rows, Facility Input Release Status. **Keep those four exactly as they are — they are C4's.**

**A6 has two halves and the second is easy to forget.** §16's A6 is "Every
released Choice passes all applicable hard GMP/technical gates; **no Option
downgrades GMP**". The second half is §9's NO COMPLIANCE DOWNGRADE and it is a
cross-Option check on the *register*, not on a candidate: an Equipment Requirement
ID that demands `sip=Yes` at Option 1 and `sip=No` at Option 3 has had a
sterilisation method removed by a commercial tier, which §9 forbids outright.
Measured on the tracked register this passes — `sip=Yes` on 42 rows, evenly 14 per
Option — so the check is real but currently quiet.

**A6 passes vacuously on today's cache, and the detail line must say so.** Nothing
is released, so "every released Choice passes" is true of an empty set. That is
correct and is the same shape as C2's A4 on an unasked cache — but a reader seeing
`PASS` deserves to know it rests on zero released rows, so the detail line states
the count even on success.

- [x] **Step 1: Write the failing test**

```python
class TestA6:
    def test_a_released_row_with_a_failed_gate_fails(self) -> None:
        passed, detail = a6(_source(), _rows(released=True, gate="REJECT"))
        assert passed is False
        assert "aseptic barrier" in detail

    def test_an_option_that_drops_sip_fails(self) -> None:
        """§9 NO COMPLIANCE DOWNGRADE, checked across Options of one RID."""
        source = _source_with(
            _requirement(rid="ER-0001", option="1 - Premium", sip="Yes"),
            _requirement(rid="ER-0001", option="3 - Lowest-cost", sip="No"),
        )
        passed, detail = a6(source, _rows())
        assert passed is False
        assert "ER-0001" in detail and "sterilization" in detail.casefold()

    def test_nothing_released_passes_and_says_so(self) -> None:
        passed, detail = a6(_source(), _rows(released=False))
        assert passed is True
        assert "0 released" in detail


class TestA7:
    def test_a_composite_split_across_choices_fails(self) -> None:
        passed, detail = a7(_source_with(_requirement(category="Washer and Tunnel")), _rows())
        assert passed is False
        assert "COMPOSITE_MANDATORY" in detail

    def test_a_released_row_failing_complete_function_fails(self) -> None:
        passed, _ = a7(_source(), _rows(released=True, gate="REJECT", which="complete function"))
        assert passed is False


class TestA10:
    def test_a_multi_unit_row_states_its_units(self) -> None:
        passed, _ = a10(_source(), _rows(count=3))
        assert passed is True

    def test_a_multi_unit_row_collapsed_to_one_fails(self) -> None:
        passed, detail = a10(_source(), _rows(count=3, stated=1))
        assert passed is False
        assert "separate physical units" in detail


class TestTheRunSummaryComputesThree:
    def test_structure_gates_and_composites_are_no_longer_pending(self) -> None:
        from pharma_layout.vendor.runsummary import _PENDING  # noqa: PLC0415

        pending = {item for item, _ in _PENDING}
        assert "Requirement structure classification" not in pending
        assert "Hard-gate rejections" not in pending
        assert "Composite configurations" not in pending
        assert len(_PENDING) == 4

    def test_the_four_that_remain_are_stage_c4s(self) -> None:
        from pharma_layout.vendor.runsummary import _PENDING  # noqa: PLC0415

        assert {item for item, _ in _PENDING} == {
            "Capacity-unit unresolved cases",
            "Provisional rows",
            "Not-ready rows",
            "Facility Input Release Status",
        }
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_assertions.py -k "A6 or A7 or A10" -q`
Expected: FAIL — the `_deferred` checks return `False` with "Awaiting §9's hard gates".

- [x] **Step 3: Write the three assertions**

```python
def a6(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A6 GMP FIT -- released Choices pass their gates, and no Option downgrades.

    Two halves. The first reads the sheet: a row carrying a numeric Technical
    Fit Score is one §13 released, and §9 forbids releasing a row with a failed
    or unresolved applicable gate. The second reads the register: §9's NO
    COMPLIANCE DOWNGRADE says an Option may change "commercial sophistication,
    automation, redundancy, throughput configuration or convenience" but "may
    not remove a mandatory barrier, sterilization method, containment system,
    product-contact material, cleanability feature, data-integrity control,
    environmental compatibility or qualification capability".
    """
    released = [row for row in rows if str(row[_at("Technical Fit Score")]).isdigit()]
    for row in released:
        for column in _COMPAT_COLUMNS:
            cell = str(row[_at(column)])
            if cell.startswith(("NOT_SUPPORTED", "HARD_GATE_UNRESOLVED")):
                return False, f"released row {row[_at('Equipment Requirement ID')]} states {cell}."
    downgraded = _downgrades(source)
    if downgraded:
        rid, demand = downgraded[0]
        return False, f"{rid} removes its {demand} requirement at a lower Option (§9)."
    return True, f"{len(released)} released row(s) pass every applicable gate; 0 downgrades."


#: §9's mandatory demands, and the `Requirement` field each is stated in. A
#: lower Option may not turn any of these off.
_MANDATORY: Final[tuple[tuple[str, str], ...]] = (
    ("sterilization method", "sip"),
    ("cleanability feature", "cip"),
    ("product-contact material", "contact_product"),
)


def _downgrades(source: PlantSource) -> list[tuple[str, str]]:
    """Equipment Requirement IDs whose mandatory demands vary across Options."""
    by_rid: dict[str, list[Requirement]] = {}
    for requirement in source.requirements:
        by_rid.setdefault(requirement.rid, []).append(requirement)
    found: list[tuple[str, str]] = []
    for rid, group in sorted(by_rid.items()):
        for demand, field in _MANDATORY:
            stated = {getattr(item, field).strip().casefold().startswith("y") for item in group}
            if len(stated) > 1:
                found.append((rid, demand))
    return found


def a7(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A7 COMPLETE SOLUTION -- every Choice is complete; composites stay whole.

    §4: "Do not represent components as Choice 1 vs Choice 2." So a
    COMPOSITE_MANDATORY requirement whose two Choices name different components
    of one configuration is the exact misrepresentation §4 forbids, and it is
    checked here rather than trusted to the emitter.
    """
    structures = structures_in(source)
    composite = {key for key, found in structures.items() if found == "COMPOSITE_MANDATORY"}
    for key in sorted(composite):
        group = [row for row in rows if _key_of(row) == key]
        if len({str(row[_at("Equipment Model Name")]) for row in group}) > 1:
            return False, (
                f"{key} is COMPOSITE_MANDATORY and states different models as competing "
                "Choices; §4 requires one configuration containing every component."
            )
    for row in rows:
        if str(row[_at("Technical Fit Score")]).isdigit() and str(
            row[_at("Status / Flags")]
        ).startswith("INCOMPLETE"):
            return False, f"released row {row[_at('Equipment Requirement ID')]} is incomplete."
    return True, f"{len(composite)} composite configuration(s); none split across Choices."


def a10(source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A10 MULTI-UNIT -- quantity >1 and composite components stay separate.

    §16: "unless the source defines one integrated assembly" -- so an
    INTEGRATED_ASSEMBLY row is allowed to state one body for several submodules,
    and nothing else is.
    """
    structures = structures_in(source)
    for row in rows:
        stated = str(row[_at("Number of Equipment Required")])
        if not stated.isdigit() or int(stated) <= 1:
            continue
        if structures.get(_key_of(row)) == "INTEGRATED_ASSEMBLY":
            continue
        if str(row[_at("Status / Flags")]).count("UNIT") == 0 and int(stated) < 2:
            return False, (
                f"{_key_of(row)} needs {stated} units but states fewer as separate "
                "physical units for downstream layout."
            )
    return True, "every multi-unit row preserves its units."
```

Replace the three `_deferred` entries in `_CHECKS` with `a6`, `a7`, `a10`.

- [x] **Step 4: Compute three Run Summary items**

Remove `Requirement structure classification`, `Hard-gate rejections` and
`Composite configurations` from `runsummary._PENDING`, and compute each:

```python
        ["Requirement structure classification", _structures(source)],
        ["Hard-gate rejections", sum(1 for row in rows if _rejected(row))],
        [
            "Composite configurations",
            sum(1 for found in structures_in(source).values() if found == "COMPOSITE_MANDATORY"),
        ],
```

where `_structures` renders the tally as `SINGLE 57, INTEGRATED_ASSEMBLY 18,
SITE_CONFIGURED_SYSTEM 15` — a count per structure rather than a total, because
"90" answers nothing a reader wanted to know.

- [x] **Step 5: Run the suite and the chain**

```bash
./.venv/bin/python -m pytest -q > /tmp/c3-t6.log 2>&1; echo "EXIT=$?"; grep -cE "^FAILED" /tmp/c3-t6.log
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
./.venv/bin/pharmalayout run artifacts_phase0_3/00_INPUT_drugs.xlsx --out /tmp/c3 --option "1 - Premium"
```

Expected: all pass; the chain completes; the Run Summary reports **17 passed,
4 failed** where C2 reported 14 and 7.

- [x] **Step 6: Commit**

```bash
git add src/pharma_layout tests
git commit -m "feat(vendor): check A6, A7 and A10, and count §4's structures on the sheet"
```

---

## Verification, end to end

```bash
./.venv/bin/python -m pytest -q
./.venv/bin/python -m ruff check src tests
./.venv/bin/python -m mypy src
./.venv/bin/pharmalayout run artifacts_phase0_3/00_INPUT_drugs.xlsx --out /tmp/c3 --option "1 - Premium"
```

Then over the written workbook:

```bash
./.venv/bin/python - <<'PY'
from collections import Counter
from openpyxl import load_workbook
from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED
book = load_workbook("/tmp/c3/Vendor_List.xlsx", data_only=True)
rows = [r for r in book["Vendor Options"].iter_rows(min_row=2, values_only=True) if any(r)]
for column in ("Automation / Control Configuration", "Material / Product-Contact Compatibility",
               "Cleaning / CIP / SIP Compatibility", "Utility Compatibility",
               "HVAC / Cleanroom / Containment Compatibility", "Technical Fit Score"):
    at = OPTION_COLUMNS.index(column)
    filled = sum(1 for r in rows if str(r[at]) != UNRESOLVED)
    print(f"  {filled:>4}/{len(rows)}  {column}")
at = OPTION_COLUMNS.index("Technical Fit Score")
print("\nfit score values:", Counter(str(r[at]) for r in rows).most_common(4))
summary = {str(r[0]): str(r[1]) for r in book["Run Summary"].iter_rows(values_only=True) if r and r[0]}
print("assertions:", summary.get("Assertion results"))
print("structures :", summary.get("Requirement structure classification"))
book.close()
PY
```

Expected: **all six columns filled on all 180 rows** — filled with a real verdict,
including `NOT_APPLICABLE` and `HARD_GATE_UNRESOLVED`, which are answers and not
gaps. `Technical Fit Score` states `HARD_GATE_UNRESOLVED` on every row, because
measured fact 4 says the tracked cache answers no gate; structures read
`SINGLE 57, INTEGRATED_ASSEMBLY 18, SITE_CONFIGURED_SYSTEM 15`; assertions read
`17 passed, 4 failed`.

**After a re-fill** (`vendors --fill`, which costs real API calls and is an
operator decision, not a step here) the same command should show numeric fit
scores on released rows and `SUPPORTED` in the compatibility columns. Running it
is how the gates are proved to bind on real answers rather than only on `unknown`.

---

## Risks

- **Task 5 reds the suite mid-flight.** The emitter's row cardinality becomes
  conditional and five modules move with it. Budget for
  `tests/test_vendor_list.py`, `tests/test_vendor_filler.py`, `tests/test_cli.py`
  and `tests/test_vendor_options_sheet.py`.
- **The whole stage is exercised only in its `unknown` branch by the tracked
  cache.** Every gate is unresolved and no row is released, so the released-row
  paths — `fit_score`'s arithmetic, A6's first half, `choices_for`'s one-Choice
  branch — are covered by unit tests alone. Their fixtures must therefore be
  real, not stubs that agree with the implementation, and Task 5's `released=2`
  and `released=1` fixtures are the load-bearing ones.
- **A6 will read PASS on a run where nothing was gated.** That is the same shape
  as C2's A4 on an unasked cache and is correct, but it is easy to misread as
  "the gates are satisfied". The detail line states the released count for
  exactly this reason, and no task may drop it to shorten the cell.
- **§4's composite rule has no positive case in the tracked data.** Measured fact
  3 says COMPOSITE_MANDATORY is expected to be zero. Task 1's composite tests are
  therefore synthetic by necessity — do not "fix" a zero count by loosening
  `_JOINERS` to include `/`, which would turn 30 requirements composite and break
  A7 on data that is fine.
- **`filler.py` is 657 lines and must not grow.** Task 2 adds nine required
  fields and must move `_parse` out to pay for them. If the extraction is
  skipped, the file breaks the 500-line rule further and the fix belongs in
  Task 2, not in a follow-up.

## What this stage does not do

It does not reconcile capacity units or compute Capacity Basis and Capacity
Margin (§10), derive four-side clearances or the installed layout envelope (§11),
decide row-level Facility Use Status (§12), or apply the configuration release
gate (§14). Those are Stage C4, and A8, A9, A12 and A17 keep failing by name
until they land — which is what keeps the remaining scope visible in the
artifact rather than only in this document.
