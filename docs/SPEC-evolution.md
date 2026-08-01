# PharmaLayout — spec evolution (v1 → v2 → v3) and where the code sits

Three versions of the generator specification exist. They are not three
different tools — they are one generator's spec at three stages. This document
maps how they relate, and which one the code is actually being built to today,
so a reader does not assume `SPEC-v1.md` is the live target (it is not).

The numbering follows the repository's own convention: **v1** is the original
Layout Generator, **v2** is the register + Schematic-Diagram redesign the code is
currently being built to (the `spec-v2` commit scope), and **v3** is the newest
`Facility_Generator` doc.

| | **v1** — `SPEC-v1.md` | **v2** — `SPEC-v2.md` | **v3** — `SPEC-v3.md` |
|---|---|---|---|
| Source docx | `Room_driven_Layout_Block_diagram…build 30/7` | `Room_Register_Equipment_Register_Schematic_Diagram_Script` | `Facility_Generator_Instruction_Script` |
| Source modified | 2026-07-30 09:44 | 2026-08-01 23:53 | **2026-08-02 04:45 (newest)** |
| Title | Facility **Layout** Generator | Room/Equipment Register **and Schematic Diagram** Generator | Equipment/Room Register, SVG **and Plot-Schematic** Generator |
| Sections | 25 (monolithic) | 19 | 20 |
| Output files | **2** | **4** | **4** |
| Registers are… | sections inside one Word `.doc` | standalone `.xlsx` | standalone `.xlsx` |
| Execution model | none | none (single pass) | **modular, checkpointed (tool-budget contract)** |
| Scale claim | 2 → 200 drugs | 1 → 200 | 1 → 250 |
| **What the code targets** | superseded | **≈ yes — active `spec-v2` build** | not yet |

## What the code is being built to today: v2

`src/pharma_layout/pipeline.py` runs one in-memory pass:

```
extract → normalize → derive → layout → render (svg) → validate → report
```

The `report` stage ([pipeline.py:237](../src/pharma_layout/pipeline.py)) writes,
gated by `output.emit`:

- **File 1 — Room Register `.xlsx`** ([report/file1.py](../src/pharma_layout/report/file1.py)) — the governing artefact. Its own docstring is explicit: *"a spreadsheet, not the legacy Word document the first spec asked for under §6: the schematic-diagram spec makes the registers the governing artefact."* That sentence is the code choosing **v2 over v1**.
- **File 2 — Equipment Register `.xlsx`** ([report/file2.py](../src/pharma_layout/report/file2.py)).
- **File 3 — Schematic Diagrams `.doc`** ([report/file3.py](../src/pharma_layout/report/file3.py)) — two full-page diagrams, material/truck flow and personnel flow, each an embedded SVG.
- **Floor-Plan SVG** ([render/sheet.py](../src/pharma_layout/render/sheet.py)) — plus `model.json` / `validation.json` machine traces, which the code itself labels "not deliverables."

That output set — Room Register, Equipment Register, Schematic Diagrams doc,
Floor-Plan SVG — is **v2's four-file set, in v2's order**, and the recent
`spec-v2`-scoped commits (File 1's supporting registers, File 2 with watermark
labels, File 3, the personnel-trace styling) are the ongoing build of it. The
code is past v1, and is not yet on v3.

## v1 → v2 : the architectural break

v1 emits **one Word "Governing Document"** that *contains* the Room / Equipment /
Utility / HVAC registers as sections, plus a floor-plan diagram — two files
total. v2:

- **Promotes every register to its own `.xlsx`** and makes the registers, not a
  Word narrative, the governing artefact.
- **Consolidates** v1's ~12 scattered layout sections (§7 layout principle, §9
  numbering, §11 change room, §12 shared room, §14 constraint layout, §15
  optimization, §16 QC grouping, §17 utility grouping, §18 diagram rules…) into
  two named engines: **Canonical Facility Data Model** + **Layout Engine**.
- Adds a **Schematic Diagrams `.doc`** (material-flow + personnel-flow) and a
  **standalone Floor-Plan SVG** as discrete files.

Carried through unchanged: the determinism/reproducibility contract (v1 §24 →
v2 §17 → v3 §18), the assumptions appendix (v1 §21–22 → v2 §19 → v3 §20),
"physical room-and-corridor layout, never a process-flow chart," and the
single-input-workbook rule.

## v2 → v3 : the gap the code still has to close

v3 and v2 share the same architecture (Canonical Facility Data Model + Layout
Engine + four files). v3 is v2's refinement, roughly five hours newer, with four
substantive changes — each is a concrete work item for the code:

1. **Modular execution model (v3 §4) — the headline.** v3 runs as *four
   sequential, independently-bounded modules, one per output file*, each writing
   its result to disk and handed off on-disk to the next: *"the structural fix
   for step-limit / tool-limit exhaustion during execution"* — resumable, with no
   module holding the whole facility in memory. **The code is a single in-memory
   pass** (`render` then `report`), so this is the largest change: split the
   pipeline into four checkpointed modules that persist and read back registers,
   with hard barriers between them.

2. **File 3 is replaced, not kept.** v2's File 3 (the two-diagram Schematic
   `.doc`, which the code implements as `report/file3.py`) is **dropped** in v3.
   The material/personnel/truck flow overlays move **onto the Floor-Plan SVG**,
   and the fourth output becomes a **Plot-Schematic & Area-Programme `.doc`**
   (v3 §17): an engineered facility area programme (net room area, airlocks/
   gowning, primary circulation, wall/partition, HVAC technical space as named
   line items), building-gross-vs-site-area, a plot-dimension derivation matrix,
   and a plot-fit schematic. **None of this square-footage / area-programme
   output exists in v2 or in the code today** — it is a new writer.

3. **Output order swaps to Equipment-Register-first.** v3 emits the Equipment
   Register as File 1 / Module 1 (the code has Room Register first), because
   equipment footprints feed the room-door sizing and the equipment
   illustrations that later modules need.

4. **Two new Layout-Engine subsections** (v3 §9): **9g Persisted Layout Fields
   (module hand-off)** — the Room Register must carry enough to *reconstruct* the
   layout so Module 3 rebuilds the SVG from the registers rather than
   re-deriving it from the matrix; and **9h Room Door Dimension Engine** — room
   door width sized from the largest linked equipment footprint so equipment can
   be moved in and out. The code sizes doors in its `layout` stage, but v3's
   specific rules (persist-for-reconstruction, door ≥ equipment footprint,
   computed from the Equipment Register) are additions.

### Suggested sequencing if you adopt v3

The two register `.xlsx` writers already exist and largely satisfy Modules 1–2.
The cheapest ordering to reach v3:

- **First (pure addition):** add the §17 Area-Programme / Plot-Schematic writer
  as a new File 4 — it is net-new output with no conflict against current code.
- **Then (swap):** retire `report/file3.py`, fold its flow overlays into
  `render/sheet.py` (the SVG), and add the §9h door-dimension rule + §9g
  persisted fields so the SVG can be rebuilt from the registers.
- **Last (structural):** introduce the §4 module boundaries — persist each
  register, read it back, and put hard barriers between modules — once the four
  outputs themselves match v3.

## Files

- [SPEC-v1.md](SPEC-v1.md) — v1, the original 2-file Layout Generator (superseded).
- [SPEC-v2.md](SPEC-v2.md) — v2, the 4-file register + schematic redesign (the active `spec-v2` build target).
- [SPEC-v3.md](SPEC-v3.md) — v3, the modular pipeline + area-programme spec (newest; not yet built).
