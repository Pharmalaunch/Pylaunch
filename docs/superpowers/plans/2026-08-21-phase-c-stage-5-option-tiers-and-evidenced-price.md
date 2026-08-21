# Phase C Stage 5 — Option-differentiated sourcing, and a price you can add up

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Premium, Budget and Lowest-cost stop returning the same machine at the same price. Each Option is researched against the automation architecture Tab 1 states for it, priced from the market tier that actually sells that machine, and totalled from one defensible figure per row — so a reader can add the column up and say where every number came from.

**Architecture:** §6's Research Cluster has seven axes and automation is not one of them, so all three Options of a requirement share one pool and one price. Measured: every one of the 29 clusters spans all three automation levels, and all three Options total an identical ₹293.99 Cr. This stage adds automation as the eighth axis, states it in the prompt so the answer is grounded in it, and directs the price search at the market tier that publishes for that tier. Nothing about the offline boundary changes: `filler.py` still does all fetching, `vendors.py` still opens no socket, and the workbook is still a deterministic read of a cached snapshot.

**Tech Stack:** Python 3.12, openpyxl, pytest, ruff, mypy. No new dependencies.

**Spec:** `docs/scripts/step-3-vendor-listing.md` §6, §7, §9 (NO COMPLIANCE DOWNGRADE), §13, §15 (columns 18 and 35). Stage C4's plan is `docs/superpowers/plans/2026-08-21-phase-c-stage-4-capacity-envelope-release.md`.

---

## Where this sits

| Stage | Sections | State |
|---|---|---|
| C1–C4 | §1–§19, §16's twenty-one assertions | **Complete** — 21 passed, 0 failed |
| **C5 (this plan)** | §6's key, §7's price evidence, §13's Option delta | this plan |

C4 finished the *spec*: all 42 columns state a value and all 21 assertions are real. This stage fixes a **correctness defect the spec conformance did not catch** — the Option column is decorative, because the research key ignores the one field that distinguishes the three tiers.

---

## Global Constraints

- Every source file stays under **500 lines**. `vendor/options_report.py` is 534 and has been over since before C3 — do not touch it. `tests/test_ingest_sources.py` is 628, likewise.
- TDD is not optional: the failing test is written and **seen to fail** before the implementation.
- **Every assertion must be falsifiable.** C4's Task 1 review found two tests asserting a substring of an unconditional literal; they could not fail and a Critical defect shipped green behind them. Where a test asserts on generated prose, assert model-specific figures.
- Conventional commits. **Never** add a `Co-Authored-By` trailer.
- `ruff check src tests` and `mypy src` clean before every commit. Do **not** run `ruff format`; `ruff check --fix` for import order is fine.
- The `str(x or y)` idiom is banned repo-wide (AST-checked).
- **`vendor/vendors.py`, `vendor/options.py` and everything the chain imports reach no network.** Only `vendor/filler.py` does. This stage adds no new network surface — it changes what `filler.py` asks for.
- A new config value needs all five: `config/packs/lut.schema.json`, `lut-v2.0.json`, `assumptions.json`, plus regenerated `docs/CONFIG.md` and `docs/ASSUMPTIONS.md`. Match the 237 sibling entries' format exactly, `review_status` included.

---

## Six facts measured before this plan was written

**1. All three Options cost exactly the same, to the rupee.** Choice 1 rows × quantity, from the searched cache:

| Option | Machines | Total |
|---|---|---|
| 1 - Premium | 30 | ₹293.99 Cr |
| 2 - Budget | 30 | ₹293.99 Cr |
| 3 - Lowest-cost | 30 | ₹293.99 Cr |

**2. Tab 1 does distinguish them; the cluster key throws it away.** Automation Level per Option: Premium `Fully Automated` ×30; Budget `Semi-Automated (PLC-Assisted / RABS)` ×27 + `Manual` ×3; Lowest-cost `Manual (Operator-Controlled)` ×27 + `Semi-Automated` ×3. `Cluster` has seven axes — category, sterile, contact, cleaning, containment, utilities, cleanroom — and automation is absent, so `cluster_of(premium).key == cluster_of(lowest).key`.

**3. Every cluster splits three ways; none survives the migration.**

```bash
./.venv/bin/python -c "
from collections import Counter, defaultdict; from pathlib import Path
from pharma_layout.matrix.plantsource import read_plant
from pharma_layout.vendor.clusters import cluster_of
s = read_plant(Path('/tmp/c4/Equipment_Matrix_2.xlsx'))
old = defaultdict(set)
for r in s.requirements: old[cluster_of(r).key].add(' '.join(r.automation.split()).casefold())
print('old', len(old), '-> new', sum(len(v) for v in old.values()))
print('levels per cluster', dict(Counter(len(v) for v in old.values())))"
```

Expected: `old 29 -> new 87`, `{3: 29}`. **Zero clusters keep their answer**, which decides what the migration can honestly do (see below).

**4. §9's automation gate currently compares nothing.** `prompt.py` states eight facts about the operation and automation is not among them, and `gates.py` never reads `requirement.automation` — the verdict is `model.supports_automation`, formed without the demand. A gate that cannot fail on a mismatch.

**5. Prices are published, but by tier.** Measured live:

| Source | Priced listings |
|---|---|
| IndiaMART, one category page | **28 of 28**, e.g. Riddhi Pharma ₹6,50,000; Pharmagate ₹30,00,000; Radiant ₹1,50,00,000 |
| TradeIndia | figures stated, e.g. S V Scientific downflow booth ₹25,00,000 |
| Exapro (used, EU) | **3 of 31** — Terruzzi €21,500; SERAIL €71,000; CHRIST €14,500 |
| Machinio, Federal Equipment, Aaron | ~0 — "Request Price" |
| Esco, Syntegon (new OEM) | 0 — the Esco page offers a quote request and 420+ dimensional variants |

**A price and a model must come from the same tier.** A ₹6,00,000 IndiaMART filler is not a Bausch+Ströbel line; attaching one to the other is the fabrication §1 forbids.

**6. The supplied reference proves the target and disproves the price ceiling.** `Step_3_Vendor_Model_Choice_Matri.xlsx`, 252 rows:
- Options **do** differ, by automation — ER-0001 gets a stacker crane at Option 1, mobile racking at Option 2, adjustable racking at Option 3, with Automation reading "Automated/BMS-integrated" against "manual material handling".
- 228 of 252 rows carry a real manufacturer URL (90%); ours carries 26 of 58 models (45%).
- **Every one of its 252 cost cells reads `NOT RETRIEVED - no approval-free price evidence obtained`** — one distinct value in the entire column. So the differentiation is achievable and the tier-1 price ceiling is real; our estimate-plus-band is already better than the reference on price, and must not regress to match it.

---

## The migration question, settled

29 old entries map to 87 new keys and **not one maps cleanly**, because every cluster spans all three automation levels. Three readings were considered:

| Reading | Verdict |
|---|---|
| Copy each answer into its three new keys as answered | **Rejected.** The question never mentioned automation, so assigning "Esco Isoclean Downflow Booth" to the Fully Automated key invents a verdict — the defect C3 and C4 spent six commits removing. |
| Discard the cache and re-fill 87 from nothing | **Rejected.** It throws away model names, dimensions and clearances that are largely automation-independent and were paid for twice. |
| Copy as a **candidate**, force `supports_automation` to `unknown`, flag the entry | **Taken.** §9's gate then returns `HARD_GATE_UNRESOLVED` rather than passing on an ungrounded verdict, the row is withheld, and `--fill` tops up only what is flagged. |

**The visible consequence is that the sheet drops back to nothing released until a re-fill**, exactly as it did after C2's evidence migration, and for the same reason: the answers on hand do not address the question now being asked.

---

## File Structure

| File | Responsibility | Δ |
|---|---|---|
| `vendor/clusters.py` | `Cluster` gains `automation`; docstring records why | +40 |
| `vendor/migrate.py` | 7-axis → 8-axis migration, flagging every copy | +70 |
| `vendor/prompt.py` | states the automation demand; names the price sources per tier | +55 |
| `vendor/model.py` | `COST_BASES`, `SOURCED_BASES`, `price_source_url`, `market_tier`, `automation_stated` | +55 |
| `vendor/reply.py` | refuses a published-price claim with no URL | +30 |
| `vendor/cells.py` | column 35 states one figure; column 18 states §13's delta | +45 |
| `vendor/gmpchecks.py` | `a5` gains the price-tier check | +35 |
| `config/packs/*` | `vocab.market_tiers` | +1 value |

---

## Task ordering, and why

The key first, because everything downstream is keyed on it and the migration has to run before any fill. The prompt second, because an 87-cluster key that still asks the old eight-fact question triples the spend for nothing — **axis and prompt land together or the stage is worse than not doing it**. Price evidence third. §13's delta fourth. Assertions last.

---

### Task 1: §6's eighth axis, and the migration that refuses to pretend

**Files:**
- Modify: `src/pharma_layout/vendor/clusters.py`, `src/pharma_layout/vendor/migrate.py`, `src/pharma_layout/vendor/model.py`
- Test: `tests/test_vendor_clusters.py`, `tests/test_vendor_migrate.py`

**Interfaces:**
- Produces: `Cluster.automation: str` as the eighth field and eighth key segment; `migrate.migrate` handling a 7-segment cache into an 8-segment one; `VendorModel.automation_stated: bool = False`.
- Consumes: nothing from later tasks.

**Why automation is an axis when Option is not.** `clusters.py` argues at length that Option must stay out of the key, and that argument is right and must survive: Option is a commercial label, and §6 says "Do not perform a new discovery search merely because Option changes." **Automation is not a label — it is a technical property of the machine**, stated independently on every Tab 1 row, and §6's very next clause is the escape hatch: "unless the cached pool has no compliant candidate for that Option/Variant." A manual downflow booth and a fully automated one are different products, so a pool holding only one of them has no candidate for the other. Add the note to the module docstring beside the Option argument, or the next reader will read the two as contradictory.

**The migration cannot carry an answer forward as answered.** Measured fact 3: every one of 29 clusters spans all three automation levels, so no old entry maps cleanly. Each is copied to all three new keys with `automation_stated: false`, and Task 2's parse forces `supports_automation` to `unknown` on any such entry — §9's gate then reports `HARD_GATE_UNRESOLVED` and the row is withheld rather than released on a verdict nobody gave.

- [ ] **Step 1: Write the failing test**

```python
class TestTheEighthAxis:
    """§6's seven axes decide GMP compatibility; automation decides which
    machine. Option stays out -- it is a commercial label -- and this does not,
    because Tab 1 states it as a technical requirement on every row."""

    def test_the_signature_carries_automation(self, source) -> None:
        assert hasattr(cluster_of(source.requirements[0]), "automation")

    def test_two_requirements_differing_only_in_automation_do_not_share(
        self, source
    ) -> None:
        """The whole point of the stage, as an equality."""
        first = source.requirements[0]
        other = replace(first, automation="Manual (Operator-Controlled)")
        assert cluster_of(first).key != cluster_of(other).key

    def test_option_still_does_not_split_a_cluster(self, source) -> None:
        """§6: "Do not perform a new discovery search merely because Option
        changes." Two requirements alike but for the Option label share a pool."""
        first = source.requirements[0]
        other = replace(first, option="3 - Lowest-cost")
        assert cluster_of(first).key == cluster_of(other).key

    def test_the_tracked_register_splits_29_into_87(self, source) -> None:
        """Measured. A different number means the fold changed shape."""
        assert len(clusters_in(source)) == 87


class TestTheMigrationDoesNotPretend:
    def test_one_legacy_entry_reaches_all_three_new_keys(self, tmp_path) -> None:
        report = _migrate_legacy(tmp_path)
        assert report.carried == 87

    def test_every_carried_entry_is_flagged_unstated(self, tmp_path) -> None:
        """The question that produced these answers never mentioned automation,
        so none of them is an answer to the question now being asked."""
        cache = _migrate_legacy(tmp_path)
        for entry in cache.entries.values():
            assert all(model.automation_stated is False for model in entry)

    def test_a_carried_entry_gates_unresolved(self, tmp_path, sterile) -> None:
        """The consequence that makes the flag worth having: §9 withholds it."""
        cache = _migrate_legacy(tmp_path)
        model = next(iter(cache.entries.values()))[0]
        report = gate_report(sterile, model, structure="SINGLE", sizing=_sizing())
        assert report.of("automation / data integrity").outcome == "UNRESOLVED"

    def test_the_physical_facts_survive(self, tmp_path) -> None:
        """Dimensions and clearances are the least automation-dependent facts
        in the entry, and were paid for twice. Discarding them would make the
        migration a deletion with extra steps."""
        cache = _migrate_legacy(tmp_path)
        model = next(iter(cache.entries.values()))[0]
        assert model.length_m is not None
        assert model.service_clearance
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_clusters.py -k Eighth -q`
Expected: FAIL — `AttributeError: 'Cluster' object has no attribute 'automation'`

- [ ] **Step 3: Add the axis**

In `clusters.py`, an eighth field on `Cluster` after `cleanroom`, an eighth segment in `key`, and `automation=_fold(requirement.automation)` in `cluster_of`. Then the docstring note, beside the existing Option argument:

```python
**Automation is an axis; Option is not, and the two are not in tension.**
Option is a commercial label and §6 says not to re-search for one. Automation
is a technical property Tab 1 states on every row, and §6's own next clause is
the reason it belongs here: a pool may be reused across Options "unless the
cached pool has no compliant candidate for that Option/Variant". A manual
downflow booth is not a fully automated one, so a pool holding one has no
candidate for the other -- which is the exception, not a violation of the rule.
Measured on the tracked register: 29 clusters become 87, every one of the 29
spanning all three automation levels, and all three Options previously totalled
an identical Rs 293.99 Cr.
```

- [ ] **Step 4: Write the migration**

`migrate.migrate` already folds a legacy key and merges contributing clusters. Extend it so a 7-segment key expands to every 8-segment key the register derives from it, and every copied model record gains `"automation_stated": false`. Add `automation_stated: bool = False` to `VendorModel` and parse it in `from_json`.

The report gains a line naming the expansion, because a reader seeing 29 entries become 87 needs to know none of them was re-researched:

```python
    print(f"  {report.carried} entry(ies) carried as candidates from "
          f"{report.sources} legacy cluster(s); none carries an automation "
          f"verdict -- re-run with --fill to answer them.")
```

- [ ] **Step 5: Run tests, measure, commit**

```bash
./.venv/bin/python -m pytest -q && ./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
./.venv/bin/pharmalayout vendors /tmp/c4/Equipment_Matrix_2.xlsx \
  --cache artifacts_phase0_3/04_PHASE3_vendor_cache.clustered.json \
  --migrate-cache /tmp/c5-cache.json
```

Expected: 29 → 87, every entry flagged. Put both counts in the commit message.

```bash
git add src/pharma_layout tests
git commit -m "feat(vendor): §6 gains automation as its eighth axis, and a migration that flags what it carries"
```

---

### Task 2: State the automation demand, and name where a price lives

**Files:**
- Modify: `src/pharma_layout/vendor/prompt.py`, `src/pharma_layout/vendor/filler.py` (`prompt_for`), `src/pharma_layout/vendor/reply.py`
- Test: `tests/test_vendor_support.py`, `tests/test_vendor_filler.py`

**Interfaces:**
- Produces: `PROMPT` stating `{automation}` and a price-source section; `reply.parse` refusing `cost_basis` of `published list price` or `used market listing` without a `price_source_url`.
- Consumes: Task 1's `Cluster.automation`.
- New model field: `price_source_url: str = ""`, `market_tier: str = ""`.

**Without this task Task 1 makes things worse.** 87 clusters asking the same eight-fact question is three times the spend for the same answers. The prompt must state the automation architecture, and the answer must be *for* it.

**The price search is the second half, and its rule is one sentence: a price and a model must come from the same market tier.** Measured fact 5 — Indian domestic suppliers publish nearly everything, EU used marketplaces publish about one listing in ten, and tier-1 OEMs publish nothing. So the prompt names the sources and forbids the cross-tier substitution:

```
**Where to look for a price, and what you may claim from it.**

Search in this order and stop at the first that gives a real figure for *this
model or its direct equivalent*:

1. The manufacturer's own site or a distributor that lists a figure.
2. For Indian-market equipment: IndiaMART, TradeIndia, ExportersIndia. These
   publish INR figures against a named supplier for most listings.
3. For imported/used equipment: Exapro, EquipNet, Machinio, LabX. Roughly one
   listing in ten states a figure; the rest say "price on request".
4. If none gives a figure, a professional estimate -- which is the honest and
   most common answer for tier-1 OEM equipment.

`cost_basis` must be one of: published list price | distributor listing | used
market listing | quotation | comparable model | professional estimate.

**A price and a model must come from the same market tier.** A Rs 6,00,000
Indian vial filler is not a Bausch+Stroebel line. If the only figure you can
find is for a different tier of machine, do NOT put it on this model -- either
name the machine that figure belongs to as the model, or state a professional
estimate for the model you named. Attaching a real price to the wrong machine
is worse than estimating, because it looks checked.

`price_source_url` is REQUIRED whenever cost_basis is "published list price",
"distributor listing" or "used market listing". No URL, no claim.

`market_tier`: indian domestic | international oem | used/refurbished.
```

- [ ] **Step 1: Write the failing test**

```python
class TestThePromptStatesAutomation:
    def test_it_names_the_automation_demand(self, source) -> None:
        cluster = cluster_of(replace(source.requirements[0],
                                     automation="Fully Automated"))
        assert "Fully Automated" in prompt_for(cluster)

    def test_two_automation_levels_produce_different_prompts(self, source) -> None:
        first = source.requirements[0]
        a = prompt_for(cluster_of(replace(first, automation="Fully Automated")))
        b = prompt_for(cluster_of(replace(first, automation="Manual (Operator-Controlled)")))
        assert a != b


class TestThePromptNamesPriceSources:
    def test_it_names_the_indian_sources(self) -> None:
        for source in ("IndiaMART", "TradeIndia"):
            assert source in PROMPT, source

    def test_it_names_the_used_marketplaces(self) -> None:
        for source in ("Exapro", "EquipNet"):
            assert source in PROMPT, source

    def test_it_forbids_the_cross_tier_substitution(self) -> None:
        """The one rule that keeps a real price off the wrong machine."""
        assert "same market tier" in PROMPT
        assert "worse than estimating" in PROMPT


class TestAPriceClaimNeedsItsUrl:
    @pytest.mark.parametrize(
        "basis", ["published list price", "distributor listing", "used market listing"]
    )
    def test_a_sourced_basis_without_a_url_is_refused(self, basis: str) -> None:
        with pytest.raises(ValueError, match="price_source_url"):
            parse(_reply(_record(cost_basis=basis, price_source_url=None)))

    def test_an_estimate_needs_no_url(self) -> None:
        found = parse(_reply(_record(cost_basis="professional estimate",
                                     price_source_url=None), _record(rank=2)))
        assert found[0]["cost_basis"] == "professional estimate"

    def test_a_sourced_basis_with_a_url_passes(self) -> None:
        found = parse(_reply(
            _record(cost_basis="published list price",
                    price_source_url="https://www.indiamart.com/proddetail/x"),
            _record(rank=2)))
        assert found[0]["price_source_url"].startswith("https://")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_support.py -k "Automation or Price" -q`
Expected: FAIL — `Fully Automated` absent from the prompt.

- [ ] **Step 3: Extend the prompt and the parse**

Add `{automation}` to `PROMPT`'s "equipment to answer for" block as
`Automation / control:        {automation}`, fill it from `cluster.automation`
in `prompt_for`, add the price-source section above, and add
`price_source_url` and `market_tier` to the JSON schema block.

In `reply.parse`, beside the existing E1-needs-a-source check:

```python
        basis = str(record.get("cost_basis", "")).strip().casefold()
        if basis in SOURCED_BASES and not str(record.get("price_source_url", "")).strip():
            msg = (
                f"cost_basis {basis!r} claims a published figure but names no "
                "price_source_url; §7 forbids presenting an estimate as a price"
            )
            raise ValueError(msg)
```

`price_source_url` joins `REQUIRED_FIELDS`; `market_tier` does not — an
unknown tier is a legitimate answer and forcing one would invent it.

- [ ] **Step 4: Run tests and commit**

```bash
./.venv/bin/python -m pytest -q && ./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
git add src/pharma_layout tests
git commit -m "feat(vendor): ask against the stated automation, and name where a price may be claimed from"
```

---

### Task 3: One figure per row, labelled by how good it is

**Files:**
- Modify: `src/pharma_layout/vendor/cells.py` (`_cost` moves here from `options.py`), `src/pharma_layout/vendor/options.py`
- Test: `tests/test_vendor_options_sheet.py`

**Interfaces:**
- Produces: `cells.cost_cell(model) -> object` returning **one integer**, and `cells.cost_note(model) -> str` for the band and basis.
- Consumes: Task 2's `cost_basis`, `price_source_url`.

**The column is unaddable today and that is the whole complaint.** `_cost`
returns `f"{low}-{high}"` whenever a band exists, so column 35 reads
`900000-2500000` and no one can total it. The cache already holds
`cost_inr` — a single best estimate — alongside the band. The fix is to state
the point figure in the money column and move the band to the note.

**The basis must travel with the figure.** A published IndiaMART price and a
professional estimate are both integers and a reader summing them deserves to
know which is which. §15 gives no separate column, so the note carries it and
`Secondary Source / Notes` already exists for exactly this.

```python
def cost_cell(model: VendorModel | None) -> object:
    """§15 column 35 -- one figure, so the column can be added up.

    The band went to `cost_note`. A cell reading "900000-2500000" is not a cost;
    it is two costs and an invitation to pick one, and a plant total built from
    such a column cannot be defended line by line.
    """
    return UNRESOLVED if model is None else model.cost_inr


def cost_note(model: VendorModel | None) -> str:
    """The band, the basis, and the URL where the basis claims one.

    Stated beside the figure rather than instead of it: a reader summing the
    column needs one number, and a reader challenging the sum needs to know
    which lines are published prices and which are estimates.
    """
    if model is None:
        return ""
    parts = [f"basis: {model.cost_basis}"]
    if model.cost_low_inr is not None and model.cost_high_inr is not None:
        parts.append(f"band {model.cost_low_inr:,}-{model.cost_high_inr:,} INR")
    if model.price_source_url:
        parts.append(model.price_source_url)
    if model.market_tier:
        parts.append(f"tier: {model.market_tier}")
    return "; ".join(parts) + ". "
```

- [ ] **Step 1: Write the failing test**

```python
class TestTheCostColumnIsAddable:
    def test_it_states_one_integer_not_a_range(self, source) -> None:
        rows = self._rows_with(source, _priced_model(cost_inr=1_250_000,
                                                     cost_low_inr=900_000,
                                                     cost_high_inr=2_500_000))
        at = OPTION_COLUMNS.index("Indicative Equipment Cost INR / Range")
        assert all(isinstance(row[at], int) for row in rows)
        assert {row[at] for row in rows} == {1_250_000}

    def test_the_column_totals(self, source) -> None:
        """The property the whole task exists for."""
        rows = self._rows_with(source, _priced_model(cost_inr=1_000_000))
        at = OPTION_COLUMNS.index("Indicative Equipment Cost INR / Range")
        priced = [row[at] for row in rows if isinstance(row[at], int)]
        assert sum(priced) == 1_000_000 * len(priced)

    def test_the_band_survives_in_the_note(self, source) -> None:
        rows = self._rows_with(source, _priced_model(cost_low_inr=900_000,
                                                     cost_high_inr=2_500_000))
        at = OPTION_COLUMNS.index("Secondary Source / Notes")
        assert "900,000-2,500,000" in str(rows[0][at])

    def test_the_basis_travels_with_the_figure(self, source) -> None:
        """A published price and an estimate are both integers; a reader summing
        them has to be able to tell which is which."""
        rows = self._rows_with(source, _priced_model(cost_basis="published list price"))
        at = OPTION_COLUMNS.index("Secondary Source / Notes")
        assert "published list price" in str(rows[0][at])

    def test_a_sourced_price_shows_its_url(self, source) -> None:
        rows = self._rows_with(source, _priced_model(
            cost_basis="published list price",
            price_source_url="https://www.indiamart.com/proddetail/x"))
        at = OPTION_COLUMNS.index("Secondary Source / Notes")
        assert "indiamart.com" in str(rows[0][at])

    def test_no_model_still_says_unresolved(self, source) -> None:
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Indicative Equipment Cost INR / Range")
        assert all(str(row[at]) == UNRESOLVED for row in rows)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_options_sheet.py -k Addable -q`
Expected: FAIL — the cell is the string `"900000-2500000"`, not an int.

- [ ] **Step 3: Move `_cost` to `cells.py` as `cost_cell`/`cost_note`**

`options.py` is 454 lines and `cells.py` is 90 — the move keeps `options.py`
under budget and puts the renderer with its siblings. Wire `cost_note` into the
`Secondary Source / Notes` join, before `_notes`.

- [ ] **Step 4: Run tests, measure the totals, commit**

```bash
./.venv/bin/python -m pytest -q && ./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
```

Then over the workbook, the check this task exists to make possible:

```bash
./.venv/bin/python - <<'PY'
from collections import defaultdict
from openpyxl import load_workbook
from pharma_layout.vendor.options import OPTION_COLUMNS
book = load_workbook("/tmp/c5/Vendor_List.xlsx", data_only=True)
I = {c: OPTION_COLUMNS.index(c) for c in
     ("Option", "Choice", "Number of Equipment Required",
      "Indicative Equipment Cost INR / Range")}
rows = [r for r in book["Vendor Options"].iter_rows(min_row=2, values_only=True) if any(r)]
for option in sorted({str(r[I["Option"]]) for r in rows}):
    picked = [r for r in rows if str(r[I["Option"]]) == option
              and str(r[I["Choice"]]) == "1"]
    total = sum(r[I["Indicative Equipment Cost INR / Range"]]
                * int(str(r[I["Number of Equipment Required"]]))
                for r in picked
                if isinstance(r[I["Indicative Equipment Cost INR / Range"]], int)
                and str(r[I["Number of Equipment Required"]]).isdigit())
    print(f"{option:<16} {len(picked):>3} machines   Rs {total / 1e7:>8,.2f} Cr")
book.close()
PY
```

Expected **after a re-fill**: three *different* totals, Premium highest and
Lowest-cost lowest. Before the re-fill every row is withheld and the totals are
zero — which is the migration working, not a regression.

```bash
git add src/pharma_layout tests
git commit -m "feat(vendor): column 35 states one figure so the plant total can be added up"
```

---

### Task 4: §13's Option-specific configuration delta

**Files:**
- Modify: `src/pharma_layout/vendor/cells.py`, `src/pharma_layout/vendor/options.py`
- Test: `tests/test_vendor_options_sheet.py`

**Interfaces:**
- Produces: `cells.automation_cell(requirement, report) -> str` filling §15's column 18.
- Consumes: Task 1's axis; C3's `GateReport`.

**§13 asks for something we have never written.** "A model may appear in more
than one Option only when it genuinely satisfies both; **state the
Option-specific configuration delta**." Column 18, `Automation / Control
Configuration`, currently states §9's gate verdict and nothing about the
configuration. After Task 1 the model differs per Option, so the cell should
say what this Option's machine actually is:

```python
def automation_cell(requirement: Requirement, report: GateReport) -> str:
    """§15 column 18 -- what this Option's machine is, and whether it fits.

    Two facts, because §13 asks for both: the Option-specific configuration
    delta ("what is different about this tier's machine") and §9's verdict on
    it. Before Stage C5 the cell carried only the verdict, which said whether
    the machine passed without ever saying which machine it was -- and all three
    Options carried the same one.
    """
    verdict = compat_cell(report, "automation / data integrity")
    stated = " ".join(requirement.automation.split())
    return f"{stated} -- {verdict}" if stated else verdict
```

- [ ] **Step 1: Write the failing test**

```python
class TestSectionThirteensOptionDelta:
    def test_the_cell_names_this_options_automation(self, source) -> None:
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Automation / Control Configuration")
        stated = {str(row[at]).split(" -- ")[0] for row in rows}
        assert stated >= {"Fully Automated", "Manual (Operator-Controlled)"}

    def test_two_options_of_one_requirement_state_different_deltas(
        self, source
    ) -> None:
        """§13's delta, as an inequality. This is what the supplied reference
        does and this sheet did not."""
        rows = option_rows(source, VendorCache(), config=None)
        rid_at = OPTION_COLUMNS.index("Equipment Requirement ID")
        opt_at = OPTION_COLUMNS.index("Option")
        at = OPTION_COLUMNS.index("Automation / Control Configuration")
        first = str(rows[0][rid_at])
        stated = {
            str(row[opt_at]): str(row[at])
            for row in rows
            if str(row[rid_at]) == first
        }
        assert len(set(stated.values())) > 1, stated

    def test_it_still_carries_the_gate_verdict(self, source) -> None:
        """The delta is added to §9's verdict, not substituted for it."""
        rows = option_rows(source, VendorCache(), config=None)
        at = OPTION_COLUMNS.index("Automation / Control Configuration")
        assert all("HARD_GATE_UNRESOLVED" in str(row[at]) for row in rows)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./.venv/bin/python -m pytest tests/test_vendor_options_sheet.py -k OptionDelta -q`
Expected: FAIL — every row states the same verdict and no automation.

- [ ] **Step 3: Write it, run the suite, commit**

```bash
./.venv/bin/python -m pytest -q && ./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
git add src/pharma_layout tests
git commit -m "feat(vendor): §13's Option-specific configuration delta reaches column 18"
```

---

### Task 5: A5 refuses a price from the wrong tier

**Files:**
- Modify: `src/pharma_layout/vendor/assertions.py` (**`a5` lives here, not in `gmpchecks.py`** — `gmpchecks` holds A6–A17 only), `src/pharma_layout/vendor/runsummary.py`
- Test: `tests/test_vendor_assertions.py`, `tests/test_vendor_runsummary.py`

**Interfaces:**
- `a5` gains the price-tier check; `summary_rows` gains three price-provenance items.
- Consumes `model.SOURCED_BASES` — the subset of `COST_BASES` that claims a published figure. **Define it in `model.py` in Task 2**, not in `reply.py`, because three modules read it: `reply.parse` refuses a claim without a URL, `cells.cost_note` labels it, and `a5` checks it. A copy in each is how the three come to disagree.

**A5 says "no ... cost ... is fabricated", and a price from the wrong tier is
the fabrication this stage newly makes possible.** Before Task 2 every cost was
an estimate and there was nothing to get wrong. Now a row can claim a published
figure, so A5 has to check the claim: a sourced basis needs a URL, and the URL's
market tier has to match the model's.

```python
def _price_defects(rows: Sequence[Sequence[object]]) -> list[str]:
    """Rows whose price claims more than its evidence carries."""
    found: list[str] = []
    for row in rows:
        note = str(row[_at("Secondary Source / Notes")])
        basis = next((b for b in SOURCED_BASES if f"basis: {b}" in note), "")
        if basis and "http" not in note:
            found.append(f"{_row_key(row)} claims {basis!r} with no source URL")
    return found
```

The Run Summary gains, computed from the same notes:

```python
        ["Rows priced from a published source", sourced],
        ["Rows priced from a professional estimate", estimated],
        ["Plant total, Choice 1 (INR)", total],
```

**The total belongs on the Run Summary and nowhere else.** A reader who wants
it should not have to build it themselves from a column, and a reader who
distrusts it can compare the two counts above it.

- [ ] **Step 1: Write the failing test**

```python
class TestA5RefusesAPriceItsEvidenceCannotCarry:
    def test_a_published_basis_with_no_url_fails(self, source) -> None:
        rows = [_c4_row(**{"Secondary Source / Notes": "basis: published list price; tier: indian domestic. "})]
        passed, detail = a5(source, rows)
        assert passed is False
        assert "source URL" in detail

    def test_a_published_basis_with_a_url_passes(self, source) -> None:
        rows = [_c4_row(**{"Secondary Source / Notes":
                           "basis: published list price; https://www.indiamart.com/proddetail/x. "})]
        assert a5(source, rows)[0] is True

    def test_an_estimate_needs_no_url(self, source) -> None:
        rows = [_c4_row(**{"Secondary Source / Notes": "basis: professional estimate. "})]
        assert a5(source, rows)[0] is True


class TestTheRunSummaryStatesThePlantTotal:
    def test_it_states_a_total(self, built) -> None:
        source, rows = built
        stated = {str(r[0]) for r in summary_rows(source, rows)}
        assert "Plant total, Choice 1 (INR)" in stated

    def test_it_splits_sourced_from_estimated(self, built) -> None:
        """A reader challenging the total needs to know how much of it is
        published and how much is judgement."""
        source, rows = built
        stated = {str(r[0]) for r in summary_rows(source, rows)}
        assert "Rows priced from a published source" in stated
        assert "Rows priced from a professional estimate" in stated
```

- [ ] **Step 2: Run test to verify it fails**, then write both, then:

- [ ] **Step 3: Run the suite and the chain**

```bash
./.venv/bin/python -m pytest -q && ./.venv/bin/python -m ruff check src tests && ./.venv/bin/python -m mypy src
mkdir -p /tmp/c5 && cp /tmp/c5-cache.json /tmp/c5/vendor_cache.json
./.venv/bin/pharmalayout run artifacts_phase0_3/00_INPUT_drugs.xlsx --out /tmp/c5 --option "1 - Premium"
```

Expected **before a re-fill**: 21 assertions still real, every row withheld
because the migration flagged every automation verdict, plant total 0. That is
the migration working.

- [ ] **Step 4: Commit**

```bash
git add src/pharma_layout tests
git commit -m "feat(vendor): A5 checks a price against its evidence, and the Run Summary states the plant total"
```

---

## Verification, end to end

```bash
./.venv/bin/python -m pytest -q
./.venv/bin/python -m ruff check src tests
./.venv/bin/python -m mypy src
./.venv/bin/pharmalayout vendors /tmp/c4/Equipment_Matrix_2.xlsx \
  --cache artifacts_phase0_3/04_PHASE3_vendor_cache.clustered.json \
  --migrate-cache /tmp/c5-cache.json
./.venv/bin/pharmalayout vendors /tmp/c4/Equipment_Matrix_2.xlsx \
  --cache /tmp/c5-cache.json --fill --search --via cli --out /tmp/c5
```

**The re-fill is 87 clusters with search on and is the expensive step of this
stage.** It is an operator decision, not a task: run it when you are ready to
spend, and the sheet reports honestly either way.

Then:

```bash
./.venv/bin/python - <<'PY'
from collections import Counter
from openpyxl import load_workbook
from pharma_layout.vendor.options import OPTION_COLUMNS
book = load_workbook("/tmp/c5/Vendor_List.xlsx", data_only=True)
I = {c: OPTION_COLUMNS.index(c) for c in
     ("Option", "Choice", "Equipment Model Name",
      "Indicative Equipment Cost INR / Range", "Number of Equipment Required")}
rows = [r for r in book["Vendor Options"].iter_rows(min_row=2, values_only=True) if any(r)]
for option in sorted({str(r[I["Option"]]) for r in rows}):
    picked = [r for r in rows if str(r[I["Option"]]) == option and str(r[I["Choice"]]) == "1"]
    total = sum(r[I["Indicative Equipment Cost INR / Range"]] * int(str(r[I["Number of Equipment Required"]]))
                for r in picked
                if isinstance(r[I["Indicative Equipment Cost INR / Range"]], int)
                and str(r[I["Number of Equipment Required"]]).isdigit())
    models = len({str(r[I["Equipment Model Name"]]) for r in picked})
    print(f"{option:<16} {models:>3} distinct models   Rs {total / 1e7:>8,.2f} Cr")
book.close()
PY
```

**The acceptance test for this whole stage is that those three lines differ.**
Premium should carry the most automated machines and the highest total,
Lowest-cost the least and the lowest. Three identical totals means the axis did
not take effect and the stage failed, whatever the assertions say.

---

## Risks

- **Task 1 without Task 2 is strictly worse than doing nothing.** 87 clusters
  asking the eight-fact question costs three times as much for the same answers.
  If the stage is stopped partway, stop *before* Task 1, not between 1 and 2.
- **The migration makes the sheet look empty.** Every row is withheld until the
  re-fill, because no carried entry states an automation verdict. Anyone reading
  the artifact between the migration and the fill will see a plant with nothing
  released, and the Run Summary line added in Task 1 Step 4 is the only thing
  telling them why. Do not soften it into a partial claim.
- **A published price on the wrong machine is the new failure mode.** It is more
  dangerous than an estimate because it looks checked. Task 2's prompt rule and
  Task 5's A5 check are the two guards; neither may be relaxed to raise the
  sourced-price count.
- **The tracked cache is invalidated for the third time.** C2 invalidated it on
  evidence, C3 on capability, C5 on automation. Each was a key or a question
  that was wrong, and each re-fill cost real money. If a sixth axis is ever
  proposed, the measurement in fact 3 is the one to re-run first.
- **`options.py` is 454 and `cells.py` 90.** Tasks 3 and 4 both add to `cells.py`;
  keep the cost and automation renderers there rather than in `options.py`, or
  the 500-line rule trips again.

## What this stage does not do

It does not obtain quotations. Measured fact 5: tier-1 OEMs publish nothing and
the supplied reference — produced with web access — returned
`NOT RETRIEVED` on all 252 of its cost cells. Premium rows will carry estimates
until someone runs an RFQ against the manufacturers this sheet names, and that
is a different tool: quote ingestion, not search.

It also does not revisit §10–§14, which C4 completed, or the seven GMP axes,
which §6 fixes and this stage only adds to.
