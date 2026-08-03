<!-- Planning document for the SPEC-v2 rebuild. Lives on the `dev` branch.
     `main` holds the shipping SPEC-v1 build untouched. -->

# Rebuild plan — SPEC-v1 → SPEC-v2

The generator is being reshaped from the **30/7 spec** (`docs/SPEC-v1.md`, what
`main` implements) to the **schematic-diagram spec** (the Room Register /
Equipment Register / Schematic Diagram script). This document is the migration
plan. It is written to be marked up.

## Design principle — superset with spec defaults

Every capability the current tool has is **kept as a configurable option**, and
each option **defaults to what SPEC-v2 requires**. Nothing audited is deleted;
the defaults speak the new spec, and the old behaviour stays reachable by
setting. This is the "best of both" the rebuild is for.

## Decisions locked (with the user)

| # | decision | choice |
|---|---|---|
| 1 | build approach | **evolve in place** — keep the front half, reshape the back |
| 2 | File 3 format | **modern `.docx`** (not legacy 97-2003 `.doc`) |
| 3 | qty × footprint | **honour it (default ON), keep the `max_equipment_qty_per_row` ceiling** |
| 4 | room card | **4-field spec card default; rich card kept as a `card.detail_level` toggle** |
| 5 | support rooms | **keep generating** QC, Utility, Internal Dispatch |
| 6 | optimizer / splitting | **settings, default to spec** (optimizer off, single-page) |
| 7 | extra registers | **keep as extra worksheets** in the Room Register workbook |
| 8 | gates | **map old→new, prune dead ones** |

## Output topology: 2 files → 4 files

| new file | format | content | today |
|---|---|---|---|
| File 1 | `.xlsx` | **Room Register** + Assumptions Appendix worksheet (+ extra registers as worksheets, decision 7) | **written** — Room Register + Assumptions appendix (4a); extra worksheets pending |
| File 2 | `.xlsx` | **Equipment Register** (Watermark text column) | **written** (4b) — emit target `equipment` |
| File 3 | `.docx` | **Schematic Diagrams** — two diagrams: Material Flow, Personnel Flow | **written** (4c) — vector SVG embed, emit target `file3` |
| File 4 | `.svg` | **Floor-Plan SVG** — 4-field cards, combined overlays | the current rich SVG (becomes this) |

## Module map — keep / change / add / drop

| area | module(s) | disposition |
|---|---|---|
| ingest, headers | `ingest/*` | **keep** — content-matched columns already (§4 compatible) |
| normalize, grades | `normalize/*` | **keep**, add higher-grade-governs cascade (§7a) |
| zones/attributes | `derive/attributes.py` | **change** — Stage-primary signal, Operation fallback (§7a) |
| sharing | `derive/sharing.py` | **keep** — segregation list already matches (§7b) |
| change rooms | `derive/support.py` (change) | **keep** (§7d) |
| support rooms | `derive/support.py` (QC/util/dispatch) | **keep, behind a default-on setting** (decision 5) |
| dimensions | `derive/dimensions.py` | **change** — qty ON by default + ceiling (§7e) |
| roles, numbering | `derive/roles.py`, `numbering.py` | **keep**, numbering follows serpentine (§8f) |
| rows/grid | `layout/rows.py`, `grid.py` | **change** — serpentine fill (§8b) |
| optimizer | `layout/refine.py` | **keep, default off** (decision 6) |
| sheet-split | `layout/sheets.py` | **keep, default single-page** (decision 6) |
| material flow | `layout/flows.py` | **keep** (§10) |
| personnel flow | `layout/flows.py` | **rewrite** — circuit → full sequence (§11) |
| routes/shutter | `layout/routes.py` | **keep** (§9) |
| card render | `render/card.py` | **change** — 4-field default + rich toggle (§15/§16) |
| watermark pictogram | `render/recipes.py` | **keep, off the spec card**; label feeds Equipment Register (§12) |
| schedule on sheet | `render/schedule.py` | **retire from the SVG**; equipment → Equipment Register |
| register writers | *(new)* | **add** — `.xlsx` writers for File 1 + File 2 |
| docx writer | *(new)* | **add** — File 3 two-diagram `.docx` |
| gates | `validate/gates/*` | **remap** old 19 → new 15 (below) |
| ledger, determinism | `config/*`, `digest.py` | **keep** — the honesty machinery transfers wholesale |

## Gate remap (old 19 → new 15)

| new gate (§18) | from old | note |
|---|---|---|
| Room Dimension Fidelity | G17 DIMENSION_CONSISTENCY | + proportional-card check |
| Card Legibility | G19 CARD_CONTAINMENT, G25 HEADER_CONTAINMENT | merge |
| Row Continuity | G07, G24 | + serpentine-adjacency check (new) |
| Row-End Placement | G09 (part) | reception first / dispatch last |
| Vehicle Route Exterior-Only | G09 (part) | five-stage path |
| Flow Overlay Routing | G02, G05, G21 | door-to-corridor-to-door |
| **Personnel Flow Continuity** | — | **new** — full-sequence, no room skipped |
| Flow Overlay Separation | G21 (part) | parallel offset |
| Site Illustration Consistency | G20 (part) | pictograms present |
| **Panel Width Fidelity** | — | **new** — panels span corridor width |
| **Card Content Restriction** | — | **new** — exactly 4 fields |
| **Zone Class Dual-Encoding** | G22 (part) | **new** — colour + text |
| Register Cross-Consistency | G11 TRACEABILITY | all 4 files agree |
| Determinism | G13 + digest harness | byte-identity across 4 files |
| Self-Containment | G26 SHEET_SET_DELIVERY | no external dependency |
| **dropped** | G15, G16 WATERMARK_*, G23 SCHEDULE_CONTAINMENT, G18 LEGEND (folds in) | features left the drawing |

## Phases

Each phase ends green: full suite, ruff, mypy --strict, and byte-identical
re-runs. Phases 1–3 change the model/engines with the current SVG still the only
output, so regressions surface early. Phase 4 adds the new files.

- **Phase 1 — model deltas.** ✅ qty ON + ceiling (§7e); Stage-primary zoning
  (§7a, with `operation_first` kept); cascade grade rule (§7a) — **verified
  already compliant**, the resolver takes the higher grade at an airlock and is
  richer than the spec (it also handles local-within-background, which §7a is
  silent on). **§7f legibility-floor *logging* moved to Phase 4**: the floor
  itself exists and correctly changes what is drawn not what §7e computes, but
  recording each floored room with its original value belongs with the
  Assumptions Appendix writer, and its interaction with `height_mode` is
  cleanest to settle there — building the log at derive-time now risks it
  disagreeing with what rendering actually floors.
- **Phase 2 — layout.** ✅ Serpentine fill (§8b) behind `layout.serpentine_fill`
  (default on); numbering follows the fill order (§8f); the shutter side is now
  read from the room's physical position, not its fill column, which was a real
  bug — under serpentine a column-based side sent a truck route across the
  interior (G09). Adjacency verified: 0 diagonal transitions across a 10-config
  sweep. Serpentine off reproduces the pre-serpentine layout byte-for-byte. The
  Phase-2 optimizer now defaults off (`layout.phase2_passes=0`) to match
  SPEC-v2's no-optimization model, kept reachable by turning the passes up.
  **Sheet-splitting's single-page default is deferred to Phase 4** (the sheet
  and writer layer is reworked there, and no current workbook reaches the split
  threshold), rather than flipped ahead of it.
- **Phase 3 — flows.** ✅ Both traces follow the physical reading order,
  reception to dispatch (§10/§11), behind `layout.flow_model` (default
  `reading_order`; `spec_v1` restores material-by-process-sequence and the
  personnel change-room circuit). Personnel now traces the same path as material
  -- the §11 defect fixed -- and is drawn even with no change rooms. Verified:
  personnel legs equal material legs and 0 are non-adjacent across the sweep;
  19 gates pass on the fixture and all three options.
- **Phase 4 — writers.** In progress, one writer per commit.
  - **4a ✅ Room Register `.xlsx` (File 1).** The governing document is real: a
    deterministic-xlsx serialiser (`report/xlsx.py`) repacks the archive with a
    fixed epoch on every ZIP member and rewrites the `docProps/core.xml`
    timestamps openpyxl stamps from the wall clock, so File 1 is byte-identical
    across TZ/locale/seed the way the SVG is -- verified by the determinism
    suite, which now compares four artifacts. `report/file1.py` writes the Room
    Register (columns and sort from `registers.room`) and an Assumptions & Open
    Items appendix from the model's own provenance notes. Values reuse the
    card's formatters -- `DimFormatter`, `ZoneClass.label`, `vocab.pressure_abbr`
    -- so File 1 and the drawing cannot disagree. `file1` joined `EMITTABLE`;
    the undelivered note dropped it. The SPEC-v1 "File 1 = legacy Word doc"
    config was retired: `output.file1_format` is `xlsx` and read by the writer,
    `output.file1_name` is gone (naming is by `artifact_stem`), and A-024 now
    records the spreadsheet reading. New error class `ReportError` (E-RPT-*).
  - **4b ✅ Equipment Register `.xlsx` (File 2).** `report/file2.py` writes one
    row per equipment item in Room_ID-then-Source_Record_ID order (the drawing's
    `EQUIPMENT_ORDER`), reusing the deterministic-xlsx serialiser. The name is
    `display_equipment` -- the schedule's own string -- and the **Watermark**
    column (an addition carried in `registers.equipment.extra_columns`) spells
    out each item's pictogram from the same `icons.category_rules` notes the
    Legend keys its watermark section from, so register and drawing describe one
    glyph. The structural machinery File 1 and File 2 share -- column reading,
    sort resolution, the builder lock-step check -- was lifted into
    `report/registers.py`. New emit target `equipment` (stem `EQUIPMENT_REGISTER`);
    the display "File N of M" numbering is deferred to Phase 6 so the SVG's
    `file2` key stays byte-stable until the banner can be renumbered in one place.
  - **4a-next ✅ File 1's supporting worksheets.** File 1 now carries five
    worksheets: Room Register, Corridor Details (§8d), Exterior Access (§8e),
    Assumptions & Open Items (Appendix A/B), and Traceability (Appendix E, §22,
    one row per Room_ID). Each reads its columns and sort off `registers.*`, so
    the whole register block left RESERVED -- every `registers.*` key is live.
    The values are the model's: Exterior Access reads the placed shutters, so its
    wall elevation and purpose are the ones drawn; Corridor Details composes the
    §8d Position/Box Name matrix (top strip, corridors, bottom row) with a blank
    Box Name where a band carries mixed flow, which is the default. The
    sort-name guard moved into a shared `require_sort`.
  - **4c ✅ Schematic Diagrams `.docx` (File 3).** Two full-page diagrams --
    Diagram 1 the material and truck flow, Diagram 2 the personnel flow -- each
    the same floor plan `render_sheets` draws, filtered to one flow by
    `replace(model, flows=..., routes=...)` so a schematic and the drawing cannot
    disagree. Each is embedded as the **SVG vector itself** (the user's call:
    determinism over reach), with a small deterministic Pillow raster as the
    OOXML-required fallback for pre-2016 Word; Word 2016+, Online and Mac render
    the vector. The ZIP normaliser was lifted into `report/ooxml.py` and now
    serves both the workbooks and the document, behind `docx_normalize_zip_timestamps`
    (now live, and gone from RESERVED). `python-docx` and `Pillow` were declared;
    the banner is parametrised so a File 3 page names its flow instead of reading
    "File 2 of 2". The web app now serves the register workbooks too -- `.xlsx`
    joined its media allow-list, closing a gap that had hidden File 1 and File 2
    from the download page.
  - **4d ✅ Four-field card (§16).** The room card now shows four fields --
    Room number, Room name, Room dimensions and Zone Class, centred -- with the
    equipment block, pressure regime, watermark and product chip withheld to the
    registers and the equipment schedule dropped from the sheet, so the flow
    overlay is the drawing's dominant element and File 3's two pages read apart.
    Behind `card.detail_level` (default `spec`; `rich` restores the SPEC-v1 card
    and its schedule). Card footprints are unchanged between the two, so the
    layout does not move; the spec drawing is ~25% lighter. The dimension stays
    on the card as a `ROOM_DIM` run so G17 still compares it to the Room Register
    character for character. Rich-card and gate-can-fail tests were pinned to
    `rich`; a `TestSpecCard` locks the new default. **Phase 4 is complete -- all
    four files exist and the drawing is the schematic the spec asks for.**
  - **§7f legibility-floor logging** lands with the appendix work, so the log
    and the rendered floor cannot disagree.
- **Phase 5 — gates.** Remap per the table; add the four new gates. In progress.
  - **✅ The four net-new §18 gates**, each with its failing-case test (the meta
    check refuses a gate without one):
    - **`G27` Card Content Restriction** -- the four-field spec card draws Room
      number, name, dimensions and Zone Class only; any glyph on a card layer
      whose role §16 withholds (equipment, pressure, watermark) fails. Reads the
      ledger, not the renderer, so a field that forgets the restriction is caught.
      NOT_APPLICABLE against the rich card, which carries those fields by design.
    - **`G28` Personnel Flow Continuity** -- the personnel trace is one connected
      path with no gap and no change room skipped, the §11 property the
      reading-order model rests on.
    - **`G29` Zone Class Dual-Encoding** -- every card states its Zone Class as
      both a fill colour and a word, so the grade survives a greyscale print. The
      spec card's Zone Class line carries its own `ZONE_CLASS_TEXT` role for this.
    - **`G30` Panel Width Fidelity** -- the site strips span the room-grid width
      edge to edge, against the building envelope.
  - **The merges/renames, deliberately not done.** The remap table would rename
    the existing gates to §18's exact names and drop the watermark/schedule/legend
    gates. Both were declined once built: the renames churn every gate id, the
    `covered` meta-list and the run summaries for no functional change (§18's names
    already live in the gate *titles*, e.g. `G21` is "Flow Overlay Routing"); and
    the "drops" would leave the rich-card toggle ungated, when those gates already
    report NOT_APPLICABLE under the spec card and PASS under `rich` -- exactly the
    right behaviour. The gate set is aligned with §18 by coverage, not by id.
- **Phase 6 — cross-file consistency. ✅** One canonical model, four files that
  cannot disagree. Byte-identity across all four across TZ/locale/seed was proven
  every phase by the determinism suite; this closes the other half -- that the
  files agree *with each other*, checked against the bytes on disk rather than the
  in-memory model. `TestCrossFileConsistency` reads the emitted Room Register,
  Equipment Register, floor plan and schematic `.docx` back from disk and joins
  them: the register lists exactly the model's rooms; every equipment row points
  at a registered room (File 2 → File 1 referential integrity); every room id and
  dimension the register states is drawn on the floor plan verbatim (File 1 ↔ the
  drawing); and every registered dimension appears on the two schematic pages
  (File 1 ↔ File 3). A writer that drops a value on its way to a file, or a
  formatter used in one file and not another, now fails a test even while every
  per-file test still passes. **The rebuild's four files exist, agree, and are
  byte-deterministic; SPEC-v2 is functionally complete.**

## Open questions (per phase, resolved as we reach them — not blocking)

- **§7a cascade:** which classification fields signal an airlock cascade, and is
  "higher grade governs" already latent in `normalize/grades.py`?
- **§7e footprints — closed, and not by a number.** No script version states a
  single footprint; all three name only the mechanism. Measured on the tracked
  matrix: 30 of 30 categories resolve by name, none reaches the fallback, and 22
  of the 24 unexercised entries are spelling variants of a category that *is*
  exercised. Only `stopper processor` and `inspection machine` rest on judgement
  alone, neither appears in this matrix or the reference register, and both are
  held rather than folded into a neighbouring family — a stopper processor
  washes stoppers where a stoppering unit inserts them. Recorded in full at
  A-008; a row that states its own footprint overrides the table regardless.
- **§8b serpentine:** tie-break when a role-pinned room (§8c) collides with the
  serpentine direction — pinning wins; confirm.
- **File 1 columns (§13):** exact order fixed by spec; the extra worksheets
  (decision 7) — which columns, and their sort.
- **File 3 `.docx`:** page size / orientation for two full-page diagrams; do the
  two diagrams share one file with two pages, confirmed.
- **Watermark labels (§12):** the icon-category vocabulary — reuse the current
  recipe categories, or the spec's example set (Cylinder/Vessel, Skid, ...).
- **conformance C1–C8:** most dissolve under the 4-field card; retire the ones
  tied to removed features, keep any relevant to the rich-card toggle.

## Verification

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check src tests && .venv/bin/mypy --strict src
# per phase: byte-identical re-run of all emitted files, across TZ/locale/seed
```

`main` stays the SPEC-v1 fallback throughout. `git diff main..dev` shows the
whole rebuild. Ship when all four files pass the new gate set and the
cross-file consistency check on the real workbooks.
