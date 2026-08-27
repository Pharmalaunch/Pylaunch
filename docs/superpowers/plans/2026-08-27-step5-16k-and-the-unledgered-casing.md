# Step 5 — §16k's release gate, and the objects the ledger never saw

Conventions: [CLAUDE.md](../../../CLAUDE.md). Read the stage, never the step number.

Continues the §16 sweep. `§16a`, `§16b`, `§16d`, `§16e`, `§16g`, `§16i`, `§16l`
and `§16n` have landed; `§16c` and `§16f` are covered by older gates under other
names. What is left with no implementation is `§16h`, `§16j`, `§16k` and `§16m`.

This plan is for `§16k`, and it opens with what looking for it found instead.

## The finding: 28 drawn objects are invisible to all 34 gates

`§16k` asks for "a deterministic element-count manifest derived from the vector
composition" compared against the approved package. Every gate in this build
reads `RenderedSheet.ledger` — what the renderer *says* it drew. `§16k` says to
read the composition. Those turn out to be different documents.

Measured on `tests/fixtures/supplied_matrix_reference.xlsx`, option 1:

| Source | Drawable elements |
|---|---|
| Emitted `FLOOR_PLAN…svg`, parsed back | **10,092** |
| Ledger, summed over all eight sheets | **10,063** |

The 29 are one canvas background rect, written directly by `Canvas.write`, and
**28 route casings**, written by `Canvas.path` when a caller passes `halo=`. The
docstring says so in as many words:

> The casing is decoration and leaves no ledger entry, so a gate counting routes
> counts routes.                                    — `render/canvas.py`

The counting argument is right and the conclusion does not follow. A casing is
a stroke **in the page-ground colour** — `#FAF6EF`, 4.4 or 6.4 units wide — and
it is emitted at layers 70, 72 and 80. Equipment bodies are layer 50, their
dimension and identifier text layer 54, room card text layer 60. So every
casing is painted *over* physical geometry, in the colour of the paper.

It is not decoration. It is an eraser, and nothing in this build can see it.

**Two equipment bodies are erased on the tracked facility today.** Intersecting
each casing's stroked segments — not its bounding box — against the drawn bodies
gives eight overlaps on `EM-0039#1` and `EM-0042#1`. `G41_PRE_RASTER_COMPLETENESS`
reports zero occlusions on the same run, and is not wrong about anything it can
see: `§16i`'s "no annotation band, label or overlay occludes the footprint" is
implemented as *text runs above the label layer*, and a casing has no text.

## The second finding, and why it does not become a gate here

Widening `G41` from text to every overlay is the obvious next thought.
Measured before writing it: ledgered non-text objects whose **bounding boxes**
meet a body number 635, across 69 of the bodies — `CALLOUT_LEADER` 472,
`CARD_CHROME` 138, `TRUCK_ROUTE` 11, flow legs, arrows and exits 14.

Nearly all of that is the measurement's fault rather than the drawing's.
`CARD_CHROME` is a card's border; its bounding box is the whole card, so it
"contains" every body in the room while painting none of them. A leader is an
L-shaped polyline whose box is the rectangle it turns inside.

`LedgerEntry.rect` is *bounds*. Occlusion is about *painted area*, and for a
stroked path the two differ by orders of magnitude. So a bbox-based occlusion
gate over non-text overlays would report 635 findings of which the true count is
near zero, and a gate that cries wolf 600 times is worse than the gap it fills.

That is a real limit and it is recorded rather than papered over: **the ledger
cannot answer an occlusion question about a stroke.** Anything that needs
painted geometry needs the ledger to carry it, which is its own change with its
own cost, and no clause requires it today. The casing is exceptional because it
paints in the ground colour: for that one object, "did the box meet the body"
and "was the body erased" converge, because there is nothing else it could be
doing there.

## Slices

### E1 — every drawn object enters the ledger

The structural half, and the one that keeps this from recurring.

1. `Canvas.path` records the casing under its own role rather than not at all.
   Its role is *not* the route's, so `G21_FLOW_OVERLAY` and every other count
   still counts routes.
2. `Canvas.write` records the canvas background the same way, so the file and
   the ledger agree on every element in it.
3. A test asserts the invariant directly at write time: the number of elements
   the canvas emits equals the number of primitives the ledger claims. Not a
   fixture baseline — an identity, so the next unledgered `add` fails on the
   day it is written rather than the day someone parses the SVG back.

Acceptance: the emitted floor plan's drawable element count equals the summed
ledger primitive count, on every tracked fixture.

**Landed.** The identity holds with one element unclaimed by construction — the
canvas ground, written by `Canvas.write` itself, which is the whole sheet in the
paper colour beneath every layer and can therefore occlude nothing. It is not
recorded because it belongs to the canvas rather than to any page, and the eight
pages of a split File 2 slice one ledger between them: attributing a
whole-canvas object to page eight would be a worse answer than naming the
exception. The test states it as `drawn - 1 == claimed` and says which one.

### E2 — a casing may not erase a physical object

`§16a` classifies the casing as presentation and the equipment body as physical,
and `§16i` forbids the overlay of one on the other. The remedy is fixed by the
clause and is not a layout trick: the casing is decoration, so the casing is
what gives way. It is withheld on the segments that cross a drawn body, and the
route line — which paints its own ink and hides nothing — is untouched.

Acceptance: zero casing-over-body overlaps on every tracked fixture, and the
routes still carry a casing everywhere else, which is where they needed one.

**The first design was wrong and measurement caught it.** The cheap fix is one
number: put casings on a layer below equipment, and nothing they can erase is
ever above them. Measured before doing it — casings interrupt an *earlier route*
at **38 crossings** on the tracked facility, and that interruption is what tells
a reader two lines cross rather than join, which `§16i` requires ("branches and
convergences are unambiguous"). Lowering the layer would have traded 8 erased
bodies for 38 ambiguous junctions.

So the casing keeps its layer and gives way only where it must. `render/casing.py`
clips it: Liang–Barsky against each obstacle grown by half the casing's own
stroke width, the surviving parts emitted as subpaths of the same element. The
obstacle set is read off the ledger rather than re-derived from the model, so
the strip cleared is the rectangle the body was actually drawn in — and it is
the three roles `§16i` names, the footprint, the identifier and the dimension
annotation.

Diagonals are clipped by the same arithmetic although every route this build
draws is orthogonal. Relying on that would make the first diagonal one erase a
body in silence. An arc is refused rather than approximated.

**Landed.** 8 overlaps to 0; all 38 crossing breaks kept; 32 gates passing and 2
not applicable on the supplied facility, unchanged. The flow and route loops now
paint after the cards — the canvas sorts by layer at write time, so the file is
unchanged, and what moving them buys is a ledger that holds the bodies at the
moment a route asks what it may not paint over.

### E3 — `G42_RASTER_RELEASE`, and the phase it needs

`§16k` runs "after rasterisation". Rasterisation currently happens inside
`report()`, which runs *after* `validate()`, so there is no phase in which a
post-raster gate could execute. `§16j` wants a pass "before rasterisation, and
again after" and is blocked on the same missing phase.

`§16h` already says what shape the fix takes — the raster "is written once,
closed, reopened and verified" — so rasterisation moves ahead of validation as
its own pipeline step writing the PNG beside the vector, and `GateContext`
gains what was written.

`G42` then checks what only the bytes can answer:

- the raster exists, is non-empty and decodes;
- its pixel extent carries the whole `viewBox` — measured, the aspect agrees to
  1 part in 10⁵ (20.039537 against 20.039333 at 1500 px across), which is the
  rounding of one integer height and is the tolerance to state;
- every element in the file is accounted for by the ledger (E1's identity, now
  read from the emitted bytes rather than from the canvas);
- nothing mandatory falls outside the canvas: each structural record of `§16b` —
  the two lanes and the legend container — maps to a pixel rectangle inside it.

**Landed.** `render/release.py` writes the raster, closes it, reopens it and
decodes what came back — §16h's sentence verbatim, and the reason a record is
built from the file rather than from the bytes about to become it: a record
filled in before the write says the same thing after a short write, a full disk
or a truncating filesystem, which are the failures a release gate is for.

Measured before the gate was written, on both tracked fixtures: the raster's
pixel height matches its `viewBox` **exactly**, not merely closely — 30,059 for
the supplied facility and 3,695 for the equipment matrix. The gate allows one
pixel because that is the rounding of one integer, and a tolerance larger than
that would stop distinguishing a rounded edge from a cropped drawing.

**And building it found one more thing.** `run_gates` rebuilt the gate context
field by field on each iteration, so `rasters` was dropped the moment it was
added: every gate reading it saw an empty tuple and reported NOT_APPLICABLE — a
check that never ran, recorded as one that did not apply, which is the failure
this whole layer exists to prevent. Six tests caught it at once. The rebuild is
`replace(ctx, results=...)` now, which cannot be forgotten the next time the
context grows.

The supplied facility releases with **33 gates passing and 2 not applicable**.

**What `G42` will not claim.** `§16k`'s closing sentence asks for a blank-area
scan over every building envelope. That is `§16l`'s unmapped-void figure, which
this build reports at 35.6% and cannot gate, for the reason `b26b065` gives: no
wall record, no residual-area record, no `§8e-2` audit, so no input could
produce another answer. `G42` states the same limit rather than implying the
scan happened.

## Risks

1. **E1 changes ledger contents, and gates iterate ledgers.** A gate that walks
   every entry and assumes each is a route, a body or a text run will now meet a
   casing. Expect the diff in the gates, not in the drawing.
2. **E2 changes pixels.** Any test asserting a route's `d` string will move.
   Assert that the casing stops and restarts, not where.
3. **E3 moves rasterisation ahead of validation**, so a run that fails to
   rasterise now fails earlier and louder. `report()` must stop re-rasterising
   rather than doing it twice.
4. **`report/file3.py` rasterises its own diagrams** through the same function.
   Check it before assuming E3 is contained to `pipeline.py`.
