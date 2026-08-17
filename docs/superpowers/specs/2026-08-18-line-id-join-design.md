# A stable line identity across Steps 1–3

## Context

Step 3's revised output no longer carries `Drug Name` or `Ingredient`. §4.3 is
explicit that this is deliberate — those columns are read from the matrix to
reconstruct a shared row's constituents and size against their summed demand,
and are not emitted. A row of the Vendor List is a *machine*, not a drug.

That removes the key two readers used to join vendor rows back to matrix
records: `ingest/sources.py::_vendor_rows` (pandas, for the facility) and
`tiers/source.py::_vendor_rows` (openpyxl, for the tier model). Both keyed on
`drug + ingredient + option + operation`. Neither can any more.

Something has to replace it, and the replacement decides whether a facility is
built with the right equipment data or silently without it.

## What the measurements say

Taken against the real files, not assumed.

| Candidate | Result |
|---|---|
| `(Sequence, Option, Operation, Category)` across combined rows | 94/94 unique on our fixture; 184/184 corroborated on the supplied files |
| The same key reaching *flat* records | **fails** — only 15 of 53 shared groups have members sharing a sequence |
| `(Option, Operation, Category)` | 90/94 — four collisions |
| Positional (`2i`, `2i+1`) | 184/184 on the supplied files; choices alternate 1,2 exactly |

Two findings drive the design.

**A sequence identifies a combined row but cannot reach the drug records behind
it.** §6.3 gives a combined row its *first member's* sequence; the other members
keep their own. Joining flat records by sequence would give the vendor model to
one drug of a shared machine and leave the rest blank — the identical defect
already fixed once in `vendor/overlay.py`.

**No natural key is guaranteed unique.** `(Sequence, Option, Operation,
Category)` is unique on today's data, but two combined rows differing only in
Stage or Equipment Name would collide and nothing in the spec forbids that. It
holds by luck.

## Decision

Carry an explicit identity rather than re-deriving the association from content.

### Line ID

Twelve hex characters of a SHA-256 over the §4 group key, normalised as §5
normalises it for grouping:

```
option | stage | operation | category | equipment name   →   "a3f9c1e0b742"
```

Deterministic, so the same line in two runs gets the same id and the
byte-determinism contract is untouched. Derived rather than counted: a counter
would renumber every line below an insertion, which is the property that makes
sequence numbers unusable as identity.

This follows a convention the codebase already has. `SourceRecord.sid` is
"assigned at ingest in workbook row order and stable for unchanged input
content"; `Machine.sid` and `room_id` are the same idea at other grains. A line
id is that convention at the grain the Vendor List works in.

### Where it lives

A **hidden** final column on both files: the EM2 combined tab after `type`, and
the Vendor List after its last typed column, `Copied` in §4.3's sense —
verbatim from the combined row it was generated from.

Hidden, not absent. The id has to sit on the row it identifies or the ordering
fragility returns: a sidecar file, a lookup sheet keyed by row number and an
in-memory map all break the moment somebody sorts the sheet, and all break
silently. Since Steps 2 and 3 communicate through files, "temporary" is not
available — anything held in memory is gone before the next stage reads.

Hidden buys the rest. `openpyxl` and `pandas` both read a hidden column
normally, so every reader still works; Excel does not display it, so a file
opened by a person shows exactly the columns the specifications list. The
tradeoff is honest and worth stating: the value is still in the bytes, and
anybody who unhides columns will see it.

Both files carry it under one rule rather than two, so the pair stays
consistent and a reader learns the convention once.

### How the join runs

```
flat matrix record  --§4 group key-->  combined row  --Line ID-->  vendor rows
```

The first hop is exact and already used by `vendor/overlay.py::_keyer`. The
second is a dictionary lookup. Neither depends on row order.

### When there is no Line ID

Files written before this change, any produced by another tool — including the
currently supplied ones — and any whose hidden column somebody deleted. All
three are the same case, which is why the fallback is not a courtesy: it is the
path the supplied files take today. Fall back, in order:

1. Natural key `(Sequence, Option, Operation, Category)`.
2. Cross-check against position: vendor rows `2i` and `2i+1` must carry the
   combined row `i`'s sequence, operation and category.
3. Refuse where they disagree, or where the natural key collides, naming the
   offending sequence numbers.

The run reports which route resolved the join, so "it matched positionally"
is a stated fact rather than an assumption a reader has to make.

## Enforcement

`stages/contracts.py::assert_vendor_list` gains three checks:

- row count is exactly twice the combined-row count (§4.1)
- `Choice` alternates 1, 2 down the file
- every row resolves to exactly one combined row, by Line ID or by the fallback

A Vendor List that cannot be joined fails at the door of the stage that reads
it, naming the file and the rows — not four stages later as blank equipment
columns in a facility that looks finished.

## Numbering

The code calls Step 2 "Stage 4" and Step 3 "Stage 5", from an older scheme in
`chain.py`'s header. The supplied specifications call them Steps 2 and 3. One
scheme, and it should be the specifications': the docstrings and stage labels
move to Step numbering as part of this work.

## Out of scope

Room sizing from the new dimension columns. It depends on this join and follows
it; it is not part of it.

## Verification

- Both supplied files join cleanly by the fallback route, and the run says so.
- A file this tool writes joins by Line ID.
- A re-sorted Vendor List still joins by Line ID, and a re-sorted file *without*
  one is refused rather than mis-joined.
- Every member of a shared machine reaches its vendor row — asserted directly,
  since that is the defect the sequence key would have reintroduced.
- EM1 and EM2 stay byte-identical across `TZ` / `LC_ALL` / `PYTHONHASHSEED`.
