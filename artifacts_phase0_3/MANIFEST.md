# Artifacts — Phases 0 → 5 (SPEC-v4)

Everything below was produced by one chain from a single input, `00_INPUT_drugs.xlsx`.
No file here was hand-edited. Untracked scratch — safe to delete.

Regenerated 2026-08-19 against a re-quoted vendor cache. The previous set is kept
in `_superseded/` for comparison; every number in this file was measured from the
files beside it rather than carried forward.

## The chain

```
00_INPUT_drugs.xlsx            2 drugs, 6 columns
        │
        ├─ Phase 0  Step 1 ─────►  01_PHASE0_Equipment_Matrix_1.xlsx
        │                          147 rows × 42 cols, 3 tabs
        │
        ├─ Phase 1  Stage 4 ────►  02_PHASE1_Equipment_Matrix_2.xlsx
        │                          94 combined groups + 147-row master + summary
        │
        ├─ Phase 3  Stage 5 ────►  03_PHASE3_Vendor_List.xlsx   188 rows
        │                          03_PHASE3_Equipment_Matrix_1_with_vendors.xlsx
        │                          03_PHASE3_Equipment_Matrix_2_with_vendors.xlsx
        │                          04_PHASE3_vendor_cache.json  94 frozen contexts
        │
        ├─ Phase 2  Stage 7 ────►  05_PHASE2_*  (7 facility artifacts)
        │                          43 rooms · 24 PASS / 2 N-A / 0 FAIL
        │
        ├─ Phase 4  Stage 8 ────►  06_PHASE4_*  (13 planning documents)
        │                          66 assumptions recorded
        │
        └─ Phase 5  Stage 6 ────►  07_PHASE5_*  (options report + SOP set)
                                   1 BLOCKING open item, disclosed on its own page
```

Every gate passed.

## What changed in this run, and why

The cache was re-quoted with web search on. Two defects surfaced and were fixed
before the answers here were accepted.

**The question never stated the plant's scale.** `scales_for` was written for
exactly that, exported and documented — and called by nothing. All three fill
paths omitted it, so every lookup this package had ever run rendered
`Production scale: not stated` one paragraph above the sentence instructing the
model to name equipment appropriate to the scale stated above. An ungated
re-quote consequently returned a 2.5 m² pilot lyophilizer for a commercial line
and a 600 L tote for a plant's annual volume; §8 correctly divided the demand and
asked for 977 of the tote.

| | baseline | ungated re-quote | this set |
|---|---|---|---|
| Machines, total | 300 | 1,198 | **209** |
| Worst single row | 8 | 977 | **4** |
| Rows needing >10 | 0 | 3 | **0** |

The scale is now supplied in both forms — a sentence the prompt reads, and a
number `MAX_UNITS` checks the answer against. On this run the gate never fired:
stating the scale was enough on the first ask, which leaves the gate a backstop
rather than a workhorse.

**A cost had no provenance.** The prompt asks for an estimate and receives one —
90% of the figures end in five or more zeros — but nothing recorded that, so a
round number was displayed with exactly the authority of a measured dimension.
`cost_basis` and a cost range now travel with every model.

## Files

| File | What it is | Shape |
|---|---|---|
| `00_INPUT_drugs.xlsx` | the only input | 2 drugs × 6 cols |
| `01_PHASE0_Equipment_Matrix_1.xlsx` | Step 1 — Basis / Equipment Matrix / Basis & Assumptions | 147 × 42 |
| `02_PHASE1_Equipment_Matrix_2.xlsx` | Step 2 — combined / master copy / summary | 94 + 147 + 3 |
| `03_PHASE3_Vendor_List.xlsx` | Step 3 — two ranked choices per group | 188 rows |
| `03_PHASE3_Equipment_Matrix_1_with_vendors.xlsx` | Matrix 1 with model, maker, cost and rating filled | 147 rows |
| `03_PHASE3_Equipment_Matrix_2_with_vendors.xlsx` | the same for Matrix 2, both tabs | 94 + 147 |
| `04_PHASE3_vendor_cache.json` | the frozen lookup — 94 contexts, 188 records | 265 KB |
| `05_PHASE2_FLOOR_PLAN_…svg` | File 1 — the drawing | 43 rooms |
| `05_PHASE2_ROOM_REGISTER_…xlsx` | File 2 — authoritative for every dimension | 43 rooms |
| `05_PHASE2_EQUIPMENT_REGISTER_…xlsx` | File 2 — equipment per room, with vendor models | 49 rows |
| `05_PHASE2_SCHEMATIC_DIAGRAMS_…docx` | File 3 — vector and raster, both readable | 1.9 MB |
| `05_PHASE2_AREA_PROGRAMME_…docx` | File 4 — area programme and plot-fit | 149 KB |
| `05_PHASE2_MODEL_…json` | the model the drawing was built from | 12 KB |
| `05_PHASE2_VALIDATION_…json` | every gate and its evidence | 26 gates |
| `06_PHASE4_01_PROJECT_REQUIREMENTS.docx` | M1 — what the facility must do | |
| `06_PHASE4_02_DESIGN_BASIS_REPORT.docx` | M2 — capacity, area, classification, environment | |
| `06_PHASE4_03_REGULATORY_COMPLIANCE_MATRIX.xlsx` | M3 — clause map with a computed status | |
| `06_PHASE4_04_PROCESS_FLOW_DIAGRAMS.docx` | M4 — one process flow per drug | 2 diagrams |
| `06_PHASE4_05_FLOW_DIAGRAMS.docx` | M5 — material, personnel and waste over the plan | 3 diagrams |
| `06_PHASE4_06_ROOM_DATA_SHEETS.docx` | M6 — one data sheet per room | 43 sheets |
| `06_PHASE4_07_ROOM_ADJACENCY_MATRIX.xlsx` | M7 — the N×N relationship grid | 43 × 43 |
| `06_PHASE4_08_HVAC_PRESSURE_CASCADE.docx` | M8 — AHU grouping, per-room air, the cascade | |
| `06_PHASE4_08b_HVAC_EQUIPMENT_OPTIONS.xlsx` | M8b — HVAC equipment options | |
| `06_PHASE4_09_UTILITY_LOAD_MATRIX.xlsx` | M9 — loads per machine, room, zone and facility | |
| `06_PHASE4_10_CONTAMINATION_CONTROL_STRATEGY.docx` | M10 — the Annex-1 CCS elements | 9 elements |
| `06_PHASE4_11_VALIDATION_MASTER_PLAN.docx` | M11 — the qualification matrix by rule | |
| `06_PHASE4_12_COST_SCHEDULE_RISK.docx` | M12 — CAPEX, schedule, risks, consolidated register | |
| `07_PHASE5_CONSOLIDATED_EQUIPMENT_OPTIONS.docx` | Step 4 — all three tiers compared | |
| `07_PHASE5_VOLUME_0_MASTER_MANUAL.docx` | Volume 0 — control, Parts I/III/IV | 1 blocking |
| `07_PHASE5_SECTION_A_….docx` | Part II — Artesunate, one file | |
| `07_PHASE5_SECTION_B_….docx` | Part II — Pantoprazole, one file | |

## Numbers worth checking

**Equipment Matrix 1** — 147 rows = 49 drug-operations × 3 option tiers, across 30
distinct operations.

**Equipment Matrix 2** — 147 records in, 94 groups out.

**Vendor List** — 188 rows = 94 groups × 2 choices, every row carrying a vendor
model. **209 machines in total, worst row 4, none above 10.**

**Premium choice-1 equipment CAPEX: ₹2,208,150,000.** Read as an estimate, not a
price: 177 of 188 models report `cost_basis = professional estimate` and 3 report
`comparable model`. **No row carries a quotation or a published list price**, and
180 of 188 carry a range rather than a bare figure. Nothing published states the
purchase price of pharmaceutical capital equipment, so this is the honest ceiling
of what a lookup can produce — a real quote, hand-entered into the cache, beats
all of it.

**Facility** — 43 rooms, 24 PASS / 2 NOT_APPLICABLE / 0 FAIL. All 49 Equipment
Register rows carry a vendor model.

**Dimension provenance** — of 188 models: 19 from a manufacturer datasheet, 77
from a comparable model, 84 a professional estimate, 8 absent. Only the 19 could
support `VERIFIED_FOR_LAYOUT` under the Step 3 script's §12; the rest bound a
conceptual room rather than a final one. That ratio is a fact about what
manufacturers publish, not about how hard the lookup tried.

**Four contexts kept their previous answers.** Bulk hold vessels on the
powder-fill path and one stoppering unit came back marked rate-limited with no
rate, and `_parse` refused them rather than filing a machine whose throughput is
unknown. Unresolved and reported is the correct outcome; those four are the 8
models above with no dimensions.

## Running it

One command. It reads the file to decide where the chain starts — a drugs list,
an Equipment Matrix or a Step 2 workbook — and runs every stage from there:

```bash
pharmalayout run drugs.xlsx --out ./set --option "1 - Premium" --cache vendor_cache.json
```

Add `--fill` on a first run to answer the cache through the Claude Code CLI (no
API key). Afterwards the cache is frozen and every run is offline — this set was
regenerated that way, with no lookups at all. `--refresh` is the only thing that
re-quotes, and it is never a side effect: a re-quote changes prices, which changes
machine counts, which changes room sizes, which changes every coordinate on the
drawing. This regeneration is what that looks like when it happens.

The six stages are still separate commands and still work:

```bash
pharmalayout matrix drugs.xlsx --out EM1.xlsx
pharmalayout combine EM1.xlsx --out EM2.xlsx
pharmalayout vendors EM2.xlsx --cache vendor_cache.json --out Vendor_List.xlsx
pharmalayout generate EM2.xlsx --out ./facility --option "1 - Premium" --vendor-list Vendor_List.xlsx --vendor-choice 1
pharmalayout plan EM2.xlsx --out ./planning --option "1 - Premium" --vendor-list Vendor_List.xlsx --vendor-choice 1
pharmalayout sop  EM2.xlsx --out ./sop      --option "1 - Premium" --vendor-list Vendor_List.xlsx
```

## Without a terminal

```bash
pharmalayout app
```

A local page, loopback only, nothing uploaded anywhere. Drop the drugs list,
answer the settings you care about, get the whole set. The lookup runs from the
page with a live count and is resumable — answers are written as they arrive —
and the route can be chosen there: Claude Code, which needs no key, or the
Anthropic API, whose key can be typed into the page and is held for the run
unless you ask the machine to remember it.

A machine with no lookup route still runs everything: hand it a filled
`vendor_cache.json` and the whole chain is offline. That is what the cache being
the interface rather than an implementation detail buys.

## The open item stands

No input to this pipeline states a health-based exposure limit, so none of the
shared equipment clusters has a computed cleaning acceptance limit. A shared
facility with no cleaning limit has no basis on which to release the second
product onto the equipment, so §2.5's rule applies: the manual states on its own
page that it may **not** be made effective until that is closed. Supplying a PDE
per API is the only thing needed.
