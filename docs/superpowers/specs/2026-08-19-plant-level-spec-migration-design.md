# Plant-level equipment identity across Steps 2 and 3

## Context

Two new instruction scripts — `Step_2_Plant_Level_Equipment_Matrix_Combined.docx`
and `Step 3 - Vendor listing _Instruction_Script-2.docx`, both dated 19 Aug 2026 —
replace the Step 2 and Step 3 specifications this tool implements. Both are now
committed, with the pair they replace, under [`docs/scripts/`](../../scripts/README.md).

They are not a revision. Step 2 stops being a drug register and becomes a plant
equipment register: `Drug Name`, `Ingredient` and `Strength` are prohibited in
Tab 1 outright, and a stable `Equipment Requirement ID` that survives across
Option tiers becomes the identity everything downstream joins on. Step 3 stops
emitting a drug-level vendor list and emits a plant-level procurement matrix
keyed on that same ID.

Both documents are written as prompts for Claude to execute by hand — the titles
say so, and Step 3 spends four sections on permission dialogs and tool-approval
behaviour a program does not have. Reading them as program specifications rather
than as agent instructions is the first decision below, and it governs the rest.

## What the measurements say

Taken against `artifacts_phase0_3/` — the tracked chain output — and the two
scripts, with header matching normalised for case, punctuation and spacing.

| Measurement | Result |
|---|---|
| Step 2 Tab 1 conformance | **3 of 32** spec columns present |
| Columns present that the spec prohibits | 13, including all three product-identity columns |
| Of the 29 missing, already derived in EM1 | **18** — carry-forward, not new derivation |
| Step 3 conformance | **8 of 42** spec columns present |
| Of Step 3's gaps, already fetched by the lookup and discarded | **9** — L/W/H, dimension basis, source URL |
| Fields the tracked cache stores | **9** of the 17 today's prompt asks for |
| Distinct lookup contexts at EM2 level | 94 |
| Distinct lookup contexts at EM1 level | 147 — the 53 shared machines asked twice |
| Hard-GMP attributes the family key needs, present in EM1 | **13 of 13** |
| GMP fields measured tier-**varying** across all 49 triples | Validation Requirement, Automation Level, PLC, SCADA |
| Requirement families, key including a Dosage Form technology term | 49 — **0** spanning two drugs |
| Requirement families, key without a technology term | **30** — 19 spanning two drugs |

Three findings drive the design.

**Most of Step 2's gap is propagation, not derivation.** Eighteen of the
twenty-nine missing Tab-1 columns are already computed by Step 1 and simply never
carried forward. The genuinely new work is eleven columns, all of which express
the identity model rather than new engineering judgement.

**Step 3 already buys nine of its missing columns and throws them away.** The
lookup prompt requires `length_m`, `width_m`, `height_m`, `dimension_source` and
`source_url`; none reaches the Vendor List. The tracked cache predates that
prompt and holds nine fields of seventeen, so a refill is required regardless of
how the cache is keyed.

**The family key groups correctly only when it carries no technology term.** A
prototype over the real 147 rows settled this before any code was written. With
"intended process technology" sourced from Dosage Form, nothing merged across
drugs: 49 families, none shared, because dosage form is product identity — which
§3 forbids as a grouping key. Dropped, the key yields **30 families, 19 of them
spanning both drugs**, independently reproducing two figures the existing pipeline
computes by other means: 30 distinct operations, and 19 shared rooms.

**Four of the fields proposed for the key vary by tier.** Validation Requirement
varies across all 49 drug-operation triples, as do Automation Level, PLC and
SCADA. Any of them in the key gives one plant function a different ER ID per
Option, which §4 forbids outright.

**The combine is what makes the lookup affordable.** Asking at EM1 level costs
147 contexts against 94, and the extra 53 are exactly the shared machines — asked
once per drug they serve, and able to return a different model for each. The
requirement family formalises the collapse that already happens.

## Decisions

Four, settled before design.

**Clean break.** No dual-path compatibility layer. Stages 2 and 3 are replaced,
stages 4–6 are re-keyed to match, and the old shape is deleted as it is replaced.
The chain is broken between the first commit and the re-key; the build order below
is chosen to make that window as short as the dependency graph allows.

**Step 2 stays deterministic.** Every input its M1–M6 modules need is already an
EM1 column. M4's GMP normalisations — an autoclave is not SIP equipment, Grade A
EM wording, HVAC values labelled as design basis — are encoded as rules in
`lut-v2.0.json`, the way Step 1's derivations already are. No model call enters
Step 2, and byte-identical reruns survive.

**Step 3 is hybrid.** Cluster formation, requirement structure classification,
capacity reconciliation and every status assignment are deterministic Python. The
model is used only for research. Evidence levels are graded by the program from
the sources actually returned — never asserted by the model — because A4 and A5
are claims about evidence integrity and a self-reported evidence level tests
nothing.

**Both routes stay fully capable.** Verified live rather than assumed: the Claude
Code CLI supports `--json-schema` for constrained output, and
`--output-format stream-json` surfaces the real `tool_result` blocks — a probe
returned 13 URLs, with `gea.com` distinguishable from `medicalexpo.com`. So the
CLI route can grade E1/E2 against E3 from retrieved results exactly as the API
route can. `--max-budget-usd` provides a spend ceiling.

## The identity model

### Family key

Option-independent, per §3 of the Step 2 script.

```python
@dataclass(frozen=True, slots=True)
class GmpSignature:            # all ten measured tier-invariant
    contact_product: str
    material: str
    cip_required: str
    sip_required: str          # after M4 normalisation
    cleaning_method: str
    cleanroom_grade: str
    containment: str           # Differential Pressure Requirement
    environmental_monitoring: str
    utilities: str
    hvac: str

@dataclass(frozen=True, slots=True)
class FamilyKey:               # no technology term — see measurements
    category: str
    equipment_base: str        # Equipment Name minus the Automation Level prefix
    function: str
    gmp: GmpSignature
```

All ten `GmpSignature` fields are EM1 columns, and all ten were measured
tier-invariant across every drug-operation triple in the portfolio.
`Validation Requirement` is **not** among them: it varies by tier in 49 of 49
triples, exactly as Rule 7's CSV clause intends, so it is carried into Tab 1 as a
column but never into the key.

`equipment_base` needs a stated derivation, or two readers will derive it
differently. Measured, `Equipment Name` has the shape
`"{Automation Level} {Category} for {Operation}"` — so the tier wording is the
Automation Level cell itself, and stripping it is a removal of a known prefix
rather than a heuristic or a word list. Where the prefix is absent the name is
used unchanged.

There is no `technology` term. §3 asks for "intended process technology", but
EM1 has no such column, and the two candidates both fail: `Dosage Form` is
product identity, which the same section forbids as a grouping key, and
`Detailed Process Description` is prose that varies with wording. Category, base
name, function and the GMP signature already express the equipment's technology,
and are what §3's shareability rules actually test.

**Automation is excluded from the key.** §3 says to build the key "excluding
purely commercial/automation tier wording" and then lists "automation/PLC/SCADA"
among hard GMP architecture. Those contradict. Automation is tier-varying, so it
cannot appear in an option-independent key without making ER-0007 a different ID
in each Option — which §4 forbids. It moves to the Configuration, where it is
still tested for shareability *within* an Option.

### Identity and configuration

```python
@dataclass(frozen=True, slots=True)
class Requirement:
    sequence: int              # 1..N,   stable across Options
    rid: str                   # ER-0007, stable across Options
    key: FamilyKey

@dataclass(frozen=True, slots=True)
class Configuration:
    requirement: Requirement
    option: str
    variant: str               # MAIN | A | B …
    sources: tuple[str, ...]   # SR-000001, SR-000014 …
```

### Ordering must be total

§4 assigns IDs by "minimum source process sequence, then
stage/process/category/function". That is not a total order: two families can tie
on all four, and then ER numbers shuffle between runs and every downstream join
breaks silently. The full `FamilyKey` is appended as a final tiebreak. It should
never fire on real data; when it does, it fires the same way twice.

### Source Record IDs and Line IDs coexist

§1 mandates `SR-000001…` in source order. A counter was rejected as *identity* in
`2026-08-18-line-id-join-design.md` — insertions renumber everything below.

Both are kept, because they answer different questions. `SR-000001` is
within-workbook traceability: which Tab-2 rows produced this Tab-1 row, in this
file. `Line ID` (`model/lineid.py`, a 12-hex SHA-256 over the group key) remains
the cross-run durable identity. `model/fdm.py:137` already enforces source-record
uniqueness under `E-INV-043`, so the validation exists.

## Step 2

```
matrix/
  identity.py      NEW    FamilyKey, Requirement, Configuration, ID assignment
  gmp_rules.py     NEW    M4 normalisations, rules read from lut-v2.0.json
  combine.py       KEEPS  row collapsing only — family grouping goes to identity.py
  workbook.py      GROWS  Tab 1 = 32 columns; Tab 2 gains SR ID as first column
  assertions.py    NEW    A1–A13 as a gate set
```

`combine.py` is 412 lines. Family grouping is placed in `identity.py` rather than
added to it, so it stays under the 500-line rule.

Tab 2 is nearly free: it is already every source column in source order, and needs
only `Source Record ID` prepended. It is first in the build order because every
other traceability claim depends on it.

Tab 1 carries 18 columns forward from EM1, gains 11 identity and demand columns,
and drops 13 — including the three the spec prohibits.

## Step 3

```
vendor/
  clusters.py      NEW    research cluster formation (deterministic)
  structure.py     NEW    SINGLE | INTEGRATED_ASSEMBLY | COMPOSITE_MANDATORY |
                          ALTERNATIVE_ARCHITECTURE | SITE_CONFIGURED_SYSTEM
  research.py      NEW    schema-constrained calls, per-OEM evidence cache
  evidence.py      NEW    E1–E5 graded from returned sources
  readiness.py     NEW    Facility Use Status + configuration release gate
  filler.py        GROWS  transport gains tools and structured output
  vendors.py       GROWS  42-column Vendor Options + Run Summary
  assertions.py    NEW    A1–A21
```

Three of Step 3's assertions are satisfied by construction. `A18 NON-INTERACTIVE
WEB`, `A19 NO EXECUTION PAUSE` and `A20 PERMISSION-SAFE TOOLS` describe an agent
avoiding permission dialogs; a program calling an API has none. Eighteen remain.

Composite equipment changes the cache shape from `models: [rank1, rank2]` to a
Choice holding *N* components, each with its own model, dimensions and quantity.
The cache is replaced rather than migrated — which a refill was already going to
require.

## Downstream re-key

Stages 4–6 join vendor data on `Drug Name` today. §18 of the Step 3 script is
explicit: "Do not use Drug Name as the vendor-matching key." The join becomes
`Equipment Requirement ID + Option + Configuration Variant + Choice`.

`model/vendorjoin.py` (658 lines) is the main site. Product-level context — dosage
form, process flow, classification — is reached through Source Record IDs into
Tab 2, which is what Tab 2 exists for.

## The page

The new specs emit decisions, not only columns, and the page already has the
machinery to act on them.

| Emitted by | Status | Page behaviour |
|---|---|---|
| Step 2 M3 | `VENDOR_SIZING_REQUIRED` | Count shown before the lookup runs — it is the size of the job |
| Step 2 M3 | `UNIT_BASIS_UNRESOLVED` | Surfaced through the existing assumptions ledger |
| Step 3 §12 | `NOT_READY_FOR_LAYOUT` | Warn; these rows must not silently size rooms |
| Step 3 §14 | `CONCEPTUAL_ONLY` | Allow, label the output conceptual |
| Step 3 §14 | `BLOCKED` | **Refuse facility generation**, per §18 |

The release gate wires into the generate button, which already gates on
chainability. One new status card in the review screen; not a redesign.

## Enforcement

The two scripts ship 34 numbered assertions. They are the acceptance criteria, and
they are written as failing tests before the code that satisfies them — which is
this project's TDD rule applied at the spec level rather than the function level.

`A3 PLANT VIEW` is a test that greps Tab 1 for `Drug Name` and fails today.
`A4 STABLE IDENTITY` builds families from a fixture and asserts ER-0007 is ER-0007
in Options 1, 2 and 3. Conformance stops being a judgement call.

## Build order

A thin vertical slice first, then widen. The identity model is the foundation, so
slice 1 contains it; the slice reaches the facility stage so the downstream join
breaks in week two rather than month four.

**Slice 1 — one family, end to end, including the join.** `SR-000001…` on every
Tab 2 row; `identity.py` deriving families from the two-drug fixture; ER-0007
stable across all three Options; that one family emitted in Tab 1 with all 32
columns; `A3` passing; and `model/vendorjoin.py` re-keyed *for that family's
path* so the facility stage sizes a room from it.

The join is in slice 1 deliberately. The reason for choosing a vertical slice
over a foundation-first order was to meet the downstream join in week two rather
than month four; deferring it to the end would forfeit exactly that. What slice 6
completes is the re-key for every remaining reader, not its first sighting.

**Slice 2 — all families.** Widen to the full portfolio. This is where the family
key's real grouping behaviour is observed for the first time.

**Slice 3 — M4 and the Step 2 assertions.** GMP rules into the pack, A1–A13 green.

**Slice 4 — Step 3 structure.** 42 columns, Run Summary, statuses computed from
the existing single-pass lookup.

**Slice 5 — Step 3 research.** Clusters, discovery, the evidence ladder, per-OEM
caching, facility deepening. A1–A21 green.

**Slice 6 — complete the re-key.** Every remaining reader in stages 4–6 onto the
new join; the page's status card and release gate; goldens regenerated; full suite
green.

Between slice 1 and slice 6 the chain is whole only for the sliced path. That is
the cost of the clean break, accepted knowingly.

### Planning resolution

Six slices is more than one implementation plan should hold at full detail. Slices
1 and 2 are planned task by task; slices 3–6 are planned to the level of their
acceptance assertions and re-planned when slice 2's grouping measurement lands,
because that measurement can change what slices 4 and 5 have to handle.

## Open decisions

**Composite classification is underspecified and needs a domain answer.** §4 of
the Step 3 script requires every requirement to be classified as SINGLE,
INTEGRATED_ASSEMBLY, COMPOSITE_MANDATORY, ALTERNATIVE_ARCHITECTURE or
SITE_CONFIGURED_SYSTEM, and states the classification "is deterministic" — then
gives no rule for deciding it. Nothing in EM1 records that a lyophilizer requires
a separate loading system. That is domain knowledge absent from the input.

The proposal is to encode it in `lut-v2.0.json` by equipment category, seeded from
the categories this portfolio actually produces, with any unclassified category
flagged in the Summary Tab rather than guessed. **The seed rules require review by
someone with the process engineering knowledge; they must not be invented here.**

**Capacity unit reconciliation across the Tab-1/Tab-2 boundary.** §10 requires
recording every conversion equation, but converting kg/hr to units/hr needs batch
size and fill volume, which are product-level and therefore prohibited in Tab 1.
The conversion basis is read from Tab 2 through Source Record IDs. Four prior
defects in this area are recorded in `artifacts_phase0_3/MANIFEST.md`; the
structured throughput columns added since are the mitigation, and this design does
not weaken them.

## Risks

**The family key's grouping is measured, on this portfolio only.** 30 families,
19 shared, corroborated against two independently computed figures. It has been
measured on one two-drug portfolio; a wider one may expose categories whose GMP
signature differs in ways this input never exercises. Slice 2 re-measures against
whatever portfolio is current.

**Determinism moves rather than disappears.** Multi-turn research varies more than
a single-shot call. "Same inputs, same bytes" survives because the cache freezes
it — but the cache must be committed, or goldens thrash on every fill.

**Cost becomes recurring.** Roughly ₹3,000–8,000 per full refresh against ₹340
today, on either route, now that both perform real research. `--max-budget-usd`
and the API's own budgeting bound it.

**The test suite is heavy rework.** 1,701 tests, many binding to today's column
shapes. Not risky, but a material share of the schedule.

## Out of scope

Stages 4–6 change only their join key and their reading of the new statuses. Room
sizing, drawing, the planning documents and the SOP set are not redesigned. No
change to Step 1: EM1's 42 columns and its byte-determinism are untouched.

## Verification

Each slice is complete when its assertions pass as tests, `ruff` and `mypy` are
clean, the full suite is green, and the page renders the stage it covers. The
final gate is the one the tracked chain already meets: two full runs under
different time zone, locale and hash seed, byte-identical, against a committed
cache.
