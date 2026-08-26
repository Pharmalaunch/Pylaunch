# Stream D — true scale (§16a)

Conventions: [CLAUDE.md](../../../CLAUDE.md). Read the stage, never the step number.

## What the parent plan said, and what is actually true

The Step 5 plan called this stream "smaller than it looks, because the transform
and the proportional-card path already exist". Measured against §16a's text and
against the tracked fixtures, that is half right and half wrong, and the wrong
half is the expensive one.

| Parent plan | Measured |
|---|---|
| "`card.height_mode: scaled` — already supported" | Supported, and **not sufficient**. It brings 13 of 43 rooms to true scale; the other 30 are still inflated, worst by +202 units — `R-33` is 3.2 m wide, wants 134 units, is drawn at 336. |
| "the transform already exists" | True for **width**: all 43 rooms on `equipment_matrix_reference` are already drawn at exactly `length × units_per_metre`. `card.min_size_units`' 180-unit width floor never fires. |
| "replace the watermark with a true-scale equipment footprint group" | Needs data that does not exist. `Equipment` carries `dims` and **no plan coordinates and no orientation**, so §16a's position identity is unimplementable without a packing solver. |

### The measurements

Run on `tests/fixtures/equipment_matrix_reference.xlsx`, option 1, 43 rooms,
`layout.units_per_metre = 42`:

| Axis | Mode | True-scale | Inflated | Worst |
|---|---|---|---|---|
| Width | default | **43** | 0 | — |
| Height | `uniform` (default) | 0 | 43 | `R-27` wants 126, drawn 266 |
| Height | `scaled` | 13 | 30 | `R-33` wants 134, drawn 336 |

The inflation is not the `min_size_units` floor. It is this line in
`layout/cells.py:325`:

```python
height = max(base, self.min_height, self.bands(room, width, item_dims).height)
```

`bands(...).height` is the space the card's *text* needs. §16a forbids exactly
that: "a header or footer annotation band is an overlay drawn over the same
transformed room rectangle and does not reduce the drawing area available to
equipment or create a nested coordinate space". Content may not size the
physical rectangle.

## What §16a actually requires

Read verbatim from `src/pharma_layout/instructions/scripts/step-5-facility-generator.md`.

**Every drawn object is physical or presentation, and the classification is
absolute.** Physical: room envelopes, corridors, transitions, doors and
openings, equipment bodies and installed envelopes, clearance zones, residual
polygons, building boundaries, resolved site geometry. Presentation: the two
lane backings and their schematic symbols, the legend block, pictogram marks,
**all text**, annotation bands, annotation lanes and leader callouts.

All physical geometry comes from **exactly one** affine transform. No physical
object "may introduce a second scale, a local scale factor, a normalisation to a
bounding box, a fit-to-cell transform, a per-object stretch or a nested
transform that alters effective size."

Named prohibitions, each of which we currently violate or would:

- a room card "is drawn by transforming its own approved coordinates and is
  never drawn as a unit rectangle scaled to a layout cell";
- an equipment body "is drawn by transforming its own approved plan coordinates
  and is never drawn relative to its room's rectangle, never sized to a fraction
  of a card, never packed into an equal-size icon grid and never fitted to a
  reserved inner area" — our watermark (`card.watermark.footprint_ratio`) is a
  fraction of the card, which is three of those four at once.

**Six invariants**, which §16i and §16j must verify numerically:

1. **Absolute size identity** — drawn width = approved width × scale. Governing.
2. **Position identity** — drawn origin = approved plan coordinates through the same transform.
3. **Rendered containment** — the drawn equipment rectangle lies wholly inside the drawn room rectangle.
4. **Nested containment** — a sub-assembly inside its parent's envelope, true in both frames.
5. **Annotation value identity** — the printed dimension equals the model field. `G17_DIMENSION_CONSISTENCY` already does this for rooms.
6. **Degenerate-uniformity disproof** — for every pair of units whose approved dimensions differ, their drawn dimensions must differ. Plus: per-room drawn area ratio equals approved area ratio; and the set of distinct drawn body sizes has the same cardinality as the set of distinct approved sizes.

Invariant 6 is the one that matters most and is easiest to skip. It exists
"because the characteristic failure of an equipment illustration is not a
visibly wrong drawing but a plausible one in which every body has silently
become the same convenient shape" — which is precisely what a watermark is.

The ratio identity is explicitly **not** the primary test, "because a ratio can
be satisfied by a room and its equipment sharing the same wrong local factor".

## The consequence that turned out not to be one

**Predicted wrong, corrected by measurement.** This section first read: "at true
scale, 30 of 43 rooms have more text than their rectangle can hold", inferred
from `bands(...).height` exceeding `dims.width x scale` on 30 rooms. Built, the
count is **zero** — no text run escapes its card on any tracked fixture, and the
smallest card on the equipment reference (a 4.5 x 3.0 m room, 189 x 126 units)
carries all four §16 fields plus its sizing-method mark with nothing clipped and
nothing shortened. `bands()` is a conservative *reserve*, not the drawn extent.

So the leader-callout mechanism is **not** required by D1, and Stream C's
finding that the drawing has no congestion to remedy still holds after the
rectangles became true. It is required by D3, where the trigger is precise:

> Room annotation bands are annotation objects measured in device pixels and
> anchored to the transformed room rectangle; they are never expressed as a
> fraction of the room and never define a reduced inner drawing area. Where a
> band at its minimum size would cover any part of a true-scale equipment
> footprint, its pictogram, its identifier or its dimension annotation, the band
> content is relocated to a **leader callout in the annotation lane** rather
> than the band being allowed to overlay it, and rather than the equipment being
> moved or resized.

Relocation is required when a band would cover **equipment**, not when it
exceeds the room. Until equipment bodies are drawn at true scale there is
nothing for a band to cover, which is why D1 does not need the lane and D3 will.

## The structural move

`Cell` currently carries one size, used both to reserve layout space and to draw
the card. Those are now two different things, and conflating them is what makes
the content-growth line unavoidable.

- **`Cell.rect`** — the physical rectangle, `dims × scale`, exactly. Immutable,
  no floor, no uniform mode, no content growth. This is what gets drawn.
- **`Cell.reserve`** — the device-space footprint the row planner packs against:
  the rectangle unioned with whatever presentation objects hang off it.

Growing the *pitch between cards* so bands do not collide is legal — bands are
presentation objects in device space. Growing the *rectangle* is not. Making
that a type distinction rather than a comment is what stops the next person
re-adding `max(..., bands.height)`.

## Slices

### D1 — the single transform for rooms

The foundation, and self-contained.

1. Split `Cell` into `rect` (physical) and `reserve` (device). `RowPlanner` and
   `GridBuilder` pack on `reserve`; `CardPainter` draws `rect`.
2. `CellSizer.size()` returns `dims × scale` on both axes with no `max(...)`.
   `card.height_mode` and `card.min_size_units` become presentation inputs to
   `reserve` only, or are retired — decide against the measurement, not in
   advance.
3. The annotation band is drawn anchored to `rect` in device space. Measured
   after building: nothing escapes, so no annotation lane is needed here.
4. Gates: **absolute size identity** for every room card, and the **ratio
   identity** as corroboration. Both read the ledger.
5. `layout.units_per_metre` 42 → **44** (§18 #47) in the same slice — it moves
   every coordinate, and doing it separately means re-baselining twice.
   Five-place rule; `A-001`'s rationale changes from "measured, minimum viable
   38" to "stated by §18 #47".

Acceptance: 43 of 43 rooms true-scale on both axes; no text clipped; no card
collides with its neighbour; the drawing still releases every gate.

**Found while building, not in the plan.** §16a's physical list is longer than
the room card, and two other members of it were wrong:

- **Doors.** The opening was clamped to a quarter of the room's width, which
  silently narrowed **29 of 43** doors on the equipment matrix and 53 of 66 on
  the supplied one. `R-34`'s 4.6 m opening was drawn at 2.4 m with "4.6 m"
  printed against it by the same run — invariant 5's second half exactly, "a
  wrongly drawn object cannot be legitimised by a correct label". Measured
  before removing the clamp: no door on any tracked fixture is wider than its
  own wall, the widest being 63% of it. The opening is physical and now takes
  the transform; the swing arc is a drawing convention and keeps a bound, moved
  from a quarter of the room's *width* to half its *depth*, which is the axis
  the arc actually sweeps along.
- **Corridors** were already exact — 2.4 m × 44 = 105.6 units — and are now
  asserted rather than assumed.

**The scale bar was measuring nothing.** Four divisions of thirty units, 0.68 m
apiece at this scale, beside the words "NOT TO SCALE" — internally consistent
while nothing on the sheet was true, and a false statement the moment rooms,
corridors and doors became true. Divisions are one metre now. The caption names
the remaining exception rather than dismissing the sheet: §22g's rule against an
unqualified claim applies to a drawing exactly as to a status line, and "NOT TO
SCALE" over a true-scale room plan is as wrong as "to scale" over a watermarked
equipment layer. The metre symbol is drawn verbatim — the house capitals had
turned `4 m` into `4 M`, which is mega, the same trap `layout/cells.py` exempts
its dimension line from.

### D2 — equipment plan coordinates

The blocker, and genuinely `derive/` work rather than rendering.

`Equipment` gains a position and an orientation within its room. That is §8e's
packing solver — "2A tests deterministic orientations and packing using true
equipment bodies and clearances and selects the smallest feasible room length
and width" — which is *also* what §8e wants for room sizing, and which conflicts
with `derive/dimensions.py`'s present area-formula-plus-buffer approach. Doing
one without the other means doing it twice.

This slice needs its own plan. It is not a rendering change.

### D3 — equipment bodies at true scale

Only once D2 lands. Replaces the watermark with body, dashed installed/service
envelope, rotated identifier, dimension annotation, operator-face mark.

Gates: position identity, rendered containment, and the invariant-6 disproofs —
degenerate uniformity, per-room area ratio, distinct-size cardinality.

### D4 — retire the stamp

`render/sheet.py:1004`'s `NOT TO SCALE / SCHEMATIC` is currently the **honest**
statement and must stay until D1 and D3 both hold. Removing it earlier would be
a publication defect of exactly the kind §22g describes.

## Risks

1. **D1 changes every coordinate on every drawing.** Any test asserting an
   absolute figure will move. Expect a wide but shallow test diff; assert
   identities, not baselines.
2. **The 42 → 44 change is a spec citation, not a measurement.** `A-001`'s
   evidence field changes kind. Record that it did.
3. **D2 is where the real cost is**, and it reverses shipped behaviour in
   `derive/dimensions.py` (the additive 12 m² buffer and the 1.15 global
   inflation cap, both already listed as §8e conflicts in the parent plan). That
   is a decision, not a refactor.
4. **`report/file3.py` and `plan/diagrams.py` also consume the scale.** Check
   both before assuming D1 is contained to `render/` and `layout/`.
5. **Do not let the ratio identity stand in for the absolute one.** §16a says
   why in as many words.
