# Phase C Stage 2 — the evidence ladder, Research Clusters, and permission safety

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every fact the Vendor Options sheet states carries the evidence level it was obtained at (§7's E1–E5), the source it came from, and the permission status of the route that fetched it — so §16's A4, A5, A18, A19 and A20 stop failing by name and start being checked, and §15's columns 13, 26, 37 and 38 stop reading `UNRESOLVED`.

**Architecture:** The research half already exists and is already offline: `vendor/filler.py` asks a model (Claude CLI or the Anthropic API) and writes a reviewable JSON cache; `vendor/vendors.py` reads that cache and never opens a socket. This stage does not change that boundary — it makes the cache *record how each fact was obtained*. §7's ladder is a property of the evidence, not of when it was gathered, so E1–E5 and `INTERACTIVE_ACCESS_SKIPPED` survive being written down exactly as well as a price does. Two structural changes go with it: the cache key moves from five drug-level fields to §6's Research Cluster, and §8's Class A/B/C budget decides how much research a cluster gets.

**Tech Stack:** Python 3.12, openpyxl, pytest, ruff, mypy. No new dependencies. The Anthropic API and Claude CLI transports already exist and are untouched.

**Spec:** `docs/scripts/step-3-vendor-listing.md`, §1A, §5, §6, §7, §8. Stage 1's plan is `docs/superpowers/plans/2026-08-20-phase-c-stage-1-vendor-options.md`; the roadmap is `/Users/heytherevibin/.claude/plans/hazy-pondering-fiddle.md`.

---

## Where this sits

| Stage | Sections | State |
|---|---|---|
| C1 | §1, §2, §3, §15, §16 (A1–A3, A11, A13–A16, A21), §17, §18, §19 | **Complete** — `f7886f1`..`db8a841` |
| **C2 (this plan)** | §1A, §5 (M1–M3), §6, §7, §8 | **Complete** — `fa21abd`..`6efc5e7`; Run Summary reports 14 passed, 7 failed |
| C3 | §4, §9, §13 | after C2 — the gates and the ranking read evidence levels |
| C4 | §10, §11, §12, §14, and Step 2 §5's `C × Q` | after C3 |

Stage 1 left twelve of §16's twenty-one assertions failing, each naming the
section it waits on. **This stage turns five of them green**: A4 PRIMARY
EVIDENCE, A5 AUTHENTICITY, A18 NON-INTERACTIVE WEB, A19 NO EXECUTION PAUSE,
A20 PERMISSION-SAFE TOOLS. The other seven are C3's and C4's.

---

## Global Constraints

- Every source file stays under 500 lines (`CLAUDE.md`). **`vendor/filler.py` is 755 and `vendor/vendors.py` is 832 — both already over.** No task may make either longer. New behaviour goes in new modules, and Task 1 moves `VendorModel` out of `vendors.py`, which is what buys the room for the rest.
- TDD is not optional: the failing test is written and **seen to fail** before the implementation.
- Conventional commits. **Never** add a `Co-Authored-By` trailer — this project's `.claude/settings.json` sets no `attribution.commit`.
- `ruff check src tests` and `mypy src` clean before every commit. Do **not** run `ruff format`.
- **`vendor/vendors.py`, `vendor/options.py` and everything the chain imports reach no network.** Only `vendor/filler.py` does, and only when a transport is passed. `tests/test_static_guards.py::TestDeterminism` enforces the clock/PRNG half; the network half is a rule this plan must not break.
- **`ingest` and `tiers` may not import `vendor` or `matrix`.** `tests/test_static_guards.py::TestArchitecture` enforces it — Stage 1 tripped it once and the plant reader had to move to `matrix/`. Anything these groups need crosses as a *file*, not an import.
- This repo bans the `str(x or y)` idiom; `tests/test_static_guards.py::test_no_str_or_empty_idiom` matches it by AST. It has bitten two tasks so far.
- A new config value needs a `lut.schema.json` entry, a `lut-v2.0.json` value, an `assumptions.json` ledger row, and both `docs/CONFIG.md` and `docs/ASSUMPTIONS.md` regenerated. `tests/test_assumptions.py` fails otherwise.
- Error codes taken: `E-MTX` through 034 plus 040; `E-STG` through 011; `E-JOIN` through 014. Grep before claiming one:
  `git grep -no "E-JOIN-0[0-9][0-9]" -- src docs | awk -F: '{print $NF}' | sort -u`

---

## Four facts measured before this plan was written

**1. `source_url` is asked for, returned, and thrown away.** `filler.PROMPT` asks
for it, `filler.REQUIRED_FIELDS` refuses a reply without it, and the cache JSON
records it — but `vendors.VendorModel` has no such field, so
`VendorModel.from_json` drops it. §15's column 38 is `Primary Manufacturer
Source`. The value has been arriving and being discarded for as long as the
column has been unfillable.

**2. The tracked cache predates most of the schema.** `artifacts_phase0_3/04_PHASE3_vendor_cache.json`
holds 94 entries whose model records carry **nine** fields; `REQUIRED_FIELDS`
now names **twenty**. No entry carries dimensions, a cost range, a converted
production rate or a source. Task 3's migration preserves what is there; it
cannot invent what is not.

**3. The cache key is five drug-level fields.** `vendors.cache_key` folds
`category|operation|function|dosage_form|option`. §6 wants one candidate pool per
Research Cluster, mapped back to each Equipment Requirement ID — a coarser key
that ignores dosage form entirely. Re-keying invalidates every existing entry
unless Task 3's migration carries them over, and those 94 entries cost real API
calls to fill.

**4. A migrated entry has no evidence level, and must not be given one.** The
model that answered was never asked what its evidence was. Task 2's gate treats
an unstated level as unstated — so **A4 stays red on the legacy cache and passes
on a re-filled one**, which is the true report rather than a convenient one.

---

## The permission-safety question, settled

§1A describes a run that classifies its own tool capabilities at start-up and
skips anything approval-gated. §16's A18–A20 assert over that. We have no
mid-run tools to classify: `vendors.py` reaches nothing, and `filler.py` reaches
exactly one endpoint through exactly one injected transport.

**So the capability map is a fact about the transport, recorded when the cache is
filled, and asserted over afterwards.** `SAFE_LOCAL` is the workbook reading and
writing; `SAFE_RESEARCH` is the transport that answered; `CONDITIONAL` and
`PROHIBITED_INTERACTIVE` are empty by construction, and the assertions check
they *are* empty rather than trusting that they would be. A19 — "the run never
stops to request website access" — is structurally true of a run whose research
happened yesterday into a file, and A20's "no tool invoked unless already known
non-interactive" is true of a run that invokes no tool at all.

This is stronger than §1A requires, not weaker. It is also the only reading
under which A18–A20 are *checkable* rather than aspirational, because a claim
about what a run did not do is only verifiable if the run wrote down what it
did.

---

## File Structure

| File | Responsibility |
|---|---|
| `src/pharma_layout/vendor/evidence.py` | **New.** §7's ladder: the E1–E5 levels, the source statuses §1A names, `Evidence` as a record, and the rules for what each level may support. |
| `src/pharma_layout/vendor/model.py` | **New.** `VendorModel` and `VendorCache`, moved out of `vendors.py` (832 lines) and extended with the evidence fields. This is what buys the room to add anything at all. |
| `src/pharma_layout/vendor/clusters.py` | **New.** §6's Research Cluster: the signature, the key, and the map from cluster back to Equipment Requirement IDs. |
| `src/pharma_layout/vendor/budgets.py` | **New.** §8's Class A/B/C, decided from a requirement's GMP signature. |
| `src/pharma_layout/vendor/capability.py` | **New.** §1A's capability map, and the source-status vocabulary. |
| `src/pharma_layout/vendor/migrate.py` | **New.** The one-time legacy-cache migration, run by a CLI subcommand, not by the chain. |
| `src/pharma_layout/vendor/filler.py` | Modify — the prompt asks for evidence; `_parse` gates it; `_entry` records the cluster, the class and the capability map. |
| `src/pharma_layout/vendor/vendors.py` | Modify — `VendorModel`/`VendorCache` re-exported from `model.py`; `Context` becomes a cluster. |
| `src/pharma_layout/vendor/options.py` | Modify — columns 13, 26, 37, 38 and the evidence half of 42. |
| `src/pharma_layout/vendor/assertions.py` | Modify — A4, A5, A18, A19, A20 become real checks. |
| `src/pharma_layout/vendor/runsummary.py` | Modify — six `_PENDING` items become computed. |
| `src/pharma_layout/cli.py` | Modify — `vendors --migrate-cache`. |

---

### Task 1: Move `VendorModel` and `VendorCache` out of `vendors.py`, and give them the evidence fields

**Files:**
- Create: `src/pharma_layout/vendor/evidence.py`, `src/pharma_layout/vendor/model.py`
- Modify: `src/pharma_layout/vendor/vendors.py`
- Test: `tests/test_vendor_evidence.py`

**Interfaces:**
- Produces, in `evidence.py`:
  - `LEVELS: Final[tuple[str, ...]] = ("E1", "E2", "E3", "E4", "E5")`
  - `UNSTATED: Final = "UNSTATED"`
  - `STATUSES: Final[tuple[str, ...]] = ("OK", "INTERACTIVE_ACCESS_SKIPPED", "TOOL_ACTION_SKIPPED", "SOURCE_BLOCKED")`
  - `EXACT_MODEL_LEVELS: Final[tuple[str, ...]] = ("E1",)`
  - `describe(level: str) -> str` — §7's own one-line definition of each level
  - `may_state_exact_model(level: str) -> bool`
- Produces, in `model.py`: `VendorModel`, `VendorCache`, moved unchanged except for six new fields on `VendorModel`:
  - `source_url: str = ""`, `source_title: str = ""`, `source_domain: str = ""`
  - `evidence_level: str = UNSTATED`, `source_status: str = "OK"`, `model_availability: str = ""`
- `vendors.py` re-exports both so no other module's imports move.

§7's table defines five levels and what each may be used for. The one that
matters most is the boundary: "Never elevate E2-E5 evidence to E1", and "A search
result that only names or links the source is not E1."

- [x] **Step 1: Write the failing test**

```python
"""Step 3 §7 -- the evidence ladder, as data the cache can carry.

§7's levels are not a grading of how good an answer feels. They are a statement
about *what kind of source* supported a fact, and each level carries a different
permission: E1 may state an exact model fact, E4 may not state one at all. A
cache that records the fact and not its level cannot be audited, and §16's A4
cannot be checked over it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from pharma_layout.vendor.evidence import (
    LEVELS,
    STATUSES,
    UNSTATED,
    describe,
    may_state_exact_model,
)


def _spec_levels() -> dict[str, str]:
    """§7's evidence table, read out of the committed script."""
    body = Path("docs/scripts/step-3-vendor-listing.md").read_text()
    section = body.split("## 7. Manufacturer-Source-First")[1].split("## 8.")[0]
    found: dict[str, str] = {}
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and re.fullmatch(r"E[1-5]", cells[0]):
            found[cells[0]] = cells[1]
    return found


class TestTheLadder:
    def test_it_is_section_sevens_five_levels(self) -> None:
        assert list(LEVELS) == sorted(_spec_levels())

    def test_each_level_carries_the_scripts_own_definition(self) -> None:
        """Not a paraphrase. A reader auditing a row against §7 compares the
        two, and a summary that drifts is worse than a pointer."""
        stated = _spec_levels()
        for level in LEVELS:
            assert describe(level).startswith(stated[level][:40])

    def test_only_e1_may_state_an_exact_model_fact(self) -> None:
        """§7: "Never elevate E2-E5 evidence to E1", and E1 alone is permitted
        for "Exact model facts and final verification"."""
        assert may_state_exact_model("E1")
        for level in ("E2", "E3", "E4", "E5", UNSTATED):
            assert not may_state_exact_model(level), level

    def test_an_unknown_level_is_not_treated_as_exact(self) -> None:
        """A typo in a hand-edited cache must fail closed, not open."""
        assert not may_state_exact_model("e1 ")
        assert not may_state_exact_model("")


class TestTheSourceStatuses:
    def test_they_are_the_three_section_one_a_names_plus_ok(self) -> None:
        """§1A: "classify it as INTERACTIVE_ACCESS_SKIPPED, TOOL_ACTION_SKIPPED,
        or SOURCE_BLOCKED as appropriate". `OK` is the fourth, because a status
        field whose only values are failures cannot say a fetch succeeded."""
        assert set(STATUSES) == {
            "OK",
            "INTERACTIVE_ACCESS_SKIPPED",
            "TOOL_ACTION_SKIPPED",
            "SOURCE_BLOCKED",
        }


class TestTheModelCarriesIt:
    def test_a_cached_source_url_survives_the_read(self) -> None:
        """It has been asked for, returned and thrown away: `filler.PROMPT`
        asks, `REQUIRED_FIELDS` refuses a reply without it, and `VendorModel`
        had no field to put it in. §15's column 38 is what needs it."""
        from pharma_layout.vendor.model import VendorModel  # noqa: PLC0415

        found = VendorModel.from_json(
            {
                "rank": 1,
                "equipment_model_name": "M-1",
                "manufacturer": "Maker",
                "approx_cost_inr": 1,
                "market_rating": 4.0,
                "rated_capacity_display": "x",
                "throughput_limited": False,
                "source_url": "https://example.test/model",
            }
        )
        assert found.source_url == "https://example.test/model"

    def test_an_entry_that_states_no_level_reads_as_unstated(self) -> None:
        """The 94 tracked entries predate the field. They must not be given a
        level they never claimed -- an invented E5 would pass an assertion the
        answer never earned."""
        from pharma_layout.vendor.model import VendorModel  # noqa: PLC0415

        found = VendorModel.from_json(
            {
                "rank": 1,
                "equipment_model_name": "M-1",
                "manufacturer": "Maker",
                "approx_cost_inr": 1,
                "market_rating": 4.0,
                "rated_capacity_display": "x",
                "throughput_limited": False,
            }
        )
        assert found.evidence_level == UNSTATED
        assert found.source_url == ""
        assert found.source_status == "OK"


class TestTheOldImportsStillWork:
    def test_vendors_still_exports_both(self) -> None:
        """Eleven modules import `VendorModel` or `VendorCache` from
        `vendors`. Moving them is for the 500-line rule, not to make every
        caller move with them."""
        from pharma_layout.vendor import model, vendors  # noqa: PLC0415

        assert vendors.VendorModel is model.VendorModel
        assert vendors.VendorCache is model.VendorCache
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_evidence.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.evidence'`.

- [x] **Step 3: Write `evidence.py`**

```python
"""Step 3 §7 -- the evidence ladder, as data.

§7's five levels are not a grading of confidence. Each is a statement about what
kind of source supported a fact, and each carries a different permission: E1 may
state an exact model fact and E4 may not state one at all. §7 is explicit that
the boundary is one-way -- "Never elevate E2-E5 evidence to E1" -- so the check
below is a membership test rather than a comparison, and an unrecognised value
fails closed.

The definitions are §7's own words, kept verbatim rather than summarised: a
reader auditing a row compares the two, and a paraphrase that drifts is worse
than a pointer to the section.
"""

from __future__ import annotations

from typing import Final

__all__ = [
    "EXACT_MODEL_LEVELS",
    "LEVELS",
    "STATUSES",
    "UNSTATED",
    "describe",
    "may_state_exact_model",
]

#: §7's five, in §7's order.
LEVELS: Final[tuple[str, ...]] = ("E1", "E2", "E3", "E4", "E5")

#: What a record says when it was never asked. The 94 entries of the tracked
#: cache predate the field, and giving them a level they never claimed would let
#: them pass an assertion the answer never earned.
UNSTATED: Final = "UNSTATED"

#: §7's permitted use of E1: "Exact model facts and final verification only when
#: the retrieved official content itself supports the fact." Nothing else may.
EXACT_MODEL_LEVELS: Final[tuple[str, ...]] = ("E1",)

#: §1A's three skip statuses, plus the one that says a fetch actually worked. A
#: status field whose only values are failures cannot record a success.
STATUSES: Final[tuple[str, ...]] = (
    "OK",
    "INTERACTIVE_ACCESS_SKIPPED",
    "TOOL_ACTION_SKIPPED",
    "SOURCE_BLOCKED",
)

_DEFINITIONS: Final[dict[str, str]] = {
    "E1": (
        "Exact manufacturer/OEM model evidence substantively retrievable without "
        "interaction, from an official model page, datasheet, manual or equivalent "
        "official technical document/content. A search result that only names or "
        "links the source is not E1."
    ),
    "E2": "Manufacturer product-family catalogue/brochure",
    "E3": "Authorized distributor/integrator literature traceable to manufacturer",
    "E4": "Comparable model in same manufacturer/product family",
    "E5": "Conservative professional engineering estimate/bound",
}


def describe(level: str) -> str:
    """§7's own definition of one level, or a sentence saying it has none."""
    return _DEFINITIONS.get(
        level,
        f"{level!r} is not one of §7's evidence levels; no fact may rest on it.",
    )


def may_state_exact_model(level: str) -> bool:
    """Whether a fact at this level may be presented as an exact model fact.

    Exact rather than tolerant of whitespace or case: this decides whether a
    manufacturer's own figure or a guess reaches a purchase decision, and a
    cache a person edits by hand is exactly where `"e1 "` shows up. Failing
    closed costs a row its exact-fact permission; failing open costs the
    permission its meaning.
    """
    return level in EXACT_MODEL_LEVELS
```

- [x] **Step 4: Move `VendorModel` and `VendorCache` into `model.py`**

Cut `VendorModel`, `VendorCache`, `_text_or_empty`, `_int_or_none` and
`_decimal_or_none` out of `vendors.py` into a new `model.py` **unchanged**, then
add the six fields to `VendorModel`:

```python
    #: §15 column 38. Asked for by `filler.PROMPT`, required by
    #: `filler.REQUIRED_FIELDS`, recorded in the cache -- and dropped here until
    #: now, because there was no field to put it in.
    source_url: str = ""
    source_title: str = ""
    source_domain: str = ""
    #: §7's ladder. `UNSTATED` where the answering model was never asked, which
    #: is every entry written before this stage.
    evidence_level: str = UNSTATED
    #: §1A's permission status of the route that fetched it.
    source_status: str = "OK"
    #: §15 column 13.
    model_availability: str = ""
```

and read them in `from_json`:

```python
            source_url=_text_or_empty(raw.get("source_url")),
            source_title=_text_or_empty(raw.get("source_title")),
            source_domain=_text_or_empty(raw.get("source_domain")),
            evidence_level=_text_or_empty(raw.get("evidence_level")) or UNSTATED,
            source_status=_text_or_empty(raw.get("source_status")) or STATUSES[0],
            model_availability=_text_or_empty(raw.get("model_availability")),
```

In `vendors.py`, replace the cut block with a re-export and say why:

```python
# `VendorModel` and `VendorCache` live in `vendor.model` and are re-exported
# here. The move was forced by the 500-line rule -- this file was 832 -- and the
# re-export is so the eleven modules importing them from here do not all have to
# move for a reason that is about this file's length.
from pharma_layout.vendor.model import VendorCache, VendorModel
```

- [x] **Step 5: Run tests to verify they pass**

```bash
./.venv/bin/python -m pytest tests/test_vendor_evidence.py -q
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
wc -l src/pharma_layout/vendor/vendors.py src/pharma_layout/vendor/model.py
```

Expected: PASS, and **`vendors.py` under 500**. If it is not, the cut was too
small — `Sizing` and `units_required` go with the model, since they are what a
model's throughput is read for.

- [x] **Step 6: Run the full suite**

```bash
./.venv/bin/python -m pytest -q > /tmp/c2-t1.log 2>&1; echo "EXIT=$?"; tail -5 /tmp/c2-t1.log
```

Expected: exit 0. Eleven modules import these names; a move is exactly the
change a suite catches and a focused run does not.

- [x] **Step 7: Commit**

```bash
git add src/pharma_layout/vendor/evidence.py src/pharma_layout/vendor/model.py \
        src/pharma_layout/vendor/vendors.py tests/test_vendor_evidence.py
git commit -m "feat(vendor): §7's evidence ladder, and a model that can carry it"
```

---

### Task 2: Ask for the evidence, and refuse an answer that does not state it

**Files:**
- Modify: `src/pharma_layout/vendor/filler.py` (`PROMPT`, `REQUIRED_FIELDS`, `_parse`)
- Test: `tests/test_vendor_filler.py`

**Interfaces:**
- Consumes: `evidence.LEVELS`, `STATUSES`, `may_state_exact_model`.
- Produces: `REQUIRED_FIELDS` gains `evidence_level`, `source_title`, `model_availability`; `_parse` raises `ValueError` on a level outside §7's five and on the E1-without-a-source contradiction.

§7's rules that a gate can actually enforce, as opposed to trust:

- "A search result that merely identifies a URL or model without exposing the supporting technical content is discovery evidence only and cannot verify an exact specification." → **E1 with no `source_url` is a contradiction.**
- "Never elevate E2-E5 evidence to E1." → **a level outside the five is not a level.**
- "Never present inferred, scaled, estimated or family-level data as an exact manufacturer specification." → **E4/E5 must name what they were derived from**, which is the `source_model_reference` field the schema already has.

- [x] **Step 1: Write the failing test**

```python
class TestTheEvidenceGate:
    """§7's rules, as refusals rather than as instructions in a prompt.

    A prompt is a request and a gate is a guarantee. The model is asked for its
    evidence level in Step 3 below; this is what happens when it answers with
    one §7 does not have, or with a combination §7 forbids.
    """

    def _record(self, **overrides: object) -> dict[str, object]:
        record = {
            "rank": 1,
            "equipment_model_name": "M-1",
            "manufacturer": "Maker",
            "approx_cost_inr": 1_000_000,
            "cost_basis": "professional estimate",
            "cost_low_inr": None,
            "cost_high_inr": None,
            "market_rating": 4.0,
            "rated_capacity_display": "500 vials/hour",
            "source_url": "https://maker.test/m-1",
            "source_title": "M-1 datasheet",
            "evidence_level": "E1",
            "model_availability": "current",
            "rated_throughput_per_hour": 500,
            "throughput_unit": "vials",
            "production_units_per_hour": 500,
            "length_m": 2.0,
            "width_m": 1.0,
            "height_m": 2.0,
            "dimension_source": "manufacturer datasheet",
            "source_model_reference": "M-1",
            "service_clearance": "1.0 m all sides",
            "throughput_limited": True,
        }
        record.update(overrides)
        return record

    def _reply(self, *records: dict[str, object]) -> str:
        import json  # noqa: PLC0415

        return json.dumps(list(records))

    def test_a_level_outside_section_sevens_five_is_refused(self) -> None:
        from pharma_layout.vendor.filler import _parse  # noqa: PLC0415

        reply = self._reply(
            self._record(evidence_level="E6"), self._record(rank=2)
        )
        with pytest.raises(ValueError, match="evidence level"):
            _parse(reply)

    def test_e1_without_a_source_is_refused(self) -> None:
        """§7: a result that names a source without exposing its content "is
        discovery evidence only and cannot verify an exact specification". An
        E1 with nothing to point at is that, mislabelled."""
        from pharma_layout.vendor.filler import _parse  # noqa: PLC0415

        reply = self._reply(
            self._record(source_url=None), self._record(rank=2)
        )
        with pytest.raises(ValueError, match="E1"):
            _parse(reply)

    def test_a_comparable_model_level_must_name_what_it_compared_to(self) -> None:
        """§7: "Never present inferred, scaled, estimated or family-level data
        as an exact manufacturer specification." E4 that names no reference is
        indistinguishable from an exact claim."""
        from pharma_layout.vendor.filler import _parse  # noqa: PLC0415

        reply = self._reply(
            self._record(evidence_level="E4", source_model_reference=""),
            self._record(rank=2),
        )
        with pytest.raises(ValueError, match="E4"):
            _parse(reply)

    def test_a_well_formed_answer_passes(self) -> None:
        from pharma_layout.vendor.filler import _parse  # noqa: PLC0415

        found = _parse(self._reply(self._record(), self._record(rank=2)))
        assert [record["evidence_level"] for record in found] == ["E1", "E1"]

    def test_an_estimate_needs_no_source(self) -> None:
        """E5 is "Conservative professional engineering estimate/bound" -- it
        has no source by definition, and demanding one would make the honest
        answer the unspeakable one."""
        from pharma_layout.vendor.filler import _parse  # noqa: PLC0415

        found = _parse(
            self._reply(
                self._record(evidence_level="E5", source_url=None, source_title=""),
                self._record(rank=2),
            )
        )
        assert found[0]["evidence_level"] == "E5"


class TestThePromptAsksForIt:
    def test_it_names_every_level_the_gate_accepts(self) -> None:
        """A gate that refuses what the prompt never asked for is a gate that
        fails every answer."""
        from pharma_layout.vendor.evidence import LEVELS  # noqa: PLC0415
        from pharma_layout.vendor.filler import PROMPT  # noqa: PLC0415

        for level in LEVELS:
            assert level in PROMPT, level

    def test_it_states_the_one_way_boundary(self) -> None:
        """§7's sentence, in the prompt, because the model doing the
        classifying is the one that has to honour it."""
        from pharma_layout.vendor.filler import PROMPT  # noqa: PLC0415

        assert "never elevate" in PROMPT.casefold()
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_filler.py -q -k Evidence`
Expected: FAIL — `_parse` accepts `evidence_level="E6"` because no rule reads it.

- [x] **Step 3: Extend `REQUIRED_FIELDS` and `_parse`**

Add to `REQUIRED_FIELDS`, with the note the file's style uses:

```python
    # §7's ladder. Required rather than optional because an answer that omits
    # it is an answer whose evidence nobody can audit -- and finding that out at
    # fill time, when the question can be asked again, beats finding it out in a
    # purchase decision.
    "evidence_level",
    "source_title",
    # §15 column 13. A model a manufacturer has discontinued is a model the
    # plant cannot buy, whatever its datasheet says.
    "model_availability",
```

In `_parse`, after the existing per-record checks:

```python
        level = str(record["evidence_level"]).strip()
        if level not in LEVELS:
            msg = f"evidence level {level!r} is not one of §7's {', '.join(LEVELS)}"
            raise ValueError(msg)
        if may_state_exact_model(level) and not record.get("source_url"):
            msg = (
                "E1 states exact model evidence but names no source; §7 calls a "
                "result that only identifies a source discovery evidence, which "
                "cannot verify an exact specification"
            )
            raise ValueError(msg)
        if level in _DERIVED_LEVELS and not str(record.get("source_model_reference", "")).strip():
            msg = (
                f"{level} is derived evidence and names nothing it was derived "
                "from; §7 forbids presenting family-level or comparable data as "
                "an exact manufacturer specification"
            )
            raise ValueError(msg)
```

with, beside the other constants:

```python
#: §7's levels that state a fact about something other than the model named.
#: E4 is "Comparable model in same manufacturer/product family" and must say
#: which; E5 is an engineering bound and says so in `dimension_source`, so it is
#: not here -- demanding a reference of an estimate would make the honest answer
#: the unspeakable one.
_DERIVED_LEVELS: Final = ("E4",)
```

- [x] **Step 4: Extend the prompt**

Insert before "The operation to answer for:":

```
**Say what kind of evidence each fact rests on.** `evidence_level` is one of:

  E1  Exact manufacturer/OEM model evidence you actually retrieved -- an
      official model page, datasheet, manual or equivalent, whose content you
      read. A search result that only names or links a source is NOT E1.
  E2  Manufacturer product-family catalogue or brochure.
  E3  Authorized distributor or integrator literature traceable to the maker.
  E4  A comparable model in the same manufacturer or product family. Name that
      model in source_model_reference.
  E5  A conservative professional engineering estimate or bound.

Never elevate E2-E5 evidence to E1. If you did not read the manufacturer's own
content for the model you named, you are not at E1, and saying so costs nothing
-- the figure is still used, and it is used honestly. An E1 you cannot point at
is refused and re-asked.

source_title is what the source called itself; source_url is where it was.
Both null is correct for E5 and wrong for E1.

model_availability says whether the model is current, superseded, or
discontinued as far as you can tell. A discontinued model is a model the plant
cannot buy.
```

- [x] **Step 5: Run tests to verify they pass**

```bash
./.venv/bin/python -m pytest tests/test_vendor_filler.py -q
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
wc -l src/pharma_layout/vendor/filler.py
```

Expected: PASS. **`filler.py` was 755 lines and must not have grown past that.**
If it has, move `PROMPT` to its own module — it is a document, not code, and it
is more than a third of the file.

- [x] **Step 6: Commit**

```bash
git add src/pharma_layout/vendor/filler.py tests/test_vendor_filler.py
git commit -m "feat(vendor): ask for §7's evidence level, and refuse an answer without one"
```

---

### Task 3: §6's Research Clusters, and the migration that saves the existing cache

**Files:**
- Create: `src/pharma_layout/vendor/clusters.py`, `src/pharma_layout/vendor/migrate.py`
- Modify: `src/pharma_layout/vendor/options.py` (`context_for` becomes `cluster_for`)
- Test: `tests/test_vendor_clusters.py`, `tests/test_vendor_migrate.py`

**Interfaces:**
- Consumes: `Requirement.contact_product`, added by **Task 4 Step 0**. Do that step first — it is two lines in `matrix/plantsource.py` and both this task and Task 4 need it.
- Produces, in `clusters.py`:
  - `@dataclass(frozen=True, slots=True) class Cluster` with `category: str`, `function: str`, `sterile: str`, `contact: str`, `cleaning: str`, `containment: str`, `utilities: str`, `cleanroom: str`, `option: str`; and a `key` property
  - `cluster_of(requirement: Requirement) -> Cluster`
  - `clusters_in(source: PlantSource) -> dict[str, tuple[Requirement, ...]]` — one entry per cluster key, in first-seen order
- Produces, in `migrate.py`: `migrate(cache: Path, em2: Path, out: Path) -> MigrationReport` with `carried: int`, `stranded: tuple[str, ...]`, `unreachable: tuple[str, ...]`

§6 names the seven things that must be compatible before two requirements may
share a candidate pool: "equipment technology/function class and sterile
boundary, product-contact/MOC, cleaning/CIP/SIP, containment, utilities and
cleanroom architecture". All seven are columns Tab 1 carries, which is why the
cluster is a function of a `Requirement` and needs nothing else.

**Neither `Equipment Function` nor `Option` is an axis, and both were in an
earlier draft of this plan.** Measured against the tracked matrix: with both in,
90 requirements produced 90 clusters — no saving at all, which makes the concept
a rename of the per-requirement key.

`Equipment Function` is not a class. Step 1 writes a per-operation sentence
there — "Bulk Hold within the Intermediate Holding stage." — and §6 asks to
cluster on "equipment technology/function *class*". `Equipment Category` is what
carries that class here: 29 of them across 90 requirements.

`Option` is excluded because §6 says so outright: "Do not perform a new
discovery search merely because Option changes unless the cached pool has no
compliant candidate for that Option/Variant." Keeping it cost 87 clusters
against 29 — three times the research — to buy a safety §6 assigns to the very
next sentence: "Map the pool back to each Equipment Requirement ID and
independently test every Option/Variant against its demand and hard
requirements." The pool is shared; the per-Option test is Stage C3's hard gates,
and §9's NO COMPLIANCE DOWNGRADE is what that test enforces.

- [x] **Step 1: Write the failing test**

```python
"""Step 3 §6 -- Research Clusters.

§6 permits one candidate pool per cluster and lists seven things that must be
technically compatible before two requirements may share one. The failure this
guards is a cluster that is too coarse: a pool researched for a non-sterile
transfer skid reused for a sterile one, which is a GMP downgrade arriving as a
cache hit.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.clusters import cluster_of, clusters_in

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


class TestTheClusterSignature:
    def test_it_reads_every_axis_section_six_names(self, source) -> None:
        """§6's seven, plus the Option. A signature short of one of them merges
        two requirements §6 says to keep apart."""
        first = cluster_of(source.requirements[0])
        for axis in (
            "category",
            "function",
            "sterile",
            "contact",  # §6's "product-contact/MOC" -- material and contact both
            "cleaning",
            "containment",
            "utilities",
            "cleanroom",
            "option",
        ):
            assert hasattr(first, axis), axis

    def test_two_requirements_differing_only_in_sterility_do_not_share(
        self, source
    ) -> None:
        """The GMP downgrade §6 exists to prevent, as an equality."""
        first = source.requirements[0]
        other = replace(first, sip="Yes" if first.sip != "Yes" else "No")
        assert cluster_of(first).key != cluster_of(other).key

    def test_two_requirements_differing_only_in_name_do_share(self, source) -> None:
        """The reuse §6 exists to permit. Equipment Name is not one of §6's
        seven, and two requirements alike on all of them are one question."""
        first = source.requirements[0]
        other = replace(first, name=f"{first.name} (renamed)", rid="ER-9999")
        assert cluster_of(first).key == cluster_of(other).key


class TestTheClusterMap:
    def test_every_requirement_lands_in_exactly_one_cluster(self, source) -> None:
        found = clusters_in(source)
        placed = [r.rid for group in found.values() for r in group]
        assert sorted(placed) == sorted(r.rid for r in source.requirements)

    def test_there_are_fewer_clusters_than_requirements(self, source) -> None:
        """The whole point: §6 researches one pool per cluster, so a clustering
        that saved nothing would be a rename of the old per-requirement key."""
        found = clusters_in(source)
        assert len(found) < len(source.requirements)

    def test_the_order_is_the_registers_own(self, source) -> None:
        """A research queue is walked in order and its cost is real. Sorting it
        would make the queue a function of the strings rather than of the
        plant."""
        found = clusters_in(source)
        first = next(iter(found.values()))[0]
        assert first.rid == source.requirements[0].rid
```

with `from dataclasses import replace` at the top.

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_clusters.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.clusters'`.

- [x] **Step 3: Write `clusters.py`**

```python
"""Step 3 §6 -- Research Clusters.

§6 permits one candidate pool per cluster, and names seven things that must be
technically compatible before two requirements may share one: "equipment
technology/function class and sterile boundary, product-contact/MOC,
cleaning/CIP/SIP, containment, utilities and cleanroom architecture". All seven
are columns Tab 1 carries, so a cluster is a pure function of a `Requirement`.

**Option is the eighth axis, and that is the conservative reading.** §6 says not
to re-search merely because the Option changed. It also says to "independently
test every Option/Variant against its demand and hard requirements", and §9's
NO COMPLIANCE DOWNGRADE says a tier may change automation and not architecture.
Dropping Option would let a pool researched for one tier answer another, which
§6's own "when uncertain, keep clusters separate" forbids. The cost is cache
reuse; the alternative is a Premium answer against a Lowest-cost requirement.

This replaces `vendors.cache_key`, which folded five fields one of which was
Dosage Form -- product identity, and so a key that split one plant question into
one question per drug.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import PlantSource, Requirement

__all__ = ["Cluster", "cluster_of", "clusters_in"]


def _fold(value: str) -> str:
    """One axis reduced to the spelling the key compares it as."""
    return " ".join(value.split()).casefold()


@dataclass(frozen=True, slots=True)
class Cluster:
    """§6's compatibility signature: what two requirements must share."""

    category: str
    function: str
    sterile: str
    #: §6's "product-contact/MOC" is two facts, and both decide compatibility:
    #: what the machine is made of, and whether the product touches it. A
    #: signature carrying only the material would cluster a contact vessel with
    #: a non-contact one of the same steel.
    contact: str
    cleaning: str
    containment: str
    utilities: str
    cleanroom: str
    option: str

    @property
    def key(self) -> str:
        """One string, because the cache is a JSON file a person edits.

        A tuple key would have to be encoded, and an encoding is a thing that
        can be got wrong on the way back in -- the same reason `cache_key` gave
        for the key this replaces.
        """
        return "|".join(
            (
                self.category,
                self.function,
                self.sterile,
                self.contact,
                self.cleaning,
                self.containment,
                self.utilities,
                self.cleanroom,
                self.option,
            )
        )


def cluster_of(requirement: Requirement) -> Cluster:
    """§6's signature for one requirement."""
    return Cluster(
        category=_fold(requirement.category),
        function=_fold(requirement.function),
        sterile=_fold(requirement.sip),
        contact=_fold(f"{requirement.material} {requirement.contact_product}"),
        cleaning=_fold(requirement.cleaning),
        containment=_fold(requirement.pressure),
        utilities=_fold(requirement.utilities),
        cleanroom=_fold(requirement.grade),
        option=_fold(requirement.option),
    )


def clusters_in(source: PlantSource) -> dict[str, tuple[Requirement, ...]]:
    """Every distinct cluster, in the register's own order, with its members.

    First-seen order rather than sorted: this is a research queue, each entry
    costs a real lookup, and a queue ordered by string would be a function of
    the spellings rather than of the plant.
    """
    found: dict[str, list[Requirement]] = {}
    for requirement in source.requirements:
        found.setdefault(cluster_of(requirement).key, []).append(requirement)
    return {key: tuple(members) for key, members in found.items()}
```

- [x] **Step 4: Write the migration test**

```python
"""The one-time move of an existing cache onto §6's cluster key.

The tracked cache holds 94 answers that cost real API calls. Re-keying without
carrying them over would throw that away and make this stage cost money to
adopt, which is the kind of cost that stops a correct change from landing.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.migrate import migrate

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


@pytest.fixture
def em2(tracked_matrix: Path, tmp_path: Path) -> Path:
    return write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path


class TestItCarriesWhatItCan:
    def test_the_tracked_cache_survives(self, em2: Path, tmp_path: Path) -> None:
        """Measured, not asserted at a number: what matters is that the answers
        arrive, and the report says how many did."""
        out = tmp_path / "clustered.json"
        report = migrate(Path("artifacts_phase0_3/04_PHASE3_vendor_cache.json"), em2, out)
        assert report.carried > 0
        assert out.is_file()
        assert json.loads(out.read_text())

    def test_a_carried_entry_states_no_evidence_level(
        self, em2: Path, tmp_path: Path
    ) -> None:
        """The answering model was never asked. Stamping a level onto it would
        let it pass A4, which is the assertion that exists to catch exactly the
        fact that nobody knows where these figures came from."""
        from pharma_layout.vendor.evidence import UNSTATED  # noqa: PLC0415
        from pharma_layout.vendor.model import VendorCache  # noqa: PLC0415

        out = tmp_path / "clustered.json"
        migrate(Path("artifacts_phase0_3/04_PHASE3_vendor_cache.json"), em2, out)
        cache = VendorCache.load(out)
        models = [model for entry in cache.entries.values() for model in entry]
        assert models
        assert all(model.evidence_level == UNSTATED for model in models)

    def test_it_names_what_it_could_not_place(self, em2: Path, tmp_path: Path) -> None:
        """An entry whose old key matches no requirement of this matrix is not
        an error and is not silence either -- it is an answer for a plant this
        workbook does not describe, and the report says so."""
        out = tmp_path / "clustered.json"
        report = migrate(Path("artifacts_phase0_3/04_PHASE3_vendor_cache.json"), em2, out)
        assert isinstance(report.stranded, tuple)

    def test_it_does_not_overwrite_its_input(self, em2: Path, tmp_path: Path) -> None:
        """A migration that edits the file it reads has no undo, and this one
        cannot be re-derived: the old keys are gone once they are gone."""
        legacy = tmp_path / "legacy.json"
        legacy.write_text(
            Path("artifacts_phase0_3/04_PHASE3_vendor_cache.json").read_text()
        )
        before = legacy.read_bytes()
        migrate(legacy, em2, tmp_path / "clustered.json")
        assert legacy.read_bytes() == before
```

- [x] **Step 5: Write `migrate.py`**

```python
"""Moving an existing vendor cache onto §6's cluster key, once.

The keys either side of this are built from different things -- the old one from
five fields including Dosage Form, the new one from §6's seven compatibility
axes plus the Option -- so nothing about the key text can be converted. What
converts is the *requirement*: Stage 1's reader gives every requirement both a
cluster and, through its Source Record IDs into Tab 2, the drug-level context
the old key was built from. An entry filed under that context belongs to that
requirement's cluster.

**Nothing is invented on the way across.** An entry carried over keeps exactly
the fields it had, which for the tracked cache is nine of the twenty the schema
now names, and no evidence level at all. §16's A4 will fail on those rows, which
is the true report: the model that answered was never asked where its figures
came from, and stamping a level onto them here would manufacture the audit trail
that assertion exists to check for.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.vendor.clusters import cluster_of
from pharma_layout.vendor.options import context_for

__all__ = ["MigrationReport", "migrate"]


@dataclass(frozen=True, slots=True)
class MigrationReport:
    """What crossed, and what did not."""

    carried: int
    #: Old keys that name no requirement of this matrix -- answers for a plant
    #: this workbook does not describe.
    stranded: tuple[str, ...]
    #: Requirements whose old key the cache never held. Not a failure: they were
    #: never answered, and the fill will ask them.
    unreachable: tuple[str, ...]


def migrate(cache: Path, em2: Path, out: Path) -> MigrationReport:
    """Re-file every entry this matrix can place, and report the rest.

    Written to ``out`` rather than over ``cache``: the old keys cannot be
    re-derived once they are gone, so a migration that edits its input has no
    undo.
    """
    legacy = json.loads(cache.read_text("utf-8")) if cache.is_file() else {}
    source = read_plant(em2)

    moved: dict[str, object] = {}
    placed: set[str] = set()
    unreachable: list[str] = []
    for requirement in source.requirements:
        context = context_for(source, requirement)
        if context is None or context.key not in legacy:
            unreachable.append(requirement.rid)
            continue
        placed.add(context.key)
        moved.setdefault(cluster_of(requirement).key, legacy[context.key])

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(moved, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return MigrationReport(
        carried=len(moved),
        stranded=tuple(sorted(set(legacy) - placed)),
        unreachable=tuple(sorted(set(unreachable))),
    )
```

- [x] **Step 6: Run tests and measure the migration**

```bash
./.venv/bin/python -m pytest tests/test_vendor_clusters.py tests/test_vendor_migrate.py -q
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
```

Then measure, and put the numbers in the commit message — this is how much the
cluster key saves and how much of the paid-for cache survives:

```bash
./.venv/bin/python - <<'PY'
from pathlib import Path
import tempfile
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.clusters import clusters_in
from pharma_layout.vendor.migrate import migrate

rules = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}
out = Path(tempfile.mkdtemp())
em2 = write_release(
    combine(Path("artifacts_phase0_3/01_PHASE0_Equipment_Matrix_1.xlsx")),
    out / "em2.xlsx", rules=rules,
).path
source = read_plant(em2)
found = clusters_in(source)
print(f"requirements {len(source.requirements)} -> clusters {len(found)}")
report = migrate(Path("artifacts_phase0_3/04_PHASE3_vendor_cache.json"), em2, out / "c.json")
print(f"carried {report.carried}, stranded {len(report.stranded)}, "
      f"unreachable {len(report.unreachable)}")
PY
```

- [x] **Step 7: Commit**

```bash
git add src/pharma_layout/vendor/clusters.py src/pharma_layout/vendor/migrate.py \
        tests/test_vendor_clusters.py tests/test_vendor_migrate.py
git commit -m "feat(vendor): §6's Research Clusters, and a migration for the cache already paid for"
```

---

### Task 4: §8's research budget classes

**Files:**
- Create: `src/pharma_layout/vendor/budgets.py`
- Test: `tests/test_vendor_budgets.py`

**Interfaces:**
- Consumes: `Requirement.contact_product`, **which does not exist yet** — Step 0 adds it.
- Produces: `CLASSES: Final = ("A", "B", "C")`; `budget_of(requirement: Requirement) -> str`; `SHORTLIST: Final = 4`

- [x] **Step 0: Give `Requirement` the field §8 classifies on**

`Contact Product? (Yes/No)` is column 13 of Tab 1 (`matrix/plant.py:68`) and
Stage 1's `plantsource._FIELDS` never mapped it, so `Requirement` has no
`contact_product`. §8's Class A turns on it and §6's cluster axis needs it too —
Task 3's `cluster_of` reads it.

Add to `matrix/plantsource.py`, in `_FIELDS` beside the other GMP columns:

```python
    ("Contact Product? (Yes/No)", "contact_product"),
```

and to the `Requirement` dataclass, beside `material`:

```python
    contact_product: str
```

`tests/test_matrix_plantsource.py::TestItsColumnNamesTrackThePlantRegisterCanon`
already asserts every `_FIELDS` column name is one `PLANT_COLUMNS` carries, so a
typo in the header string fails there rather than silently yielding `""`. Run
that file before going on:

```bash
./.venv/bin/python -m pytest tests/test_matrix_plantsource.py -q
```

Expected: PASS. If the drift test fails, the header string is wrong — copy it
from `matrix/plant.py` rather than retyping it.

§8 defines three classes and what research each earns. The classification is
"facility/GMP-defining" (A), "standard process/packaging" (B), and "simple
support/non-product-contact" (C) — all three decidable from Tab 1's GMP columns.

- [x] **Step 1: Write the failing test**

```python
"""Step 3 §8 -- research budgets.

§8 spends deeper effort on equipment that defines the facility and a minimal
path on equipment that does not. The failure this guards is the flat budget:
either every requirement gets Class A's gap-resolution searches, which §8 calls
"research merely to increase citation count", or none does and a
facility-defining machine is accepted on one search.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.budgets import CLASSES, SHORTLIST, budget_of

_RULES = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}


@pytest.fixture
def source(tracked_matrix: Path, tmp_path: Path):
    em2 = write_release(combine(tracked_matrix), tmp_path / "em2.xlsx", rules=_RULES).path
    return read_plant(em2)


class TestTheClasses:
    def test_they_are_section_eights_three(self) -> None:
        assert CLASSES == ("A", "B", "C")

    def test_the_shortlist_ceiling_is_section_sevens_four(self) -> None:
        """§7: "shortlist no more than four technically plausible
        manufacturer/model families"."""
        assert SHORTLIST == 4

    def test_every_requirement_gets_one(self, source) -> None:
        assert all(budget_of(r) in CLASSES for r in source.requirements)

    def test_product_contact_in_a_graded_room_is_class_a(self, source) -> None:
        """§8's Class A is "facility/GMP-defining". A machine the product
        touches, inside a classified room, defines both."""
        first = source.requirements[0]
        defining = replace(first, contact_product="Yes", grade="Grade A", sip="Yes")
        assert budget_of(defining) == "A"

    def test_no_product_contact_and_no_grade_is_class_c(self, source) -> None:
        """§8's Class C is "simple support/non-product-contact equipment"."""
        first = source.requirements[0]
        support = replace(
            first, contact_product="No", grade="", sip="No", cip="No", cleaning=""
        )
        assert budget_of(support) == "C"

    def test_everything_else_is_class_b(self, source) -> None:
        """§8's Class B is the default, not a leftover: "standard
        process/packaging equipment"."""
        first = source.requirements[0]
        standard = replace(first, contact_product="Yes", grade="", sip="No")
        assert budget_of(standard) == "B"
```

Step 0 above is what makes `contact_product` exist. Confirm it before writing
the rest:

```bash
./.venv/bin/python -c "import dataclasses; from pharma_layout.matrix.plantsource import Requirement; print(sorted(f.name for f in dataclasses.fields(Requirement)))"
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_budgets.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.budgets'`.

- [x] **Step 3: Write `budgets.py`**

```python
"""Step 3 §8 -- how much research a requirement earns.

§8 names three classes and spends differently on each: Class A gets
gap-resolution searches so a facility-defining machine is not accepted on one
result, and Class C gets "a minimal research path" so the run does not, in §8's
words, "research merely to increase citation count".

The classification is decided from Tab 1's own GMP columns rather than from the
equipment's name, for the reason §4 gives about decomposition: a name is what
somebody called it, and the GMP architecture is what it has to satisfy.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharma_layout.matrix.plantsource import Requirement

__all__ = ["CLASSES", "SHORTLIST", "budget_of"]

#: §8's three, most research first.
CLASSES: Final[tuple[str, ...]] = ("A", "B", "C")

#: §7: "shortlist no more than four technically plausible manufacturer/model
#: families unless all fail hard gates".
SHORTLIST: Final = 4

#: What a cell says when it states a requirement rather than declining one.
_YES: Final = "y"


def _states(value: str) -> bool:
    return value.strip().casefold().startswith(_YES)


def budget_of(requirement: Requirement) -> str:
    """§8's class for one requirement.

    Class A is "facility/GMP-defining", and the two things that define a
    facility are what the product touches and what room it touches it in: a
    contact machine in a classified room drives both the containment
    architecture and the room's own grade. Sterilisation in place is the third,
    because a unit with an installed sterile circuit is one whose utilities and
    envelope the building has to carry.

    Class C is "simple support/non-product-contact": no contact, no grade, and
    nothing to clean. Everything between is Class B, which §8 describes as
    standard process and packaging equipment -- the default rather than the
    leftover.
    """
    contact = _states(requirement.contact_product)
    graded = bool(requirement.grade.strip())
    sterilised = _states(requirement.sip)
    if (contact and graded) or sterilised:
        return "A"
    if not contact and not graded and not requirement.cleaning.strip():
        return "C"
    return "B"
```

- [x] **Step 4: Run test to verify it passes**

```bash
./.venv/bin/python -m pytest tests/test_vendor_budgets.py -q
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
```

Then measure the spread, and put it in the commit message — a classifier that
puts everything in one class is a classifier that does nothing:

```bash
./.venv/bin/python - <<'PY'
from collections import Counter
from pathlib import Path
import tempfile
from pharma_layout.matrix.combine import combine
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.matrix.release import write_release
from pharma_layout.vendor.budgets import budget_of

rules = {"sip": {"cycle_equipment": []}, "em": {"grade_a_prefixes": []}}
em2 = write_release(
    combine(Path("artifacts_phase0_3/01_PHASE0_Equipment_Matrix_1.xlsx")),
    Path(tempfile.mkdtemp()) / "em2.xlsx", rules=rules,
).path
print(Counter(budget_of(r) for r in read_plant(em2).requirements))
PY
```

- [x] **Step 5: Commit**

```bash
git add src/pharma_layout/vendor/budgets.py tests/test_vendor_budgets.py
git commit -m "feat(vendor): §8's research budget classes, read off the GMP signature"
```

---

### Task 5: §1A's capability map, recorded at fill time

**Files:**
- Create: `src/pharma_layout/vendor/capability.py`
- Modify: `src/pharma_layout/vendor/filler.py` (`_entry`)
- Test: `tests/test_vendor_capability.py`

**Interfaces:**
- Produces: `@dataclass(frozen=True, slots=True) class Capability` with `safe_local: tuple[str, ...]`, `safe_research: tuple[str, ...]`, `conditional: tuple[str, ...]`, `prohibited: tuple[str, ...]`; `capability_of(transport_name: str) -> Capability`; `as_json(c: Capability) -> dict[str, list[str]]`; `from_json(raw) -> Capability`
- `filler._entry` records `"capability"` beside `"source"` and `"fetched"`.

§1A asks a run to "establish an internal capability map without invoking any
external action". Ours has one external action — the transport — and the map is
therefore a fact about which transport answered. Recorded rather than derived at
read time, because A20 asks what the run that produced these answers did, and
that run is over.

- [x] **Step 1: Write the failing test**

```python
"""Step 3 §1A -- the capability map, as a record rather than a runtime probe.

§1A asks a run to classify its tools before invoking any of them. Ours has one
tool -- the transport that answers a fill -- and the classification is therefore
a fact about that fill, not about the run that later reads its cache. Recording
it is what makes §16's A18-A20 checkable: a claim about what a run did not do is
only verifiable if the run wrote down what it did.
"""

from __future__ import annotations

import pytest

from pharma_layout.vendor.capability import (
    Capability,
    as_json,
    capability_of,
    from_json,
)


class TestTheMap:
    def test_workbook_work_is_always_safe_local(self) -> None:
        """§1A: "SAFE_LOCAL = attached-file reading, deterministic calculations
        and workbook writing available without confirmation"."""
        found = capability_of("cli")
        assert any("workbook" in item for item in found.safe_local)

    @pytest.mark.parametrize("transport", ["cli", "api"])
    def test_the_transport_that_answered_is_the_only_safe_research(
        self, transport: str
    ) -> None:
        assert capability_of(transport).safe_research == (transport,)

    def test_nothing_is_conditional_or_prohibited(self) -> None:
        """Not an omission. §1A's CONDITIONAL and PROHIBITED_INTERACTIVE are
        direct URL fetch, browser control, connectors and networked code --
        none of which this package has, and A20 asserts they are empty rather
        than trusting that they would be."""
        found = capability_of("cli")
        assert found.conditional == ()
        assert found.prohibited == ()

    def test_an_offline_fill_claims_no_research_capability(self) -> None:
        """A cache filled with no transport was not researched, and a map
        claiming otherwise would let A18 pass over answers nobody looked up."""
        assert capability_of("").safe_research == ()


class TestItSurvivesTheCache:
    def test_a_map_round_trips_through_json(self) -> None:
        """It is written into a JSON file a person edits, so the shape has to
        be one JSON has."""
        found = capability_of("api")
        assert from_json(as_json(found)) == found

    def test_a_missing_map_reads_as_no_capability_at_all(self) -> None:
        """Every entry written before this stage has none. Reading that as
        "fully permission-safe" would be the assertion grading its own
        absence."""
        assert from_json({}) == Capability((), (), (), ())
```

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_capability.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pharma_layout.vendor.capability'`.

- [x] **Step 3: Write `capability.py`**

```python
"""Step 3 §1A -- the permission-safe capability map.

§1A asks a run to classify its tools at start-up "without invoking any external
action", and to skip anything whose permission behaviour is unknown. This
package has one external action: the transport that answers a cache fill. So the
map is a fact about *that fill*, recorded in the entry it produced, rather than
something the run reading the cache can probe -- that run is over, and its
capabilities are not the reader's.

CONDITIONAL and PROHIBITED_INTERACTIVE are empty by construction rather than by
oversight. §1A lists direct URL fetch, browser control, external connectors,
networked code and installs; `filler` does none of them, and everything
downstream of the cache reaches no network at all. §16's A20 asserts they are
empty rather than assuming it, which is the difference between a control and a
claim.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

__all__ = ["Capability", "as_json", "capability_of", "from_json"]

#: §1A's SAFE_LOCAL: what this package does without asking anybody.
_LOCAL: Final[tuple[str, ...]] = (
    "attached-file reading",
    "deterministic calculation",
    "workbook writing",
)


@dataclass(frozen=True, slots=True)
class Capability:
    """§1A's four buckets, for one fill."""

    safe_local: tuple[str, ...]
    safe_research: tuple[str, ...]
    conditional: tuple[str, ...]
    prohibited: tuple[str, ...]


def capability_of(transport_name: str) -> Capability:
    """The map for a fill answered by ``transport_name``.

    An empty name is an offline fill -- no transport was passed, nothing was
    researched, and claiming a research capability would let A18 pass over
    answers nobody looked up.
    """
    named = transport_name.strip()
    return Capability(
        safe_local=_LOCAL,
        safe_research=(named,) if named else (),
        conditional=(),
        prohibited=(),
    )


def as_json(capability: Capability) -> dict[str, list[str]]:
    """The map as the cache stores it."""
    return {
        "SAFE_LOCAL": list(capability.safe_local),
        "SAFE_RESEARCH": list(capability.safe_research),
        "CONDITIONAL": list(capability.conditional),
        "PROHIBITED_INTERACTIVE": list(capability.prohibited),
    }


def from_json(raw: object) -> Capability:
    """A stored map, or an empty one where the entry predates this stage.

    Empty rather than a default that claims safety: every entry written before
    this stage has no map, and reading absence as "fully permission-safe" would
    be the assertion grading its own absence.
    """
    if not isinstance(raw, dict):
        return Capability((), (), (), ())
    return Capability(
        safe_local=tuple(raw.get("SAFE_LOCAL", ())),
        safe_research=tuple(raw.get("SAFE_RESEARCH", ())),
        conditional=tuple(raw.get("CONDITIONAL", ())),
        prohibited=tuple(raw.get("PROHIBITED_INTERACTIVE", ())),
    )
```

- [x] **Step 4: Record it in the cache entry**

In `filler._entry`, add beside `"source"` and `"fetched"`:

```python
        # §1A -- the capability map of the fill that produced this answer.
        # Recorded rather than derived at read time: A20 asks what the run that
        # produced these answers did, and that run is over by the time anything
        # reads them.
        "capability": as_json(capability_of(model_name)),
```

- [x] **Step 5: Run tests to verify they pass**

```bash
./.venv/bin/python -m pytest tests/test_vendor_capability.py tests/test_vendor_filler.py -q
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
```

- [x] **Step 6: Commit**

```bash
git add src/pharma_layout/vendor/capability.py src/pharma_layout/vendor/filler.py \
        tests/test_vendor_capability.py
git commit -m "feat(vendor): record §1A's capability map with the answers it produced"
```

---

### Task 6: Fill §15's evidence columns, and turn five assertions real

**Files:**
- Modify: `src/pharma_layout/vendor/options.py`, `assertions.py`, `runsummary.py`, `vendors.py`, `cli.py`
- Test: `tests/test_vendor_options_sheet.py`, `tests/test_vendor_assertions.py`, `tests/test_vendor_runsummary.py`

**Interfaces:**
- `options.context_for` is replaced by `cluster_for(source, requirement) -> str` returning the cluster key; `VendorCache.ranked` takes a key rather than a `Context`.
- `assertions.a4`, `a5`, `a18`, `a19`, `a20` replace their `_deferred` entries.
- `runsummary._PENDING` loses six entries, which become computed rows.

**This is the only commit in the stage that reds the suite between edits.** The
cache key changes shape, so `vendors.Context`, `contexts_in`, `missing_contexts`,
`fill_cache` and the `vendors` CLI command all move together. Do not split it.

**Columns this task fills**, leaving eighteen for C3 and C4:

| # | Column | From |
|---|---|---|
| 13 | Model Availability Status | `VendorModel.model_availability` |
| 26 | Dimension Basis | `dimension_source`, mapped onto §7's level |
| 37 | Evidence Confidence | `evidence_level` |
| 38 | Primary Manufacturer Source | `source_url`, and only where the status is `OK` |

**§15's rule on column 38 is a refusal, not a formatting note:** "A URL
discovered but not substantively accessed must not be represented as E1
verification; record it with INTERACTIVE_ACCESS_SKIPPED or SOURCE_BLOCKED in
Secondary Source / Notes and Run Summary as applicable." So a row whose
`source_status` is not `OK` writes the status into column 38, not the URL.

- [x] **Step 1: Write the failing test**

```python
class TestTheEvidenceColumns:
    """§15's four evidence columns, which Stage 1 left stating UNRESOLVED."""

    def _cache(self, key: str, **overrides: object):
        from pharma_layout.vendor.model import VendorCache, VendorModel  # noqa: PLC0415

        fields = {
            "rank": 1,
            "model": "M-1",
            "manufacturer": "Maker",
            "cost_inr": 1_000_000,
            "market_rating": Decimal("4.0"),
            "capacity_display": "500 vials/hour",
            "throughput_per_hour": Decimal(500),
            "throughput_unit": "vials",
            "production_per_hour": Decimal(500),
            "throughput_limited": True,
            "evidence_level": "E1",
            "source_url": "https://maker.test/m-1",
            "source_status": "OK",
            "model_availability": "current",
            "dimension_source": "manufacturer datasheet",
        }
        fields.update(overrides)
        first = VendorModel(**fields)
        second = replace(first, rank=2)
        return VendorCache(entries={key: [first, second]})

    def test_evidence_confidence_states_the_level(self, source) -> None:
        key = cluster_for(source, source.requirements[0])
        rows = option_rows(source, self._cache(key), config=None)
        at = OPTION_COLUMNS.index("Evidence Confidence")
        assert any(str(row[at]) == "E1" for row in rows)

    def test_a_blocked_source_is_named_rather_than_linked(self, source) -> None:
        """§15: "A URL discovered but not substantively accessed must not be
        represented as E1 verification". The column says what happened."""
        key = cluster_for(source, source.requirements[0])
        cache = self._cache(key, source_status="SOURCE_BLOCKED")
        rows = option_rows(source, cache, config=None)
        at = OPTION_COLUMNS.index("Primary Manufacturer Source")
        stated = {str(row[at]) for row in rows}
        assert "SOURCE_BLOCKED" in stated
        assert "https://maker.test/m-1" not in stated

    def test_an_uncached_requirement_still_states_unresolved(self, source) -> None:
        """The columns fill where there is evidence, not everywhere. A row with
        no cached model has no evidence level to state, and inventing one is
        what §1 forbids."""
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Evidence Confidence")
        assert all(str(row[at]) == UNRESOLVED for row in rows)


class TestTheAssertionsAreRealNow:
    def test_a4_passes_over_evidence_that_states_itself(self, source) -> None:
        """A4 PRIMARY EVIDENCE: "Every named emitted manufacturer/model has
        traceable evidence from the strongest approval-free source available"."""
        key = cluster_for(source, source.requirements[0])
        rows = option_rows(source, self._full_cache(source), config=None)
        found = {a.aid: a for a in check_all(source, rows)}
        assert found["A4"].passed, found["A4"].detail

    def test_a4_fails_over_a_legacy_cache_that_states_none(self, source) -> None:
        """The 94 tracked answers were never asked where their figures came
        from. A4 is the assertion that catches exactly that, and a migration
        that stamped a level onto them would have defeated it."""
        rows = option_rows(source, self._unstated_cache(source), config=None)
        found = {a.aid: a for a in check_all(source, rows)}
        assert not found["A4"].passed
        assert "UNSTATED" in found["A4"].detail

    def test_a5_fails_where_a_model_is_named_with_no_evidence_at_all(
        self, source
    ) -> None:
        """A5 AUTHENTICITY: "No manufacturer/model, dimension, capacity,
        clearance, cost or second choice is fabricated." A named model resting
        on nothing is the shape a fabrication takes."""
        rows = option_rows(source, self._unstated_cache(source), config=None)
        found = {a.aid: a for a in check_all(source, rows)}
        assert not found["A5"].passed

    def test_a18_to_a20_read_the_recorded_capability_map(self, source) -> None:
        """Not a probe. The run that researched is over; what it recorded is
        the only evidence of how it behaved."""
        rows = option_rows(source, self._full_cache(source), config=None)
        found = {a.aid: a for a in check_all(source, rows)}
        for aid in ("A18", "A19", "A20"):
            assert found[aid].passed, (aid, found[aid].detail)
```

with `_full_cache` and `_unstated_cache` built from `self._cache` over every
requirement's cluster key — one with `evidence_level="E1"`, one with the field
left at its `UNSTATED` default.

- [x] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_options_sheet.py tests/test_vendor_assertions.py -q`
Expected: FAIL — `cluster_for` does not exist, and A4 is still `_deferred`.

- [x] **Step 3: Re-key the cache and fill the columns**

In `vendors.py`, `Context` and `cache_key` are replaced by the cluster key:
delete both, change `contexts_in(result)` to `clusters_in(source)`, and change
`missing_contexts` to take a `PlantSource`. `VendorCache.ranked` takes
`key: str` rather than a `Context`. `filler.prompt_for` takes the cluster's
axes rather than the context's five fields — the prompt's placeholders change
name and the surrounding text does not.

In `options.py`, replace `context_for` with:

```python
def cluster_for(source: PlantSource, requirement: Requirement) -> str:
    """§6's cluster key for this requirement, and so its cache key.

    Replaces `context_for`, which reached through Source Record IDs into Tab 2
    for a Dosage Form -- product identity, and the reason one plant question was
    being asked once per drug. §6's axes are all on Tab 1, so nothing has to be
    reached for.
    """
    del source
    return cluster_of(requirement).key
```

and fill the four columns:

```python
            "Model Availability Status": _sourced(
                None if model is None else model.model_availability
            ),
            "Evidence Confidence": _sourced(
                None if model is None else model.evidence_level
            ),
            "Dimension Basis": _sourced(
                None if model is None else model.dimension_source
            ),
            "Primary Manufacturer Source": _source_cell(model),
```

with:

```python
def _source_cell(model: VendorModel | None) -> str:
    """§15 column 38 -- the source, or what stopped it being one.

    §15: "A URL discovered but not substantively accessed must not be
    represented as E1 verification; record it with INTERACTIVE_ACCESS_SKIPPED or
    SOURCE_BLOCKED". So a row whose fetch was skipped or blocked states the
    status here rather than the address: a link a reader would follow and find
    nothing behind is worse than a word saying nobody followed it.
    """
    if model is None:
        return UNRESOLVED
    if model.source_status != STATUSES[0]:
        return model.source_status
    return model.source_url or UNRESOLVED
```

- [x] **Step 4: Make the five assertions real**

Replace the `_deferred` entries in `assertions._CHECKS` with:

```python
def a4(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A4 PRIMARY EVIDENCE -- every emitted model states where it came from."""
    at = _at("Evidence Confidence")
    named = _at("Equipment Model Name")
    unstated = [
        str(row[named])
        for row in rows
        if str(row[named]) not in (UNRESOLVED, "") and str(row[at]) in (UNSTATED, UNRESOLVED)
    ]
    if unstated:
        return False, (
            f"{len(unstated)} emitted model(s) state {UNSTATED} evidence, the first "
            f"being {unstated[0]!r}; §7 requires the strongest approval-free source "
            "available to be named."
        )
    return True, ""


def a5(_source: PlantSource, rows: Sequence[Sequence[object]]) -> Result:
    """A5 AUTHENTICITY -- nothing named rests on nothing.

    §7's boundary as a check: E1 claims exact model evidence, so a row at E1
    with no source is the fabrication A5 names -- an exact fact with nothing
    behind it.
    """
    level, source_at = _at("Evidence Confidence"), _at("Primary Manufacturer Source")
    bare = [
        row
        for row in rows
        if may_state_exact_model(str(row[level]))
        and str(row[source_at]) in (UNRESOLVED, "", *STATUSES[1:])
    ]
    if bare:
        return False, (
            f"{len(bare)} row(s) claim E1 exact-model evidence and name no reachable "
            "source; §7 calls that discovery evidence, which cannot verify a "
            "specification."
        )
    return True, ""
```

and A18/A19/A20 reading the recorded capability map through the cache. Their
detail lines name what the map said, so a failure is diagnosable from the
Run Summary alone.

- [x] **Step 5: Compute six Run Summary items**

Remove from `runsummary._PENDING`: capability mode, approval-free searches,
accessible source retrievals, canonical domains, research-budget extensions, and
the `INTERACTIVE_ACCESS_SKIPPED / TOOL_ACTION_SKIPPED / SOURCE_BLOCKED events`
row. Compute each from the cache's recorded statuses and the cluster map. Keep
the remaining seven exactly as they are — they are C3's and C4's.

- [x] **Step 6: Add `vendors --migrate-cache`**

```python
    migrate_group = vendors.add_argument_group("cache migration")
    migrate_group.add_argument(
        "--migrate-cache",
        type=Path,
        metavar="FILE",
        help="re-file an existing cache onto §6's cluster key and write it here",
    )
```

running `migrate.migrate` and printing the report's three counts. A separate
flag rather than an automatic upgrade on read: it rewrites a file that cost real
money to fill, and the old keys cannot be re-derived once they are gone.

- [x] **Step 7: Run the suite and the chain**

```bash
./.venv/bin/python -m pytest -q > /tmp/c2-t6.log 2>&1; echo "EXIT=$?"; grep -cE "^FAILED" /tmp/c2-t6.log
./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
./.venv/bin/pharmalayout run artifacts_phase0_3/00_INPUT_drugs.xlsx --out /tmp/c2 --option "1 - Premium"
```

Expected: all pass; the chain completes; `/tmp/c2/Vendor_List.xlsx` opens with
`Vendor Options` and `Run Summary`, and its Run Summary reports **14 passed,
7 failed** where Stage 1 reported 9 and 12.

Tests asserting the old `Context` shape must be **updated, not deleted** — a test
that built a five-field context was testing something real, and its replacement
should assert the cluster axis that took its place.

- [x] **Step 8: Commit**

```bash
git add src/pharma_layout tests
git commit -m "feat(vendor): state §7's evidence on the sheet, and check A4, A5, A18-A20"
```

---

## Verification, end to end

```bash
./.venv/bin/python -m pytest -q
./.venv/bin/python -m ruff check src tests
./.venv/bin/python -m mypy src
./.venv/bin/pharmalayout vendors artifacts_phase0_3/02_PHASE1_Equipment_Matrix_2.xlsx \
  --migrate-cache /tmp/clustered.json --cache artifacts_phase0_3/04_PHASE3_vendor_cache.json
./.venv/bin/pharmalayout run artifacts_phase0_3/00_INPUT_drugs.xlsx --out /tmp/c2 --option "1 - Premium"
```

Then over the written workbook:

```bash
./.venv/bin/python - <<'PY'
from openpyxl import load_workbook
from pharma_layout.vendor.options import OPTION_COLUMNS, UNRESOLVED
book = load_workbook("/tmp/c2/Vendor_List.xlsx", data_only=True)
rows = [r for r in book["Vendor Options"].iter_rows(min_row=2, values_only=True) if any(r)]
for column in ("Evidence Confidence", "Primary Manufacturer Source",
               "Model Availability Status", "Dimension Basis"):
    at = OPTION_COLUMNS.index(column)
    filled = sum(1 for r in rows if str(r[at]) != UNRESOLVED)
    print(f"  {filled:>4}/{len(rows)}  {column}")
summary = {str(r[0]): str(r[1]) for r in book["Run Summary"].iter_rows(values_only=True) if r and r[0]}
print("\nassertions:", summary.get("Assertion results"))
book.close()
PY
```

Expected: the four columns filled wherever the cache holds an answer, and
`14 passed, 7 failed`. On the **migrated legacy cache** the evidence columns
state `UNSTATED` and A4/A5 fail — that is the correct report, not a regression:
those 94 answers were never asked where their figures came from.

---

## Risks

- **Task 6 reds the suite mid-flight.** The cache key changes shape and five
  modules move with it. Budget for `tests/test_vendor_list.py`,
  `tests/test_vendor_filler.py`, `tests/test_cli.py` and
  `tests/test_vendor_options_sheet.py`.
- **The migration's carry rate is unknown until Task 3 Step 6 runs.** Stage 1
  measured 100% on the old key; the cluster key is coarser on seven axes and
  finer on none, so it should carry everything — but "should" is not a
  measurement, and the number goes in the commit message.
- **A4 and A5 will fail on the tracked cache after this stage lands**, and that
  is the intended outcome. Anyone reading the Run Summary needs to understand
  that `UNSTATED` means "nobody asked", not "the tool broke". The assertion's
  own detail line says so; the risk is that a reader sees a red and stops there.
- **`filler.py` and `vendors.py` are both over 500 lines before this stage
  starts.** Task 1 must bring `vendors.py` under, and Task 2 must not push
  `filler.py` further over. If either fails, the extraction is the fix and it
  belongs in that task, not in a follow-up.

## What this stage does not do

It does not classify requirement structures (§4), apply the eleven hard GMP
gates (§9), rank (§13), reconcile capacity units (§10), compute the installed
envelope (§11), or decide Facility Use Status (§12) or the configuration release
gate (§14). Those are Stages C3 and C4, and seven of §16's assertions keep
failing by name until they land — which is what makes the remaining scope
visible in the artifact rather than only in this document.
