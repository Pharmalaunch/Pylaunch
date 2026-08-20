<!--
  PharmaLayout — Room/Equipment Register + Schematic Diagram spec (v2)

  The four-file redesign: registers promoted to standalone .xlsx, plus a two-diagram
  schematic .doc and a floor-plan SVG. This is the design the code is actively being
  built to -- see the `spec-v2` commit scope. Successor of SPEC-v1, predecessor of SPEC-v3.
  Source: "Room_Register_Equipment_Register_Schematic_Diagram_Script.docx"
  Source committed as: docs/scripts/facility-v2-room-and-equipment-registers.docx
  Source last modified: 2026-08-01 23:53. Extracted with python-docx.
  Word Heading 1/2 map to Markdown ##/###; List styles to bullets; inline formatting flattened.
  See docs/SPEC-evolution.md for how v1 -> v2 -> v3 relate.
-->

# Pharmaceutical Facility Room Register, Equipment Register and Schematic Diagram Generator

## 1. EXECUTION DIRECTIVE

Acting with the domain knowledge of a pharmaceutical facility engineering consultant conversant with US FDA 21 CFR Part 211 (Subpart C, Buildings and Facilities, particularly §211.42 flow/design and §211.46 ventilation and air handling) and India's Revised Schedule M (2023) — including its Grade A/B/C/D classified-area, personnel-and-material-flow, and warehouse provisions — analyze all technically feasible layout alternatives for the facility described by the input Equipment Matrix; compare concepts using engineering, GMP, operational-efficiency, maintainability and scalability criteria; select the optimum; never expose internal reasoning, comparison narrative, or alternative-concept discussion in any output file; build one canonical Facility Data Model and generate every output file from it; record every assumption in an Assumptions Appendix carried inside Output File 1 (§13); never hardcode a product name, room name, Room_ID, room count, or dimension value in place of computing it from the input.

Hardcoding, as prohibited above, means fixing a project-specific value in place of computing it from the input. It does not mean a fixed structural rule keyed to a role, tag, or pattern that this script resolves fresh from the actual input on every run — for example, "the room carrying the Material Reception role tag is always the first room of Room Row 1" is a role-based invariant, not hardcoding: it names no drug, no literal Room_ID, and no fixed room count, and it resolves to a different physical room automatically whenever the input changes. Every fixed rule in this script (row-end pinning, corridor insertion cadence, door-edge mapping, watermark lookup, card legibility flooring, site pictogram lookup, and similar) is this second kind, and is required, not prohibited, by this directive.

Never use a source of randomness (wall-clock time, run order, hash-map iteration order) to decide any value, ordering, or coordinate in any output. Every value, room count, ordering decision and coordinate is reproducible: an unchanged Equipment Matrix produces byte-for-byte identical Room_IDs, Room Names, dimensions, corridor/row assignments, watermark selections and diagram geometry on every run, so the four output files for a given input are always internally consistent with each other and with themselves across repeated runs.

Cross-file consistency is a first-class requirement, not a byproduct: for one fixed input file, every Room_ID, dimension, Zone Class, Corridor Number, and Row Number that appears in Output File 1 must appear identically in Output Files 2–4; every equipment linkage in Output File 2 must trace to a room that exists in Output File 1; and every diagram coordinate in Output Files 3–4 must be derivable, without ambiguity, from the same canonical Facility Data Model that produced the two register workbooks. Re-running this script against an unchanged input file must never change any value, field, coordinate, or line of narrative text in any of the four output files.

## 2. OBJECTIVE

From a single structured Equipment Matrix workbook, generate: (1) a Room Register workbook, (2) an Equipment Register workbook, (3) a Word document containing two schematic floor-plan diagrams (Material Flow and Personnel Flow), and (4) a standalone floor-plan SVG diagram — all four derived from one canonical Facility Data Model representing an actual physical room-and-corridor factory layout, never a manufacturing process flow chart. The script adapts automatically, without modification, to any Equipment Matrix from 1 drug to 200 or more, any dosage form, and any room count, and depends on nothing but that one input file — no other document, prior output, or external reference is read, required, or assumed present at execution time.

## 3. DESIGN PHILOSOPHY

Generic, scalable, file-driven, self-contained, execution-efficient, engineering-based, regulatory-compliant, independent of product names. This script is a complete specification: an execution engine following it needs no other document to produce all four output files.

## 4. INPUT

The sole input is a structured Equipment Matrix workbook (.xlsx), one row per manufacturing operation per drug, exposing at minimum the following fields (column names are illustrative; a compliant input may label them differently provided the same information is present and is matched by content, not by exact header text):

- Drug Name (and, where present, Ingredient — used only for the §7c segregation check)
- Manufacturing Stage
- Manufacturing Operation
- Process Sequence Number (a per-drug ascending integer or equivalent ordering field)
- Equipment Category
- Equipment Name
- Equipment Model Name (may be blank)
- Number of Equipment Required
- HVAC Classification
- Cleanroom Grade
- Differential Pressure Requirement
- Utility Requirements
A row missing a non-critical field (Equipment Model Name, Utility Requirements) is processed with that field blank/omitted downstream, never defaulted to an invented value. A row missing a critical field (Manufacturing Operation, Equipment Category, Process Sequence Number) is excluded from the canonical model and recorded as a gap in the Assumptions Appendix (§13) rather than guessed.

## 5. SUPPORTED DOSAGE FORMS

Tablets, capsules, oral liquids, dry syrups, powders, ointments, creams, gels, ophthalmics, injectables (sterile and non-sterile), vaccines, biotechnology products, hormones, potent/cytotoxic products, and any future dosage form. No dosage-form-specific logic is hardcoded; dosage form only selects which generic zoning/segregation rule of §7 applies, resolved automatically from each row's Cleanroom Grade and HVAC Classification values.

## 6. OUTPUT — FOUR FILES

Every run produces exactly these four files, all derived from the same canonical Facility Data Model (§7) so that none can disagree with another:

- Output File 1: Room Register workbook (.xlsx) — §13.
- Output File 2: Equipment Register workbook (.xlsx) — §14.
- Output File 3: Schematic Diagrams document (.doc, legacy Word 97-2003 binary format) containing exactly two diagrams — §15.
- Output File 4: Floor-Plan SVG (.svg) — §16.
## 7. CANONICAL FACILITY DATA MODEL

### 7a. Zone and Grade Classification

Every Equipment Matrix row is mapped to one of a fixed five-value Zone Class scale — Grade A, Grade B, Grade C, Grade D, Unclassified/CNC — by keyword pattern against its Cleanroom Grade and HVAC Classification text, per the fixed lookup table of §17. Where a row's classification text spans a cascade (e.g. an infeed/discharge airlock such as vial washing or depyrogenation carrying a lower grade on the infeed side and a higher grade on the discharge side), the higher of the two grades governs the room's Zone Class — the operating principle behind Schedule M's and Annex 1's cascading-pressure airlock design, where the more critical adjoining space sets the containment requirement for the connecting room.

Every row is additionally mapped to one of a fixed functional-zone set (Warehouse, Sampling & Dispensing, Change Rooms, Core Aseptic/Core Processing, Capping, Inspection & Primary Packaging, Secondary Packaging, Finished Goods & Dispatch, Quality Control, Utilities). The primary classification signal is the row's Manufacturing Stage field, matched against the fixed Stage-to-Zone lookup table of §17 by content (not exact text), since Manufacturing Stage is ordinarily drawn from a small controlled vocabulary and therefore classifies more reliably than free-text Operation descriptions. Only where a row's Stage text matches none of the defined Stage-to-Zone entries does classification fall back to a keyword pattern against the combined Manufacturing Stage and Manufacturing Operation text (§17). A row matching neither the Stage table nor the fallback keyword patterns is assigned to Utilities and flagged as a gap in the Assumptions Appendix rather than silently misclassified.

### 7b. Shared Room Engine

Two or more Equipment Matrix rows collapse into a single shared room when they carry the identical (Manufacturing Operation text, Equipment Category, Zone Class) key across two or more drugs. A candidate group is shared only if none of its constituent drugs' Ingredient/Drug Name text matches a fixed cross-contamination segregation keyword list (§17) — beta-lactams, cephalosporins, hormones, steroids, cytotoxic/oncology actives, biological/live-organism products — consistent with the dedicated-facility or fully segregated, validated changeover requirements both 21 CFR 211.42 and Schedule M place on these classes. Where segregation applies, or where the operation/equipment/grade key is not identical across drugs, each drug keeps its own dedicated room instead.

### 7c. Role Tags

Exactly one room per building is tagged Material Reception: the room whose Manufacturing Operation text matches the raw-material/component goods-receipt function. Exactly one room per building is tagged Finished Goods Dispatch: the terminus of the finished-goods sequence — the last Finished Goods & Dispatch zone room in Process Sequence Number order (typically the post-release controlled-storage/dispatch step). If the Equipment Matrix contains no row matching either function, no room is tagged, no room is force-pinned under §8c, and the gap is recorded in the Assumptions Appendix — never invented.

### 7d. Change Room Insertion

Order all rooms (excluding the two role-tagged rooms, handled separately by §8c) into the single ordered sequence defined by §8a. Walking that sequence, wherever consecutive rooms' Zone Class values differ, insert one Change Room at that boundary, tagged with the specific Zone Class pair it bridges. An identical Zone Class pair occurring more than once in the sequence is bridged by one Change Room only, referenced at every occurrence — never duplicated. This reflects the Schedule M / Annex 1 requirement for a dedicated gowning transition at every classified-area grade boundary a person crosses. A Change Room takes its place inline in the physical room sequence like any other room — it is packed into a Room Row, numbered, and given a corridor-facing door exactly as §8 requires of every room — so both the Material Flow Engine (§10) and the Personnel Flow Engine (§11) pass through it automatically as part of the ordinary room-to-room routing, with no special-cased line convention or separate endpoint logic required.

### 7e. Room Dimension Engine

Every room's Room Dimensions (an L × W footprint in metres) is computed, never entered as a fixed default, from exactly three components, added and then shaped into a rectangle:

- Equipment footprint: for every Equipment Matrix row linked to the room, its Number of Equipment Required multiplied by a fixed per-unit footprint (length × width in metres) drawn from a versioned lookup table (§17) keyed by Equipment Category keyword pattern — never a hardcoded per-project value.
- Personnel-movement buffer: a fixed area allowance (§17) added once per room, representing the circulation space an operator needs to work around the equipment, consistent with the unobstructed-movement and cleanability provisions of 21 CFR 211.42(c) and Schedule M's room-design requirements.
- Process buffer: an additional fixed area allowance (§17), added only where the room's Manufacturing Operation or zone text matches a process class known to require extra clearance (aseptic filling, lyophilization, sampling/dispensing booths), reflecting the larger unidirectional-airflow and gowning-transition clearances those operations require.
The three components sum to an optimum area; the room is shaped into a rectangle at a fixed elongation ratio (§17), capped so the rendered footprint never exceeds a fixed small margin (§17, reference implementation: 15%) above that optimum area — the room is never "too much bigger than" the calculated requirement, and is never shrunk below it either. A room with no linked Equipment Matrix rows (a Change Room, or the Material Reception/Finished Goods Dispatch room where the input carries no equipment for it) falls back to a fixed minimum support-room footprint from the same lookup table, tagged ASSUMED in the Assumptions Appendix.

### 7f. Card Legibility Floor

After §7e computes each room's engineering footprint, a fixed rendering-legibility floor (§17) is applied uniformly to every room on every run: if a room's computed L or W falls below the fixed minimum, that dimension is raised to the minimum — never lowered, and never applied selectively. This floor exists because every room card on Output Files 3 and 4 must legibly print all four of its required fields (Room_ID, Room Name, Dimensions, Zone Class, per §15/§16) at the fixed minimum font size and contrast ratio (§17), and a card rendered at a very small engineering footprint can otherwise be too small to hold that text without clipping or overlap. The floor is a rendering-legibility constant, not a dimension override: it changes what is drawn, never what is computed in §7e, and every room whose dimensions were raised by the floor is logged in the Assumptions Appendix (§13/§19) with its original computed value alongside the floored value actually rendered.

## 8. LAYOUT ENGINE

### 8a. Room Ordering

Linearize every room (excluding the two role-tagged rooms) into a single ordered sequence: first by functional zone in the fixed zone order of §7a, then within a zone by ascending Process Sequence Number (the lowest sequence number among a shared room's constituent rows), then by Room Name for any remaining tie. This produces the same macro-structure a process engineer would draw by hand — warehouse, then sampling/dispensing, then core processing, then packaging, then finished goods — while remaining entirely computed from the input's own sequence numbers, never authored per project.

### 8b. Row-and-Corridor Layout, with Continuous Material-Flow Ordering

Wrap the ordered sequence from §8a into Room Rows: rooms are appended to the current Room Row until either the next room's dimension-scaled width would exceed a fixed usable row width, or the row already holds a fixed maximum occupancy (§17) — whichever limit is reached first — at which point a new Room Row begins. Neither limit is authored per project; both are constants applied identically to every run.

Room Rows are filled in alternating (serpentine/boustrophedon) direction: Room Row 1 is populated left to right in the §8a sequence order; Room Row 2 continues that same sequence without re-sorting, but is populated right to left; Room Row 3 reverts to left to right; each subsequent row alternates again. This is not a cosmetic choice — it is the direct, structural fix for a layout defect this script's own governing requirement forbids: material flow must never jump from the last room of one row to the room diagonally opposite it at the start of the next row. Because the fill direction alternates, the last room placed in one Room Row is always the physical neighbour — directly above or below, never diagonally across the sheet — of the first room placed in the next Room Row, so every row-to-row transition in the material-flow sequence is a short, direct hop at one side margin, never a corner-to-corner crossing. Room_IDs are assigned in this same fill order (§8f), so this adjacency guarantee holds for the physically numbered sequence exactly as it holds for the visual layout.

### 8c. Row-End Pinning: Warehouse and Dispatch

Notwithstanding the ordinary sequential fill of §8b: the room carrying the Material Reception role tag (§7c) is always placed as the first room of Room Row 1 — the row-extremity column at which Row 1's left-to-right fill direction begins — so it always borders the building's lateral exterior perimeter for direct truck access to its shutter (§9), and is always the first room in its row. The room carrying the Finished Goods Dispatch role tag (§7c) is always placed as the last room appended to whichever Room Row the ordinary §8b sequence would otherwise have reached for it, and that Room Row is force-terminated immediately afterward regardless of remaining width or occupancy headroom — so Finished Goods Dispatch is always the last room in its row, mechanically guaranteed rather than a byproduct of ordinary fill, bordering the building's lateral exterior perimeter for direct truck access to its own shutter (§9) on whichever side (left or right) that row's actual serpentine fill direction produces. Neither pinning rule names a literal Room_ID, drug, or room count; both resolve fresh from whichever rooms the input's own role tags identify.

### 8d. Corridor Insertion

Corridor 1 is inserted immediately before Room Row 1. Thereafter, a new sequentially numbered corridor is inserted after every two further Room Rows (Corridor 2 after Rows 1–2, Corridor 3 after Rows 3–4, and so on); a single trailing Room Row left over from an odd total borders the last already-inserted corridor and forces no additional one. The resulting corridor count is always recomputed from the run's actual Room Row count, never fixed.

### 8e. Room-to-Corridor Door Rule

Within each two-Room-Row group bounded by the corridor above it and the corridor below it: the first row of the group carries its corridor-facing door on its top edge, into the corridor above; the second row of the group carries its door on its bottom edge, into the corridor below. A single trailing partial row follows the first-row convention. This deterministic row-position-to-edge mapping is what prevents doors from opening onto a shared interior wall instead of the adjacent corridor.

### 8f. Room, Row and Corridor Numbering

Room_IDs are assigned in strict physical reading order of the packed layout, following the same alternating fill order established in §8b (top to bottom by Room Row, in the direction each row was actually filled) — after the §8c pinning rules are applied — as a simple ascending sequence (e.g. R-001, R-002, ...), never skipping or re-using a number. Each room also carries a Row Number (the 1-based Room Row index it physically occupies) and a Corridor Number (the single corridor its door actually opens onto, per §8e) — both recomputed from the actual layout on every run, never authored.

## 9. VEHICLE ACCESS AND EXTERIOR SHUTTER RULES

Both role-tagged rooms (§7c) carry an Exterior Shutter on whichever physical wall actually borders the building's lateral exterior perimeter under §8c's placement — the room's actual row-extremity edge, left or right, as that run's serpentine fill direction (§8b) produces it, never an assumed fixed side. Every truck-route line drawn on Output Files 3 and 4 is built by a fixed five-stage constructive path so it structurally cannot cross the building interior regardless of where its target room sits: (1) the relevant top-panel site element; (2) directly above that element, at a fixed clearance above the entire top panel; (3) the same height, moved laterally to whichever exterior margin borders the target room's actual row-extremity column; (4) straight down that margin — a path that is always outside the room grid's content width, so it passes every intervening row and corridor without entering either; (5) the room's own exterior shutter. A route that instead cuts across the building at the target row's own height to reach a room pinned at the opposite row-extremity is a defect, never an acceptable simplification, regardless of whether it happens to miss a specific room card.

## 10. MATERIAL FLOW ENGINE

Material Flow is rendered as a sequence of discrete, arrowed, room-to-room legs — never a single continuous polyline — connecting the Material Reception room through every subsequent room to the Finished Goods Dispatch room, strictly in the same physical reading-order sequence established by §8b/§8f. Because that order is always the order the rooms were actually packed and numbered in, a Material Flow leg can never connect two rooms that are not physical/corridor neighbours, and never produces a long diagonal or cross-sheet line. Each leg exits the sending room's corridor-door and enters the receiving room's corridor-door, routed along the corridor between them; where the two rooms sit in different Room Rows, the leg exits to the side margin of the sending room's row — never cutting across an intervening room card — turns into the corridor of the receiving row, and enters the receiving room's door. Truck movement (the vehicle-route lines of §9) is layered onto the same diagram wherever Output File 3's Diagram 1 (§15a) is being produced, in a visually distinct line convention from the room-to-room Material Flow legs. Wherever a Material Flow leg would otherwise coincide with a Personnel Flow leg along the same corridor segment (§11), both lines are drawn with the fixed parallel-offset convention of §17 rather than merged.

## 11. PERSONNEL FLOW ENGINE

Personnel Flow is rendered exactly like Material Flow (§10): a sequence of discrete, arrowed, room-to-room legs — never a single continuous polyline, and never a set of isolated, zone-scoped circuits — connecting the Material Reception room through every subsequent room in the physical reading-order sequence of §8b/§8f to the Finished Goods Dispatch room, i.e. the same room-to-room path the batch itself travels from receipt to shipment. Each leg exits the sending room's corridor-door and enters the receiving room's corridor-door, routed along the corridor between them, using the identical door-to-corridor-to-door construction defined in §10.

Where the physical sequence carries a Change Room (§7d) — a genuine Zone Class crossover — the Personnel Flow legs entering and leaving it are ordinary legs like any other; the Change Room is never treated as a special endpoint, a circuit boundary, or the trigger for a separate line convention. A Change Room is simply the room where personnel are, structurally, required to be at that point in the sequence, exactly as any other room is the room material is in at that point in the sequence. No run assumes personnel bypass a Change Room that sits on their route, and no run invents a Change Room that the Zone Class sequence of §7d did not already require.

Personnel Flow therefore runs parallel to Material Flow along the great majority of the building — both trace the same physical room sequence — and the two are distinguished purely by their separate legended line conventions (§17) and, wherever they would otherwise coincide along the same corridor segment, by the fixed parallel-offset convention of §17, never by omitting Personnel Flow across stretches of the building where no Zone Class boundary happens to fall.

## 12. EQUIPMENT WATERMARK LOOKUP

Every Equipment Register row (§14) is assigned exactly one Watermark value: a short descriptive icon-category label (e.g. "Cylinder/Vessel", "Skid", "Conveyor", "Wash/Tunnel", "Filling Line", "Lyophilizer", "Storage/Shelf", "Generic Skid") selected deterministically by keyword-pattern match against the row's Equipment Category text, from the same fixed, versioned lookup table used to render the graphical watermark pictogram on Output File 4's room cards (§16) before those pictograms were reduced to that file's simplified card, and available here as a plain-text register column even where the diagram itself no longer needs to show it. A category matching none of the defined patterns resolves to the generic fallback label, never a blank cell.

## 13. OUTPUT FILE 1 — ROOM REGISTER (.xlsx)

One row per room in the canonical Facility Data Model, columns in this exact order: Room_ID; Room Name; Zone; Zone Class; Dimensions (m); Pressure Regime; Shared (2+ drugs); Source_Record_ID(s); Confidence; Corridor Number; Row Number. The first nine columns carry the same content and computation rules as the Room Register defined in §7e/§9/§13c-equivalent sections of this script's own room-modelling logic (§7, §8); Corridor Number and Row Number are the two columns added for this deliverable, carrying the values assigned in §8f. A second worksheet in the same workbook, "Assumptions Appendix", lists every ASSUMED value and every recorded gap from §4, §7c, §7e, §7f and §11, in plain sentences, with no other narrative content anywhere in this file.

## 14. OUTPUT FILE 2 — EQUIPMENT REGISTER (.xlsx)

One row per Equipment Matrix row actually linked to a room in the canonical Facility Data Model, columns in this exact order: Room (Room_ID); Source_Record_ID; Equipment; Equipment Model Name; Category; Qty; Dimensions; Watermark. The first three columns and the last four columns reproduce the equipment linkage established in §7b/§8e; Equipment Model Name is the input's own Equipment Model Name field (§4), carried through unchanged and left blank where the input row leaves it blank, never defaulted to an invented value; Watermark is the column added for this deliverable, carrying the value assigned in §12.

## 15. OUTPUT FILE 3 — SCHEMATIC DIAGRAMS DOCUMENT (.doc)

A single Word document (legacy .doc format) containing exactly two full-page schematic diagrams and no other content (no registers, no narrative, no appendix — those live in Output Files 1 and 2). Both diagrams share an identical structural skeleton, differing only in which flow overlay each one carries:

- Top panel: the same fixed reference-implementation site-element sequence used throughout this script's diagrams (Truck Entry / Inbound Loading Court, Outbound Dispatch Court, Main Gate & Security Post, Lobby & Visitor Parking), rendered as a row of illustrated panels spanning exactly the same width as the corridor bands and Room Rows beneath it — never the full sheet width — each panel carrying both its fixed text label and its fixed representative pictogram from the Site Pictogram Lookup (§17), so the top panel is never rendered as bare text boxes.
- Room cards: every room from the canonical Facility Data Model, scaled to its own §7e/§7f Room Dimensions (never a uniform size), showing exactly four fields and no others — Room Number, Room Name, Room Dimensions, and Zone Class (shown both as the card's fill/border colour and as a short text caption, so classification never depends on colour alone) — with no equipment details, no Pressure Regime, and no watermark pictogram on this diagram. Every field on every card fits fully inside that card's own bounds at the fixed minimum legible font size (§17); no field is ever clipped, truncated without an ellipsis, or overlapped by another field.
- Corridors: every corridor from §8d, labelled, spanning the same width as the Room Rows.
- Bottom panel: the same fixed reference-implementation bulk-utility sequence (Utility Yard, ETP/Waste Treatment Plant, Fire Water Tank & Pump House), spanning the same width as the corridor bands above it, each element illustrated with its fixed pictogram from the Site Pictogram Lookup (§17) alongside its text label, in the same illustrated style as the top panel.
- A Legend box, its own bordered box positioned below the entire floor plan, listing the Zone Class colour key, the corridor/door convention, and the flow-line convention used on that specific diagram.
Diagram 1 (Material Flow) additionally overlays the §10 Material Flow legs and the §9 truck-movement vehicle routes, each in its own distinct, legended line convention, with truck routes never cutting across the building interior per §9. Diagram 2 (Personnel Flow) additionally overlays the §11 Personnel Flow legs only — no truck routes on this diagram. On both diagrams, every flow line is routed door-to-corridor-to-door exactly as defined in §10/§11, never drawn through a room card, top-panel box, or bottom-panel box, and never as a straight line connecting two rooms irrespective of the corridor path between them; where two overlaid line conventions on the same diagram would otherwise coincide along the same corridor segment, both are drawn as parallel offset lines with a small fixed gap (§17) rather than merged.

## 16. OUTPUT FILE 4 — FLOOR-PLAN SVG

A single standalone SVG file, structurally identical to Output File 3's two diagrams (illustrated top panel sized to the corridor width, every room card scaled to its own §7e/§7f Room Dimensions, every corridor, the illustrated bottom panel, the Legend box below the floor plan) but combining the material-flow and truck-route overlay of Diagram 1 with the personnel-flow overlay of Diagram 2 on the single sheet, distinguished by their separate legended line conventions and, wherever two conventions would otherwise coincide along the same corridor segment, by the fixed parallel-offset convention of §17. Room cards on this file carry the same four fields as §15's room cards — Room Number, Room Name, Room Dimensions, Zone Class — and no others: no equipment details and no Pressure Regime are shown on the card, consistent with the four-field room-card rule established for every diagram this script produces. Top-panel and bottom-panel elements carry the same fixed pictograms as §15, from the same Site Pictogram Lookup (§17), so Output Files 3 and 4 are visually consistent with each other on every run.

## 17. FIXED LOOKUP TABLES (DETERMINISM CONTRACT)

The following constants are fixed once, globally, in this script, applied identically to every run regardless of drug or room count, and never tuned per project: the Zone Class and functional-zone keyword-pattern tables, including the Stage-to-Zone primary lookup and its Operation-text fallback (§7a); the segregation keyword list (§7b); the equipment-footprint-by-category table, personnel-buffer constant, process-buffer-by-keyword table, elongation ratio and dimension cap (§7e); the card legibility floor — the fixed minimum room L and W below which §7f never allows a rendered card to fall (§7f); the maximum Room Row width and occupancy (§8b); the units-per-metre diagram scale constant and the minimum legible font-size and contrast-ratio floor applied uniformly to every field on every room card (§15/§16); the top-panel and bottom-panel default element sequences together with the Site Pictogram Lookup mapping each fixed element to its representative pictogram (§15); the fixed parallel-offset distance used whenever two overlaid flow-line conventions would otherwise coincide along the same corridor segment (§10/§11/§15/§16); and the equipment-category-to-Watermark label table (§12). Any of these constants may be revised in a future version of this script, but never authored or varied per project, per drug, or per room within a single run.

## 18. QUALITY GATES

This section is a blocking pre-release compliance sweep: no output file is released until every gate below is evaluated against the actual generated output — the real Room_IDs, coordinates, dimensions, colours and text — never assumed satisfied because a rule is stated elsewhere in this script. Generate PASS/FAIL for each before releasing any file:

- Room Dimension Fidelity: every room's Dimensions value is computed per §7e, floored where necessary per §7f, and every diagram card's rendered size is proportional to that same value; zero rooms share a uniform size regardless of content, other than rooms whose computed footprint was legitimately raised to the same fixed legibility floor.
- Card Legibility: every room card's rendered width and height each meet or exceed the fixed legibility floor (§17), and every field printed on the card — Room_ID, Room Name, Dimensions, Zone Class — fits entirely inside the card's own bounds at the fixed minimum font size; zero fields are clipped, overlapping, or rendered outside the card boundary.
- Row Continuity: the §8b serpentine fill direction correctly alternates by Room Row, so the last room of every row is the physical neighbour of the first room of the next row; zero row transitions place two consecutive sequence rooms at opposite corners.
- Row-End Placement: the Material Reception room is the first room of Row 1 and the Finished Goods Dispatch room is the last room of its Row, on every run, per §8c.
- Vehicle Route Exterior-Only: every truck-route segment on Output Files 3 and 4 lies entirely outside the room grid's bounding box except at its two endpoints, built by the §9 five-stage constructive path; zero segments cross the building interior.
- Flow Overlay Routing: every Material Flow leg and every Personnel Flow leg is routed door-to-corridor-to-door per §10/§11; zero segments cross a room card, top-panel box, or bottom-panel box.
- Personnel Flow Continuity: Personnel Flow legs connect every consecutive room in the physical reading-order sequence from Material Reception to Finished Goods Dispatch with no gap and no room skipped; every Change Room encountered in that sequence is passed through inline like any other room, never rendered as an isolated segment endpoint and never omitted because it sits between two rooms of the same Zone Class on either side of it individually considered.
- Flow Overlay Separation: wherever a Material Flow leg and a Personnel Flow leg would otherwise coincide along the same corridor segment, both are rendered using the fixed parallel-offset convention (§17) with a small fixed gap between them; neither line is ever merged into, or fully obscured by, the other.
- Site Illustration Consistency: every top-panel and bottom-panel element on Output Files 3 and 4 carries both its fixed text label and its fixed pictogram from the Site Pictogram Lookup (§17), identically on every run and identically across both files.
- Panel Width Fidelity: the top panel and bottom panel on every diagram span exactly the same width as the corridor bands and Room Rows, never the full sheet width.
- Card Content Restriction: every room card on Output Files 3 and 4 shows exactly Room Number, Room Name, Room Dimensions and Zone Class, and no equipment detail or Pressure Regime field.
- Zone Class Dual-Encoding: every room card's Zone Class is expressed both by fill/border colour and by its text caption, and the two never disagree with each other or with the Room Register's own value.
- Register Cross-Consistency: every Room_ID, Row Number and Corridor Number in Output File 1 matches the same room's position on Output Files 3 and 4; every Room_ID and Source_Record_ID in Output File 2 matches an entry in Output File 1 and the underlying Equipment Matrix; every Watermark value in Output File 2 resolves from the same table used for Output File 4's earlier full-detail card design, applied consistently.
- Determinism: an unchanged Equipment Matrix, run twice, produces byte-for-byte identical Room_IDs, dimensions, row/corridor numbers, watermark values and diagram coordinates both times, across all four output files.
- Self-Containment: no output file references, embeds, or depends on any document other than the Equipment Matrix that produced it.
## 19. ASSUMPTIONS APPENDIX HANDLING

Every ASSUMED value (a room dimension with no linked equipment, a room dimension raised to the fixed card-legibility floor of §7f, a substituted top/bottom panel element, an unmatched zone/operation pattern) and every recorded gap (a missing Material Reception or Finished Goods Dispatch role tag, an excluded Equipment Matrix row) is logged in the Assumptions Appendix worksheet of Output File 1 (§13) in plain sentences, cross-referenced by Room_ID or Source_Record_ID where applicable — never invented silently, and never left unrecorded.
