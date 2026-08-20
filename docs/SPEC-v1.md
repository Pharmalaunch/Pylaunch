<!--
  PharmaLayout — Layout Generator Specification (v1)

  Verbatim extraction of the source-of-truth Word spec the generator implements.
  Source: "Room_driven_Layout_Block_diagram_script used for pylaunch build 30:7.docx"
  Source committed as: docs/scripts/facility-v1-room-driven-layout.docx
  Source last modified: 2026-07-30 09:44 (build 30/7). Extracted with python-docx.
  Headings (Word Heading 1/2) map to Markdown ##/###; inline formatting is flattened.
  No tables in the source. This file is the diffable baseline — bump to SPEC-v2.md on
  the next substantive spec revision rather than editing history in place.
-->

# Pharmaceutical Facility Layout Generator

## 1. EXECUTION DIRECTIVE

Analyze all technically feasible layout alternatives; compare concepts using engineering, GMP, operational-efficiency, maintainability and scalability criteria; select the optimum; never expose internal reasoning in the output; build one canonical Facility Data Model and generate every output from it; list assumptions in an Assumptions Appendix; never hardcode products, room names, room numbers, or dosage forms.

Never use a source of randomness (random seeds tied to wall-clock time, run order, or hash-map iteration order) to decide any value, ordering, or coordinate in the output, except where §6a Phase 2b explicitly permits a fixed, input-derived seed under the Determinism Contract (§24).

## 2. OBJECTIVE

Generate a complete conceptual pharmaceutical facility layout package from an input document (or set of per-drug input documents) having a structure similar to a facility room/process register, most typically a structured Equipment Matrix workbook. The generated facility shall represent an actual pharmaceutical factory layout rather than a manufacturing process flow, and shall adapt automatically – without modification – to any facility from 2 drugs to 200 or more.

## 3. DESIGN PHILOSOPHY

Generic, scalable, file-driven, self-contained, execution-efficient, engineering-based, regulatory-compliant, easy to extend, independent of product names. No hardcoding is permitted anywhere in this script.

## 4. INPUT

The primary input is a structured Equipment Matrix workbook (.xlsx), one row per manufacturing operation per drug, exposing at minimum the fields listed in §25a. The input may additionally include site blocks, room blocks, room names/numbers, dimensions, zones, HVAC classes, utility information, personnel-transition information, warehouse information, and production information, for one drug or for any number of drugs. Future inputs may add rooms, remove rooms, add buildings/production blocks, or introduce new dosage forms or manufacturing technologies; the script shall adapt automatically.

## 5. SUPPORTED DOSAGE FORMS

Tablets, capsules, oral liquids, dry syrups, powders, ointments, creams, gels, ophthalmics, injectables, vaccines, biotechnology products, hormones, potent products, cytotoxic products, and any future dosage form. No dosage-form-specific logic shall be hardcoded; dosage form only selects which generic zoning/segregation rule of §7/§11 applies.

## 6. OUTPUT

Generate exactly two output files on every run, both produced from the same canonical Facility Data Model so neither can disagree with the other:

File 1 – Governing Document. A single Microsoft Word document saved in legacy .doc (Word 97-2003 binary) format, containing, in order: Executive Summary; Facility Layout; Detailed Block Diagram; Room Register (§13c); Equipment Register (§13b); Utility Register; HVAC / AHU Register; Personnel Transition Register; Site & Circulation Register (§8c); Corridor and Other Details Register (§8d); Exterior Access & Shutter Register (§8e); Validation Summary; and an Appendix section (§22). The Detailed Block Diagram inside this file is the Engineering-Drawing presentation (§18b): a compact, abstracted zone-to-zone drawing with a four-field room card, delivered as an embedded raster preview with a caption stating that the Room Register and supporting registers in this same document remain the authoritative source for every value shown on it.

File 2 – Floor-Plan Diagram. A standalone facility floor-plan diagram file (vector or high-resolution raster) rendered in Floor-Plan Adjacency presentation (§7c): rooms packed close enough to read as a single physically adjacent building, with doors, corridors and vehicle-access routes standing in for the abstract flow arrows used in File 1. This file exists specifically because that presentation’s door/corridor/route fidelity cannot be reproduced inside an embedded Word raster preview at usable resolution. The Room Register, Equipment Register and other registers in File 1 remain the authoritative source for every value shown on this file as well. Every room card on File 2 that carries one or more Equipment Matrix entries additionally displays the §13a Equipment Watermark; this is a mandatory rendering requirement of every File 2 generation pass, never an optional enhancement that may be simplified out or deferred to a later revision. File 2 also carries the fixed Illustrated Presentation Treatment of §7f on every sheet, under the same never-simplified-out standard.

No other file – no separate .docx, PDF, or text/markdown file – is generated. Both files shall be regenerated together from a single canonical Facility Data Model (§6a), so File 1 and File 2 can never show inconsistent room data.

### 6a. Canonical Model and True-Editability Requirement

Parse the input exactly once and build one canonical Facility Data Model; both output files, and every register and diagram within them, are generated from this single model – never recomputed independently per file or per section.

File 1’s Detailed Block Diagram should, where the execution environment supports it, be built from native Word drawing objects (grouped shapes, text boxes and connectors) positioned using the exact coordinates produced by §7a’s placement algorithm, so the same canonical model drives both the register tables and the drawing objects. Where the environment cannot emit native Word drawing objects, the fallback is an embedded raster preview image placed directly in the document body, captioned as such.

Each room shape in either output carries its Room_ID as its shape name/alt-text (in File 1) or as a printed room-number tag (in File 2), so both diagrams remain machine-traceable to the Room Register.

Phase 2b of the placement algorithm (§7a) is the only place a seeded, non-default refinement pass may run; its seed is always derived deterministically from a hash of the canonical Facility Data Model, never from wall-clock time or run order.

## 7. FACTORY LAYOUT PRINCIPLE

The generated layout shall represent a Physical Factory Layout, NOT a Manufacturing Process Flow. The layout shall resemble an actual pharmaceutical manufacturing facility.

### 7a. Physical Layout Algorithm

A process-flow diagram orders rooms by manufacturing step (a one-dimensional/topological ordering). A physical factory layout is a two-dimensional spatial arrangement driven primarily by adjacency constraints, travel-distance minimization and physical/regulatory constraints – the manufacturing sequence is only one input (a preferred-adjacency signal), never the sole ordering principle. This is the concrete, two-phase, fully deterministic method used to produce that result:

Phase 1 – Macro-structure (deterministic, O(N)): build the mandatory/preferred/prohibited adjacency graph from §13; assign each room to its functional zone (§15/§16/§7); pack rooms within each zone using a dimension-scaled zone-grid method (each room's cell width and height computed from its own §13c Room Dimensions (L x W) value via the fixed units-per-metre scale constant in the §24 lookup table, fixed gap, wrap when the running row width would exceed the sheet's fixed usable row width from the same lookup table – position i gets x = zone_pad + Σ(cell_w of cells 0..i-1 in the row) + i×gap, y = zone_pad + Σ(row_h of prior rows + gap), where row_h of a row is the tallest cell height within it); pack zone containers themselves in the campus/building grid defined by §8 (site orientation). Every room card's rendered width and height are therefore proportional to its actual Room Dimensions, never a uniform fixed cell size, while zero overlap by construction is preserved because each cell's footprint is still reserved exactly by its own scaled width/height plus the fixed gap.

Phase 2 – Bounded local refinement (deterministic, capped, no randomness by default): run exactly 3 refinement passes. In each pass, for every room, evaluate the total weighted travel-distance and adjacency-violation cost (§14’s objectives) of swapping it with each room within its own zone only (never across zones); apply the single best-improving swap found, using ascending Room_ID as the fixed tie-break when two swaps improve the score equally; stop after 3 passes or when no swap improves the score, whichever comes first.

Optional Phase 2b (only if explicitly enabled for a specific project, never by default): a seeded adjacency-graph/force-directed pass may run before Phase 1’s grid-snap, using a seed deterministically derived from a hash of the canonical Facility Data Model and a fixed iteration count.

Dual-corridor rule: within each building, generate two parallel circulation spines – a Material Corridor (serves incoming/in-process/finished-goods/waste flows) and a Personnel Corridor (serves operator gowning and movement flows). Every room doors onto the corridor matching its dominant flow type from §14; a room legitimately needing both gets two doors, one per corridor, never a single shared door serving both flows.

This algorithm produces the building envelope’s width/depth as an output, which then sizes the site/plot per §7’s site-orientation template – pack first, size the site around the result, in that order.

### 7b. Vehicle Access Route Engine

Applies to File 2 whenever the site model includes a Truck Entry/Inbound Loading Court and/or an Outbound Dispatch Court site element (§8b). Never hardcode a Room_ID as the route destination – both endpoints are detected from the canonical Facility Data Model on every run.

Auto-detect exactly one Material Reception room per building: the room whose role tag (§25a) or Room Name matches the facility’s raw-material/component receiving function. If none is found, generate no inbound route and record the gap in Appendix B rather than guessing a room.

Auto-detect exactly one Finished Goods room per building: the terminus of the §10 Finished Goods Rule sequence. If none is found, generate no outbound route and record the gap in Appendix

Inbound route: a bold, brown, dotted line with arrowhead (the fixed Truck Route colour of §7f’s versioned lookup table), from the Truck Entry site element, run along the building’s lateral exterior perimeter only – never through interior corridors, and never cutting across the outer margin toward the room grid’s face – to the Material Reception room’s exterior shutter wall (§7h), terminating exactly at that room’s shutter, never at its interior corridor-facing wall; label “Truck route (inbound)”.

Outbound route: a bold, brown, dotted line with arrowhead (the same fixed Truck Route colour, so inbound and outbound read as one consistent vehicle-route convention distinguished only by their labels and endpoints), from the Outbound Dispatch Court site element, run along the building’s lateral exterior perimeter only – never through interior corridors – to the Internal Dispatch room’s exterior shutter wall (§7h), terminating exactly at that room’s shutter; label “Truck route (outbound, side access)”.

Neither route line, nor the §8b site boundary line, may ever cross over, through, or on top of any room card, Site Context Strip box, or Bottom Utility Row box, at any point along its length. Where the lateral exterior-perimeter path cannot reach the target shutter without doing so, terminate the line at the nearest reachable corridor point and note the gap in Appendix B rather than drawing it over a room. This rule applies identically to all three line elements (inbound route, outbound route, site boundary line) without exception, and is checked mechanically, not only by visual inspection, by the Route/Boundary Overlap gate (§20): a geometric intersection test between every line segment and every room/box bounding rectangle, which must return zero intersections before either output file is finalized.

If a detected Material Reception or Finished Goods room is not exterior-adjacent (interior only, unreachable without crossing another room), do not force a route through an unrelated room – state the limitation in Appendix B instead.

### 7c. Floor-Plan Adjacency Presentation (File 2)

File 2 packs rooms close enough to read as a single physically adjacent building, with doors standing in for the flow-arrow connectors used in File 1.

Two-tier spacing: rooms already grouped in the same functional cluster by §7a Phase 1 sit at the tightest proportional gap the drawing engine supports (reference implementation: 10 units); rooms in different clusters within the same row sit at a slightly wider gap (reference implementation: 20 units) – both tight enough to read as one envelope.

Room-to-room doors: for every grid-adjacent room pair (intra- or inter-cluster), draw a schematic door symbol (wall-break + swing arc) at the shared edge. This is a generic adjacency convention, not a validated door schedule – the Legend (§18c) and Appendix A must both say so explicitly.

Corridor-doors: for every room, compute distance to the nearest §7a circulation corridor. If within a fixed threshold (reference implementation: 45 units), draw a direct corridor-facing door. If no corridor is within threshold, rely on that room’s existing room-to-room door instead of forcing an invalid direct connection, and list the room by Room_ID in Appendix B.

File 2 shows connectivity structurally (doors + corridors + §7b’s vehicle routes), supplemented only by the §7g Material and Personnel Flow Overlay; File 1’s abstracted zone-to-zone flow arrows (§18b) are never rendered on File 2 in their abstracted form, and File 2’s doors/corridors/vehicle routes/flow overlay are never rendered on File 1.

### 7d. Row-and-Corridor Layout Method

File 2’s room grid is organized as a sequence of fixed-width Room Rows separated by full-width labelled Corridor bands, generated entirely from the actual room count of a given run, subject only to the fixed maximum Room Row occupancy defined below – never from a fixed or hardcoded number of rows or corridors, and never from a per-project-authored room-per-row count.

Room ordering: linearize the canonical Facility Data Model’s rooms into a single ordered sequence using the same macro-structure ordering already produced by §7a Phase 1 (zone-clustered, adjacency-and-flow-preferred order), then wrap that sequence into Room Rows at a dimension-driven capacity: rooms are appended to the current Room Row until either (a) the next room’s §7a-scaled cell width would cause the row’s running width to exceed the sheet’s fixed usable row width (from the §24 lookup table), or (b) the row already holds the fixed maximum Room Row occupancy of 10 rooms (a versioned constant in the same §24 lookup table, applied identically regardless of drug or room count) – whichever limit is reached first – at which point that room starts a new Room Row instead. Neither limit is authored per project; both are recomputed against the run’s actual room count and dimensions on every run. A Room Row may therefore contain rooms from more than one functional zone where the ordered sequence crosses a zone boundary mid-row; this is expected and not a defect.

Row-end pinning: notwithstanding the ordinary zone-clustered sequential fill above, the room carrying the Material Reception role tag (§7b) is always assigned the first column of Room Row 1.

Finished-Goods-Dispatch terminus pinning: the Internal Dispatch room (§10) is never sequenced away from the Finished Goods & Dispatch zone cluster it belongs to – it is always placed immediately after the terminus room of the §10 Finished Goods sequence chain (the room auto-detected, by role/pattern match against that room’s Manufacturing Operation/Stage text, e.g. a controlled-storage/post-release-storage/finished-goods-storage pattern – never a literal Room_ID – as the last node before Internal Dispatch in that chain), within that same zone’s row-fill position in the ordinary zone-clustered sequence. This adjacent pair – the §10 terminus room and the Internal Dispatch room immediately following it – is then pinned as a unit to the last column(s) of whichever Room Row the Finished Goods & Dispatch zone cluster naturally falls into, so neither room is ever displaced into, or past, a later zone’s rows (e.g. Quality Control, Utilities). The exterior-facing member of this pinned pair – whichever of the two actually occupies the row’s last column – carries the §7h Exterior Shutter. The Room Row containing this pinned pair is force-terminated immediately after the Internal Dispatch room, regardless of any remaining row-width or room-count headroom under the §7d row-wrap rule, so Internal Dispatch is mechanically guaranteed to be the last room placed in its Room Row on every run – this forced termination is never left as a byproduct of ordinary sequential fill, which is not on its own sufficient to guarantee row-end placement.

Overriding the default sequential position applies only to these two pinning rules (Material Reception at Row 1 Col 1; the §10 terminus/Internal-Dispatch pair at the Finished-Goods-&-Dispatch cluster’s row-end). Every other room retains its ordinary zone-clustered reading-order position around these pinned rooms; §9’s Room_ID sequence assignment is unaffected and still numbers whatever position results.

Corridor insertion rule (deterministic, driven by actual row count):

Corridor 1 is inserted immediately below the Site Context Strip (§8b), before Room Row 1.

Thereafter, a new sequentially numbered corridor (Corridor 2, Corridor 3, … Corridor K) is inserted after every 2 further Room Rows.

If a final partial group of exactly 1 Room Row remains between the last full corridor and the Bottom Utility Row (§8b), no additional corridor is forced for that single row; its rooms connect to the nearest existing corridor per §7e.

K (the total corridor count) is therefore always ceil(number_of_room_rows / 2), rounded per the partial-group rule above – computed from the run’s actual room count, never fixed in advance.

Each corridor band spans the full width of the room grid, is rendered as a distinct labelled strip (light fill, dashed outline) clearly distinguishable from room cards, and carries a bold, letter-spaced, centered label reading “CORRIDOR {n}” that must remain legible at the drawing’s minimum print scale – never abbreviated, truncated, or omitted.

This same row/corridor structure is what File 1’s embedded raster preview of the Detailed Block Diagram mirrors (§6a); File 1’s abstracted room cards remain limited to the §13 four-field content even when the row/corridor skeleton is visible behind them.

This method supersedes §7a’s per-zone independent grid packing for the purpose of row placement only; zone assignment, HVAC classification, adjacency constraints and all other outputs of §7a Phase 1/Phase 2 are unaffected and still apply to every room.

### 7e. Room-to-Corridor Door Rule

Every room in the canonical Facility Data Model – other than the Site Context Strip and Bottom Utility Row site elements, which connect via the §7b vehicle routes and site connectors rather than corridor doors – carries exactly one schematic door (wall-break + swing-arc symbol, per the §7c door convention) opening onto the corridor band that is physically adjacent to (directly in front of) its Room Row, drawn on whichever edge of the room card actually borders that corridor – never on the edge shared with a neighbouring Room Row, which is always fully walled.

Assignment rule: per §7d, corridors are inserted after every 2 Room Rows, so – outside the partial-group case below – a given Room Row is never sandwiched directly between two corridor bands; it borders exactly one corridor, either immediately above it or immediately below it, and never both. That single bordering corridor is the one this rule assigns; no nearness comparison or tie-break between two corridors is ever needed for a non-partial Room Row. A room in the single Room Row immediately below the last corridor and above the Bottom Utility Row (the partial-group case of §7d) doors onto that last corridor, which borders it from above.

Row-position-to-edge mapping (deterministic, recomputed from §7d's actual row sequence on every run – never assumed or defaulted): within each 2-Room-Row group bounded by the corridor above and the corridor below it, the FIRST Room Row of the group borders a corridor only on its TOP edge, so its door is drawn on the top edge with the swing arc opening upward into that corridor; the SECOND Room Row of the group borders a corridor only on its BOTTOM edge, so its door is drawn on the bottom edge with the swing arc opening downward into that corridor. A trailing single partial-group Room Row (per §7d) follows the same FIRST-Room-Row logic – top edge, opening upward into the last corridor above it.

This alternating top/bottom edge placement must never collapse to a single fixed edge (e.g. always drawing every room's door on its bottom edge, regardless of row position). A fixed single-edge default is the specific defect this rule exists to prevent: on every FIRST Room Row of a 2-Room-Row group, it draws the door against the wall shared with the group's SECOND Room Row instead of against that row's actual adjacent corridor above – the "doors opening to a wall instead of a corridor on every second row" failure mode. The engine must derive the top/bottom edge choice from each room's computed position in the §7d row sequence, never from a hardcoded or default orientation.

Coverage is unconditional: no room may be generated without a door onto its adjacent corridor, and no room may be generated with more than one door onto the same corridor. A room that legitimately needs a second, independently gated connection (e.g. a Change Room serving two flows per §7a’s dual-corridor rule) may carry a second door to a different corridor or to a directly adjacent room, but never a second door to the same corridor band.

This rule replaces the distance-threshold fallback in §7c’s corridor-door bullet for every room covered by §7d’s row/corridor grid; the §7c room-to-room fallback remains available only for rooms outside that grid (if any), and any such case is still listed in Appendix B for reviewer sign-off.

No Room_ID, row number, or corridor number referenced by this rule may be hardcoded; both are recomputed from the canonical Facility Data Model on every run.

### 7f. Illustrated Presentation Treatment (File 2)

File 2 additionally carries a fixed illustrated rendering treatment on every sheet, applied uniformly regardless of drug or room count and never simplified out, deferred, or treated as optional; it changes only the sheet's surface styling, never any room position, door, corridor, register value, or Legend content mandated elsewhere in this script.

Title banner: a full-width banner strip across the top of the sheet, rendered in a dark, near-black fill fixed in the §24 lookup table, carrying the drawing title set in a bold serif display typeface, the product/drug list set in a lighter sans-serif line beneath it, and an “Illustrative / Not-to-Scale” flag; distinct from, and in addition to, File 1's title block (§18b).

Site/Utility pictograms: every Site Context Strip element (§8b) is drawn as a rounded box with a dashed border in a soft, landscaped fill tone fixed in the §24 lookup table, and every Bottom Utility Row element (§8b) is drawn as a rounded box in a fixed neutral utility fill tone from the same table. Each element carries one or more representative decorative pictograms selected deterministically from the same fixed, versioned icon-lookup table referenced in §13a and §24, each pictogram built as a true multi-primitive vector illustration (never a single unstyled rectangle or circle standing alone as a "pictogram"): a landscaping glyph (a canopy circle plus a narrower trunk rectangle beneath it, fixed proportion trunk width = 0.3x canopy radius, trunk height = 0.9x canopy radius) at the corners of a Site Context Strip element; a truck glyph (a body rectangle plus a smaller cab rectangle at one end plus two wheel circles, fixed proportions relative to the element's width) for the Truck Entry/Inbound Loading Court and Outbound Dispatch Court elements; a gate glyph (two post rectangles each topped with a small lamp circle, plus a horizontal boom-gate bar rectangle) for the Main Gate & Security Post element; a parked-car glyph (a rounded body rectangle, a smaller windshield rectangle, and two wheel circles) for the Lobby & Visitor Parking element; and, for each Bottom Utility Row element, a tank/vessel glyph (a body rectangle capped with an ellipse, forming a cylinder silhouette) or a pump glyph (a base rectangle plus an impeller circle), selected per that element's function – never invented, photographic, or varied per run for the same input, and never simplified to a single bare shape.

Vector icon construction rule: every decorative pictogram and every Equipment Watermark icon (§13a) mandated anywhere in this section is composed of two or more SVG (or native drawing-object) primitives combined into one grouped shape, with every primitive's proportions fixed relative to its parent element's or room card's own width/height in the same §24 lookup table; a single unstyled rectangle, circle, or outline standing alone never satisfies a pictogram or watermark requirement, and a generation pass that renders one is a defect caught by the Illustrated Presentation Completeness gate and the Equipment Watermark Coverage gate (§20), not an acceptable simplification.

Softened palette: the sheet background is rendered as a warm, off-white paper tone (never pure white) fixed in the §24 lookup table, and the five Zone Class colours defined by the HVAC/cleanroom colour key (§18b, §18c) are rendered at the muted, desaturated, warm-toned fill values fixed in that same table – soft greens, tans, muted blues and warm greys standing in for a flat, saturated palette, so the sheet reads as an architectural rendering rather than a data-sheet grid; this is a rendering treatment of the same colour key, never a departure from it, and the Legend continues to cross-reference the identical five categories.

Room-card, corridor-band, and site-box styling: every room card, corridor band, and site-level box is rendered with a fixed corner radius and a uniform, low-offset drop-shadow, both values fixed in the §24 lookup table and applied identically to every element on the sheet – never selectively applied. Each corridor band is additionally rendered as a full-width dashed tan/beige strip, distinct in fill and border style from every room card and every Site Context Strip/Bottom Utility Row box, carrying its "CORRIDOR n" label in bold uppercase centred within the band, per the same fixed lookup table.

Orientation aids: a north arrow and a graphic scale bar labelled “NOT TO SCALE / SCHEMATIC” are placed at fixed sheet coordinates (top-right and bottom-left of the drawing area respectively, per the §24 lookup table) on every File 2 sheet, including every sheet of a split sheet set (§18a).

Vehicle-route colour convention: the §7b inbound route and outbound route are both rendered in one fixed, bold, brown, dotted line style from the same §24 lookup table – a single unified Truck Route convention rather than two separate colours – so vehicle routes remain visually distinct from the corridor-band styling and from the §7g Material and Personnel Flow Overlay colours, on every run regardless of drug or room count. Inbound and outbound routes are distinguished from each other only by their endpoint and label (“Truck route (inbound)” / “Truck route (outbound, side access)”), never by colour.

None of the above may obscure, crowd, or reduce the legibility of any foreground element mandated elsewhere in this script (Room Number tag, Zone label, Zone Class badge, Pressure Regime icon, Room Name, Room Dimensions, Equipment Detail Block lines, Equipment Watermark, doors, corridor labels); where a pictogram or shadow would collide with a mandated foreground element, the decorative element is repositioned or omitted for that instance rather than the foreground element being altered, consistent with the Watermark Legibility gate’s precedence rule (§20).

### 7g. Material and Personnel Flow Overlay (File 2)

File 2 additionally overlays two directional flow traces on top of its door/corridor/vehicle-route structure, distinct in both colour and line-weight from every other line convention on the sheet, and never substituting for the structural doors/corridors themselves. Both traces are a mandatory rendering requirement of every File 2 generation pass wherever their underlying rooms exist (a Material Reception room and an Internal Dispatch room for the Material Flow trace; at least one Change Room for the Personnel Flow trace) – never optional, never a stretch goal, and never simplified out, deferred, or omitted while the doors, corridors and vehicle routes around them are still rendered; a sheet showing structural connectivity without both flow traces fails the Flow Overlay Routing gate (§20) regardless of how the rest of the sheet renders.

Material Flow: a sequence of bold, solid blue arrow-line segments – solid to distinguish them from the dashed §7b vehicle routes – tracing the primary manufacturing sequence. Each segment connects exactly one room directly to the next in ascending Process Sequence Number order (using, for a SHARED room, the lowest Process Sequence Number among its Source_Record_IDs), from the room carrying the Material Reception role tag through to the Internal Dispatch room, with its own arrowhead at the receiving room; the trace is rendered as this series of discrete room-to-room arrows, never as a single continuous polyline carrying one arrowhead for the entire path. Every segment shares the same fixed line weight, colour and stacking order (§24 lookup table) so the full trace still reads as one continuous route even though each room-to-room leg is its own independent arrow. Each segment’s exit point (at the sending room’s §7e corridor-door) and entry point/arrowhead (at the receiving room’s §7e corridor-door) are both explicitly rendered and visually distinct from each other on every leg, so a reviewer can identify which room a given leg leaves and which room it enters without tracing the whole route.

Personnel Flow: a bold, solid green arrowed line tracing the single gowning/movement path an operator follows across cleanliness-zone boundaries – from the Material Reception/Warehouse entry point, through each Change Room generated by §11 in Grade-ascending order to the Core Aseptic zone, then back out through the same Change Rooms in Grade-descending order toward Capping and Packaging. Identically to the Material Flow trace, Personnel Flow is rendered as discrete room-to-room legs, each with its own explicit exit point at the sending room’s corridor-door and entry point/arrowhead at the receiving room’s corridor-door.

Both traces are routed along corridor segments between each room’s §7e corridor-door and the next, never drawn through a room card, Site Context Strip box, or Bottom Utility Row box, under the identical never-cross-a-room rule and Route/Boundary Overlap gate of §7b/§8b. Where consecutive rooms in a trace’s order sit in different Room Rows, the connecting segment never cuts diagonally across the intervening room card(s): it exits the sending room’s corridor-door, runs along that room’s corridor to the end (side) margin of the Room Row – past the outer edge of the last room in that row, never over it – turns through that side margin into the bordering corridor of the next Room Row, and continues to the receiving room’s corridor-door. This side-margin transit is the only permitted route between corridors on different Room Rows, for both the Material Flow and Personnel Flow traces alike.

Both traces are generated once from the canonical Facility Data Model’s Process Sequence Number and Change Room sequence respectively – never redrawn independently per sheet – and are recomputed from the actual run’s rooms every time, never from a hardcoded room list.

Where the two traces would otherwise overlap along the same corridor segment, both are drawn as parallel offset lines, separated by a small fixed gap (§24 lookup table) and never merged into one colour, so each remains independently legible and visibly distinct along its full shared length. This offset is always measured from each corridor's own centreline, applied identically regardless of which edge (top or bottom) a given room's door happens to touch – never as a fixed-sign offset measured from the door's own touching edge, which would misalign the offset into the room itself for one edge orientation while only remaining safely within the corridor for the other.

### 7h. Exterior Truck-Entry Shutter Rule

Two rooms in the canonical Facility Data Model carry a direct exterior truck-entry shutter on the building’s outer wall, auto-detected by role on every run and never hardcoded to a specific Room_ID:

The room carrying the Material Reception role tag (§7b) carries a shutter facing the Truck Entry / Inbound Loading Court.

The exterior-facing member of the §10-terminus/Internal-Dispatch pinned pair (§7d) – whichever of the two actually occupies the Finished-Goods-&-Dispatch row’s last column – carries a shutter facing the Outbound Dispatch Court.

Per the §7d row-end pinning rule, both shuttered rooms are always positioned at a row-end column bordering the building’s exterior perimeter, so each shutter is drawn on that room’s outer perimeter edge – the far-left edge for a first-column room, the far-right edge for a last-column room – opening outward into the open exterior site space beyond the building envelope (never into a corridor, never into an adjacent room), and never overlapping that room’s §7e corridor door.

The shutter is drawn using the fixed Shutter Picture Asset (Figure S-1 below) from the same versioned lookup table referenced in §24 – an embedded picture element, not a primitive-built glyph – sized to span the relevant wall segment and positioned on that room's exterior perimeter edge at the exact point where its corresponding §7b truck-route line (inbound for the Material Reception role, outbound for the Internal Dispatch role) terminates at the wall, oriented to the wall's actual orientation (rotated 90° for a top/bottom perimeter edge versus a left/right edge), identically regardless of drug or room count. This asset is a mandatory rendering requirement of every File 2 generation pass for each detected role, on the same never-simplified-out-or-deferred standard as §7f’s illustrated treatment; a shutter role that is detected but only recorded in the §8e register without the corresponding picture on File 2 fails the Exterior Access & Shutter gate (§20) exactly as if it were undetected.

Figure S-1 – Shutter Picture Asset (fixed §24 lookup element; segmented roller-shutter symbol, embedded verbatim on every qualifying room's exterior wall)

If a given run’s canonical Facility Data Model has no detectable Material Reception or §10-terminus/Internal-Dispatch role, no shutter is generated for the missing role and the gap is recorded in Appendix B rather than guessed or placed on an unrelated room.

## 8. SITE ORIENTATION

Unless user-supplied information overrides, generate the conceptual orientation below, applied per building: Top of layout – the Site Context Strip (§8b, fixed default sequence). Immediately below – Corridor 1 (§7d), then the Room Rows and their sequentially numbered corridors. Center – Sampling, Dispensing, Manufacturing, Packaging, Inspection, distributed across the Room Rows in §7a/§7d order. Rear – Utilities, Technical Corridor, HVAC, Maintenance, likewise distributed across the final Room Rows. Bottom of layout – the Bottom Utility Row (§8b, fixed default sequence). QC laboratories shall be grouped together and shall never be placed inside utility areas.

### 8a. Campus > Building > Zone > Room hierarchy

When the input calls for more than one building or production block, the above orientation template applies independently within each building; buildings are then arranged at the campus level according to: (1) mandatory physical separation distances for incompatible product classes (e.g. beta-lactam, cytotoxic, biological) established in §12; (2) a single shared perimeter road serving all buildings’ truck entry/dispatch courts; (3) fixed left-to-right building placement ordered by ascending Building_ID (assigned in registration order of first appearance in the input).

Shared campus-level utilities (central utility plant, ETP, fire water) are modelled once at the campus level, not duplicated per building, unless the input explicitly states dedicated per-building utilities.

### 8b. Site Context Strip and Bottom Utility Row

The site model is presented in two rows, reflecting physical site logic: entrance/access elements at the front of the site, bulk utility infrastructure at the service perimeter. This split is a vertical-position decision only (one row above the room grid, one row below it); it is not a content-uniqueness requirement.

Site boundary line: where a property/site-boundary line is drawn (e.g. an ASSUMED perimeter for a conceptual layout), it is routed along the outer margin of the whole sheet only, exactly like the §7b vehicle routes, and is subject to the identical never-cross-a-room rule and Route/Boundary Overlap gate defined in §7b.

Site Context Strip (top row, along the site boundary, immediately followed by Corridor 1 per §7d): unless the input’s facility-level fields (§25a) explicitly declare a different site-element set, populate this row with the following fixed reference-implementation default sequence, in this exact left-to-right order, evenly spaced: (1) Truck Entry / Inbound Loading Court; (2) Outbound Dispatch Court; (3) Main Gate & Security Post; (4) Lobby & Visitor Parking. This is a versioned default from the same fixed lookup table referenced in §24, applied identically regardless of drug count or room count – never a hardcoded per-project list. Where the input’s facility-level fields do explicitly declare a different set of entrance/access elements, that declared set overrides this default one-for-one and the substitution is tagged CONFIRMED (not ASSUMED) in Appendix A. This same four-element sequence is also what the §8c Site & Circulation Register’s top row reproduces for File 1, so the Site Context Strip has a single definition shared by both output files.

Lobby & Visitor Parking, where present, additionally carries its own corridor-door connector (§7c convention) representing the personnel entry path, labelled “Lobby access” to distinguish it from room corridor-doors.

Bottom Utility Row (separate labelled row below the room grid and below the final corridor, not merged into the Site Context Strip): unless the input’s facility-level fields explicitly declare a different bulk-utility element set, populate this row with the following fixed reference-implementation default sequence, in this exact left-to-right order, evenly spaced: (1) Utility Yard; (2) ETP / Waste Treatment Plant; (3) Fire Water Tank & Pump House – the same versioned default mechanism as the Site Context Strip above, grouped per §8a’s campus-level utility modelling. An explicit input-declared override is likewise tagged CONFIRMED in Appendix A rather than ASSUMED.

This split applies to File 2 only; it is a site-layout decision for the Floor-Plan Adjacency presentation, not a Room-Register content decision. File 1's consolidated equivalent of this site/circulation content is the §8c Site & Circulation Register.

### 8c. Site & Circulation Register (File 1 Matrix)

File 1 shall include a Site & Circulation Register: a single three-row matrix consolidating every site-level and circulation element modelled for the project, positioned in File 1’s output order immediately after the Personnel Transition Register and before the Validation Summary (§6). Like every other register in this script, its content is read directly off the same canonical Facility Data Model that already drives the Site Context Strip, corridors and Bottom Utility Row of File 2 (§6a), so the two output files can never disagree on site or circulation content.

Top row: the Site Context Strip element set exactly as resolved by §8b (the fixed four-element default – Truck Entry / Inbound Loading Court, Outbound Dispatch Court, Main Gate & Security Post, Lobby & Visitor Parking – or the input-declared override where one applies), reproduced in the same left-to-right order.

Middle row: every circulation corridor generated for the run by §7d (Corridor 1, Corridor 2, … Corridor K), listed in ascending numeric order only – no room content is shown in this row. K is computed exactly as in §7d and cross-checked by §20’s Corridor Sequencing gate, never fixed in advance or hardcoded to a specific project’s room count.

Bottom row: the Bottom Utility Row element set exactly as resolved by §8b (the fixed three-element default – Utility Yard, ETP / Waste Treatment Plant, Fire Water Tank & Pump House – or the input-declared override where one applies), reproduced in the same left-to-right order.

This register is a read-only summary provided for reviewer convenience; it introduces no site or circulation content beyond what §7d and §8b already define, and is regenerated whenever either of those sections’ outputs change for a given run, so it can never drift out of sync with File 2.

### 8d. Corridor and Other Details Register (File 1 Matrix)

File 1 shall include a Corridor and Other Details Register, positioned in File 1’s output order immediately after the Site & Circulation Register (§8c) and before the Validation Summary (§6). Like every other register in this script, its content is read directly off the same canonical Facility Data Model that already drives the Site Context Strip, corridors and Bottom Utility Row of File 2 (§6a) and the §8c Site & Circulation Register, so this register can never disagree with either of them.

Where §8c presents the site/circulation content as one consolidated three-row matrix, this register itemises the identical content as individually addressable rows in a fixed Position / Box Name format, so each site box and each corridor can be referenced, queried or cross-checked on its own line.

Columns (fixed, two columns): Position; Box Name.

Top-row section: one row per element of the §8b Site Context Strip, in the same left-to-right order resolved by §8b (the fixed four-element default, or the input-declared override where one applies). Position is written as “Top row – Box {n}”, numbered left to right starting at 1; Box Name reproduces the element’s resolved name exactly as it appears on File 2. Reference- implementation default sequence: Top row – Box 1 – Truck Entry / Inbound Loading Court; Top row – Box 2 – Outbound Dispatch Court; Top row – Box 3 – Main Gate & Security Post; Top row – Box 4 – Lobby & Visitor Parking.

Corridor section: one row per circulation corridor generated for the run by §7d (Corridor 1, Corridor 2, … Corridor K), listed in ascending numeric order, positioned immediately below the top-row section and above the bottom-row section. Position is written as “Corridor {n}”; Box Name states the corridor’s descriptive role (Material Corridor / Personnel Corridor segment, per the §7a dual-corridor rule) where the canonical model assigns one, or is left blank where a corridor band carries mixed/undifferentiated flow. K is computed exactly as in §7d and cross-checked by §20’s Corridor Sequencing gate, never fixed in advance or hardcoded to a specific project’s room count.

Bottom-row section: one row per element of the §8b Bottom Utility Row, in the same left-to-right order resolved by §8b (the fixed three-element default, or the input-declared override where one applies). Position is written as “Bottom row – Box {n}”, numbered left to right starting at 1; Box Name reproduces the element’s resolved name exactly as it appears on File 2. Reference- implementation default sequence: Bottom row – Box 1 – Utility Yard; Bottom row – Box 2 – ETP / Waste Treatment Plant; Bottom row – Box 3 – Fire Water Tank & Pump House.

This register is a read-only itemised summary provided for reviewer convenience; it introduces no site, circulation or corridor content beyond what §7d and §8b already define, and is regenerated whenever either of those sections’ outputs change for a given run, so it can never drift out of sync with File 2 or with the §8c Site & Circulation Register.

### 8e. Exterior Access & Shutter Register (File 1 Matrix)

File 1 shall include an Exterior Access & Shutter Register, positioned in File 1’s output order immediately after the Corridor and Other Details Register (§8d) and before the Validation Summary (§6). Like every other register in this script, its content is read directly off the same canonical Facility Data Model that already drives the §7h Exterior Truck-Entry Shutter Rule, so this register can never disagree with File 2.

Columns (fixed): Room_ID; Room Name; Role; Exterior Wall Elevation; Shutter Purpose.

Exactly two rows are expected on a typical run – one for the room carrying the Material Reception role tag and one for the Internal Dispatch room – listing Exterior Wall Elevation as Left or Right per the §7d row-end pinning rule (Left for a first-column room, Right for a last-column room), and Shutter Purpose as “Truck entry (inbound)” or “Truck entry (outbound)” respectively.

Where either role is undetected for a given run (per §7b/§10), that row is omitted here and the gap is recorded in Appendix B rather than invented.

## 9. ROOM NUMBERING ENGINE

Ignore any source room numbering; generate new numbering dynamically using the exact, reproducible rule below. No rule anywhere in this script – this section, §7a’s adjacency/placement logic, §8’s zoning, §11’s change-room detection, or the diagram renderers in §7c/§18b – may reference a literal Room_ID (e.g. “R-01”, “B1-WH-014”) as a condition or trigger. Every Room_ID that appears in this document is an illustrative example of the format only; the actual identifiers are produced solely by applying the rule below to whatever rooms a given run’s input contains.

Threshold rule: if the facility has exactly one building and 75 or fewer total rooms, use flat sequential IDs zero-padded to two digits (R-01, R-02, … R-99). Otherwise (multiple buildings, or more than 75 rooms), use composite IDs in the form B{building_seq}-{zone_code}-{room_seq}, e.g. B1-WH-014. This threshold is a fixed constant, so the same input always resolves to the same scheme.

Zone codes are a fixed abbreviation table assigned once per project from the functional zones actually present (e.g. WH = Warehouse, QC = Quality Control, MFG = Manufacturing, PKG = Packaging, UTL = Utilities), stated in the Room Register header.

Sequence assignment (applies to either scheme): within a building/zone, assign sequence numbers by the exact reading-order traversal of the Phase-1/Phase-2 packed coordinates from §7a – top-to-bottom first, then left-to-right for rooms at the same vertical position. Ties are broken by ascending alphabetical order of Room Name.

Room IDs, once assigned within a run, are never reassigned to a different room within that same run’s outputs – File 1, File 2, and every supporting register reference the identical ID set.

## 10. FINISHED GOODS RULE

Always maintain the sequence: Labelling -> Case Packing -> Finished Goods Quarantine -> Finished Goods Storage -> Internal Dispatch -> Outbound Dispatch Court. Generate both an Internal Dispatch Room and an External Dispatch Court as distinct entities. This is a mandatory two-Room_ID requirement, not two labels describing one room: a facility lacking an Internal Dispatch entity with its own Room_ID, distinct from Finished Goods Storage, fails the Dispatch quality gate (§20) regardless of how the site-level Outbound Dispatch Court is described.

The room occupying the “Finished Goods Storage” node of this chain – auto-detected, on every run, by pattern-matching its Manufacturing Operation/Stage text against a controlled-storage / post-release-storage / finished-goods-storage keyword pattern, never by a literal Room_ID – is this section’s terminus room, referenced by §7d’s row-end pinning rule and §7h’s shutter rule as “the §10 terminus room.” The Internal Dispatch room is always sequenced and pinned immediately adjacent to this terminus room per §7d, never separated from it by an intervening zone.

## 11. CHANGE ROOM ENGINE

Automatically detect every operator movement across a cleanliness-zone boundary and generate a Change Room, Personnel Airlock, or Gowning Area at that boundary. The concrete detection rule:

Define a fixed, ordered cleanliness scale: Unclassified < CNC < Grade D < Grade C < Grade B < Grade A, with Containment/negative-pressure treated as an orthogonal tag (a room can be, for example, “Grade C, Containment”).

For every edge in the §7a adjacency graph connecting two rooms/zones with different cleanliness-scale values, insert exactly one change-room/airlock gating that edge, unless one already exists on the shared corridor serving both rooms.

De-duplication rule: if two or more rooms cross the identical zone-boundary pair and are adjacent to the same corridor segment, generate exactly one shared change room on that corridor, referenced by all served rooms in the Personnel Transition Register – never one change room per served room.

Separate Entry and Exit change rooms are generated only where the origin or destination room carries the Containment tag; all other transitions use a single combined change room.

## 12. SHARED ROOM ENGINE

Automatically determine which rooms can be shared across drugs/products and mark them SHARED; shared rooms remain functionally independent per drug (separate batch records, changeover and cleaning-validation status). A room/equipment instance may be shared across two or more drugs only when ALL of the following hold – otherwise it is dedicated per product or per product family:

No product incompatibility, cross-contamination or sensitization risk between the sharing drugs at the applicable potency/toxicology thresholds;

Cleaning validation between the sharing drugs is demonstrably feasible (compatible cleaning agents/methods, no unvalidatable residue-carryover risk);

The sharing drugs do not require concurrent (simultaneous) production in that room – campaign-based scheduling is feasible without breaching demand timelines;

Process technology and equipment/container-closure requirements are compatible across the sharing drugs;

No regulatory restriction mandates physical segregation for any sharing drug (e.g. beta-lactam, certain hormonal, cytotoxic or biological products are never shared with anything, by regulation, regardless of the other four criteria).

### 12a. Automatic Room Derivation (all drug counts, 2 to 200+)

Rooms are never authored, named, or enumerated per project; every room in the canonical Facility Data Model is derived mechanically from the Equipment Matrix’s own rows, by the following fixed procedure, applied identically regardless of drug count.

Normalize each Equipment Matrix row’s Manufacturing Operation and Cleanroom Grade / HVAC Classification fields (case-insensitive, whitespace-trimmed) as that row’s Room Derivation Key.

Group all Equipment Matrix rows across every drug by identical Room Derivation Key into one candidate Room; a candidate Room’s Room Name is the Manufacturing Operation text of its lowest-Process-Sequence-Number constituent row, and its Zone Class is derived from its Cleanroom Grade / HVAC Classification field via the fixed Grade-Mapping Table of §12b.

A candidate Room whose constituent rows come from two or more drugs is SHARED only if every §12 sharing criterion holds for every pair of contributing drugs; where the input carries an explicit compatibility/segregation field, that field is authoritative, tagged CONFIRMED. Where it does not, the fixed keyword rule of §12c applies as a fallback, tagged ASSUMED. A candidate Room failing this test is split into one dedicated Room per non-shareable drug instead, each retaining the same Room Derivation Key and Zone Class.

Functional-zone assignment for each candidate Room uses the fixed Operation/Stage-to-Zone lookup of §12d, checked first against the Manufacturing Operation text (for cross-cutting functions such as QC that can appear inside a Stage label shared with non-QC operations) and then against the Manufacturing Stage field -- never by matching the Manufacturing Operation text alone for production-flow zones, so an unfamiliar operation name still resolves to the correct zone via its declared Stage. A Manufacturing Stage value unrecognized by either lookup falls back to a Zone-Class-based default (never guessed blindly) and the gap is recorded in Appendix B.

Candidate Rooms are ordered for layout by ascending functional-zone position (§12d’s fixed zone sequence), then by ascending Process Sequence Number of their lowest-numbered constituent row, then by ascending Room Name – the same zone-clustered, sequence-preferred order §7a Phase 1 requires, computed here directly from the input rather than authored per project.

Change Rooms (§11) are then inserted by walking this ordered candidate-Room sequence and comparing each room’s Zone-Class scale value (§12b) to the previous room’s; wherever the scale value changes, one Change Room is inserted at that exact point in the sequence, tagged with the crossed grade pair. An identical grade-pair boundary occurring more than once in the sequence produces only one Change Room the first time it is encountered, per §11’s de-duplication rule – this walk is the concrete mechanism by which §11’s graph-edge detection is carried out.

Room_ID assignment (§9) is always computed from the final packed row/column coordinates produced by §7d/§7a – including the §7d row-end pinning of the Material Reception and Internal Dispatch rooms – never from this section’s pre-pack candidate order, so the numbering always reflects the sheet’s actual reading order.

### 12b. Zone Class Grade-Mapping Table

A fixed, versioned pattern-matching table (§24) mapping any Cleanroom Grade / HVAC Classification free text to one of the script’s five Zone Class categories and their ordered scale value (Unclassified/CNC=0 < Grade D=1 < Grade C=2 < Grade B=3 < Grade A=4). Combined-grade patterns are matched before single-grade patterns, so a “Grade C/D” field can never be mis-read as plain “Grade C” or plain “Grade D”.

A field containing “Grade A/B” (in any spacing) maps to Zone Class Grade B – the qualified background environment; Grade A is the local first-air condition within it.

A field containing “Grade C/D” together with “aseptic core” maps to Grade D; the same “Grade C/D” combination without “aseptic core” (an infeed/discharge cascade description) maps to Grade B, since the higher discharge-side grade governs the room’s classification.

A field containing “Grade C”, “Grade D”, “Grade B”, or “Grade A” alone (not part of a combined pattern above) maps to that single grade.

Any other text (Unclassified, CNC, Controlled-Not-Classified, blank, or unrecognized wording) maps to Unclassified/CNC – the safe default, never a guessed classified grade.

### 12c. Default Segregation Keyword Rule

Used only as a fallback where the Equipment Matrix carries no explicit compatibility/segregation field for a drug. A drug is flagged NEVER-SHARED with any other drug if its Drug Name or Ingredient field contains, case-insensitively, any fixed keyword stem from the §24 versioned keyword list (covering, at minimum, beta-lactam/penicillin/cephalosporin stems, hormonal and steroid stems, cytotoxic/oncology/chemotherapy stems, and biological/monoclonal/vaccine/live-organism stems). A drug matching none of these stems remains eligible for sharing subject to the other four §12 criteria. An explicit input-declared compatibility/segregation field, where present, always overrides this fallback and is tagged CONFIRMED rather than ASSUMED.

### 12d. Operation/Stage-to-Zone Lookup

A fixed, versioned keyword-pattern table (§24) mapping Manufacturing Operation and Manufacturing Stage free text to the script’s fixed functional zones (Warehouse, Sampling & Dispensing, Change Rooms, Core Aseptic Processing, Capping, Inspection & Primary Packaging, Secondary Packaging, Finished Goods & Dispatch, Quality Control, Utilities), applied in the fixed zone sequence listed. Operation-text patterns (e.g. a QC/LIMS/Quality-Control keyword) are checked first, since a cross-cutting function can share a Stage label with unrelated operations; Stage-text patterns (receipt/reception, quarantine, sampling, dispensing/weighing, preparation/filtration/holding/transfer/filling/closure, capping/crimping, inspection/testing/labelling, secondary packaging/case packing/palletizing, finished goods/dispatch) are checked second; an unrecognized value falls back to a Zone-Class-based default as described in §12a.

## 13. ROOM BLOCK CONTENT

Each room block in File 1’s Engineering-Drawing diagram (§18b) shall display exactly four visible fields, and no others: (1) Room Number, shown as a compact tag/chip in one corner; (2) Zone Class – the HVAC/cleanroom classification (e.g. “Grade C”, “CNC”, “Unclassified”), shown as a second tag/badge in the opposite corner, and also reflected in the block’s fill/border colour against the Legend; (3) Zone (the short zone name only, e.g. “Artesunate Suite”); (4) Manufacturing Process, abbreviated to a short label. Dimensions, Area, Pressure Regime, Equipment, Utilities, Personnel Transition requirement, Drug/Product Name and the traceability reference are withheld from this diagram and exist only in the Room Register and supporting registers.

Every room block additionally carries its full Source_Record_ID list as shape alt-text/metadata wherever the generation environment supports native shape metadata; where it does not, the same linkage is fully recoverable from Appendix E (Source Traceability Register) by Room_ID, so traceability is never lost, only moved off the visible drawing.

### 13a. File 2 Extended Field Set

File 2’s room block (§7c presentation) uses a fixed, line-based card layout, applied identically to every room card regardless of drug or room count, never varied or simplified per project:

Topline (a single row across the top of the card, mandatory on every card): Room Number, shown as a compact tag/chip in one corner; Zone, the short functional zone name (e.g. “Core Aseptic Processing”); Zone Class, the HVAC/cleanroom classification (e.g. “Grade C”, “CNC”, “Unclassified”), shown as a badge and also reflected in the card’s fill/border colour against the Legend; and Pressure Regime, shown on this line as an icon only – sourced exclusively from the facility-level HVAC/AHU Register’s Pressure Regime column (§25a), mapped to the fixed five-category set (Strong Positive, Positive, Neutral/slight positive, Negative, Ambient/N/A) and never inferred from the room’s Zone Class or guessed. A room with no HVAC/AHU Register entry is flagged by the Pressure-regime completeness gate (§20), not defaulted silently. The icon-to-category mapping is cross-referenced against its full text label in the Legend (§18c), so the on-card icon alone remains unambiguous.

Second line: Room Name – the room’s full name as carried in the §13c Room Register (the Manufacturing Operation text of its lowest-Process-Sequence-Number constituent row, per §12a), reproduced verbatim; never abbreviated to a short label and never independently authored for the diagram.

Third line: Room Dimensions – the same value shown in the §13c Room Register, displayed as a compact L x W tag; never independently computed for the diagram and never rounded or altered from the register’s value. This is also the value that drives the card’s own width and height via the §7a Phase 1 dimension-scaled zone-grid method (Room Dimensions × the fixed units-per-metre scale constant, §24): the card’s footprint is always proportional to the room’s true L x W footprint, never a uniform fixed cell size and never shrunk to fit content. Where the Equipment Detail Block below requires more vertical space than the scaled height provides, only the card’s height extends downward to accommodate it – the card’s width, and its scaled proportion, are never altered to compensate. A room whose Room Register entry has no Dimensions value (a gap recorded in Appendix B) omits this line rather than displaying a placeholder. The fixed units-per-metre scale constant itself (§24) is set large enough that the full Topline, Room Name, Room Dimensions tag and every Equipment Detail Block line remain legibly rendered without requiring text below the sheet’s minimum legible size, at every drug and room count from 2 to 200+; this constant is increased once, globally, in the §24 lookup table, never tuned per project or per room. The fixed minimum card size floor (§24) is itself calibrated below the smallest room dimensions the §13c optimum-area formula typically produces, so it functions only as a rare legibility safeguard for exceptional edge-case rooms – never as the prevailing determinant of a typical room's rendered proportions; if a project's typical computed Room Dimensions shift significantly, the floor is recalibrated downward with them in the same §24 lookup table update, so true dimension-driven scaling continues to govern the great majority of room cards rather than the floor.

Fourth line onward – Equipment Detail Block: every room with ≥1 Equipment Matrix entry mandatorily lists its equipment on the card, one line per Source_Record_ID-linked item, in the same Room_ID-then-Source_Record_ID order as the §13b Equipment Register – this field is never omitted for space, and the card’s minimum height (§24 lookup table) auto-grows without a fixed ceiling to accommodate however many lines the room’s full equipment list requires. Each line shows, for that single item, two parts: (i) Equipment Model immediately followed by Equipment Name, the two joined into a single text run and shortened to a fixed maximum of 30 characters (with a trailing ellipsis marking the shortening) whenever their combined length exceeds that limit – applied identically to every item, at every drug and room count, never authored or tuned per room or per drug; where the source Equipment Model is genuinely absent for an item, Equipment Name alone is shortened to the same fixed 30-character maximum, never an invented model value; and (ii) Equipment Dimensions, shown on the same line following the shortened Model/Name text, always reproduced in full from the §13b Equipment Register and never itself shortened, truncated, or rounded. No item-count cap or “+N more” shorthand is ever applied to this block: every Equipment-Matrix-linked item for the room appears as its own full line, at every drug and room count from 2 to 200+ – only the Model/Name text of each line is subject to the fixed 30-character shortening above, never the item list itself. A room with zero Equipment Matrix entries omits the Equipment Detail Block entirely.

In addition to the line-based content above, every room card also carries an Equipment Watermark (background): a graphical equipment-illustration watermark, not a text watermark, and not a text-only equipment list substituting for it. This watermark is a mandatory element of every File 2 room card meeting the ≥1 Equipment Matrix entry condition below: no such room card may be released without it, and no generation pass may treat the watermark layer as optional, as a stretch goal, or as a field that may be skipped while the foreground Equipment Detail Block (above) is still shown. Each room with ≥1 Equipment Matrix entry carries a watermark composed of exactly one pictogram/icon for every Equipment Register (§13b) item – i.e. every Source_Record_ID-linked equipment row – linked to the room, so the total watermark icon count on a card always equals the total equipment-item count shown in that room’s Equipment Detail Block (§13a) above, never a distinct-Equipment-Category count and never fewer icons than items (each item’s Number of Equipment Required quantity remains a text value within its Equipment Detail Block line and is never expanded into repeated icons here) – rendered once behind the room card’s fill and beneath every foreground element, as a clearly visible, moderate-opacity (reference implementation: 22-30% fill opacity), coloured, non-interactive background illustration. Each icon is selected deterministically from a fixed, versioned icon-lookup table keyed by Equipment Category, matched by keyword pattern against the Equipment Category text – never by literal equipment name or Room_ID – to the following fixed recipe set, each icon built as a true multi-primitive vector illustration per the §7f vector icon construction rule (never a single unstyled rectangle, circle, or outline): a category matching a vessel/tank/hold/compounding/reactor pattern renders as a cylinder silhouette (a body rectangle capped with an ellipse); a category matching a filtration/skid pattern renders as a rectangular skid body plus two small circular gauge dials; a category matching a transfer/conveyor/bulk-transfer pattern renders as an elongated rectangle plus a row of small roller circles along its length; a category matching a washing/tunnel/depyrogenation pattern renders as an elongated rectangle plus a chevron/wave-line motif; a category matching a filling/stoppering/capping/crimping/line pattern renders as a body rectangle plus a row of small nozzle-head circles along its top edge; a category matching a lyophilizer/freeze-drying pattern renders as a body rectangle plus a door circle plus two small foot rectangles; a category matching a storage/quarantine/controlled-storage/system pattern renders as a stacked-rectangle shelf/rack motif; a category matching a station/booth/weighing/testing pattern, or any category matching none of the above patterns, renders as the generic skid/station fallback icon (a rounded rectangle body plus one gauge-dial circle) – so every Equipment Category, present or future, resolves to a defined multi-primitive icon without ever being hardcoded per drug, room name, or Room_ID. Each category’s fill colour is likewise fixed in the same versioned icon-colour lookup table – never a photographic reproduction, never a brand- or product-specific image. Where a room’s equipment spans more than one Equipment Category, its icons are arranged in the same fixed, deterministic Room_ID-then-Source_Record_ID order as the Equipment Detail Block (§13a) above – one icon per line, in that same order – within the same coloured background layer, sized in direct proportion to the same room-card scale used to size the card itself (the §24 units-per-metre constant referenced in §13a’s Third line), and spaced per the versioned lookup table so the combined icon set always fills a fixed maximum footprint of the card (reference implementation: 85% of card width/height combined) – never a fixed pixel size independent of the card, so the watermark grows and shrinks in step with the room card’s own dimension-driven scaling – centred as a group, per the same versioned lookup table referenced in §24, never left to per-run judgement. A room with zero Equipment Matrix entries carries no watermark. The watermark is decorative/traceability-only and never the sole source for an equipment fact; the Equipment Register (§13b) remains authoritative for the definitive equipment list, quantities and categories.

All of the above card content is additive to, never a replacement for, the Room Register / Equipment Register / HVAC-AHU Register as the systems of record. Every foreground element (Room Number tag, Zone label, Zone Class badge, Pressure Regime icon, Room Name, Room Dimensions, and every Equipment Detail Block line) renders in a stacking order strictly above the Equipment Watermark, so the watermark can never obscure or reduce the legibility of any foreground field (enforced by the Watermark Legibility Gate, §20).

### 13b. Equipment Register

File 1 shall include an Equipment Register, positioned immediately after the Room Register, consolidating every Equipment-Matrix-linked item across all rooms into one table.

Columns (fixed, one row per Room_ID / Source_Record_ID pair): Room (Room_ID); Source_Record_ID; Equipment (the Equipment Name field from the Equipment Matrix, reproduced verbatim, never paraphrased or truncated); Category (the Equipment Matrix’s Equipment Category field); Qty (the Equipment Matrix’s Number of Equipment Required field, defaulting to 1 only where the source field is genuinely absent, and tagged ASSUMED in that case per §21); Dimensions (the Equipment Matrix’s footprint/capacity-derived dimension where the source data provides one, expressed as a compact L x W or diameter x height; where the source field is genuinely absent, DERIVED from the same §24 fixed equipment-footprint-dimensions lookup table keyed by Equipment Category, tagged ASSUMED in that case per §21).

Sort order: by Room_ID ascending, then by Source_Record_ID ascending within each room – the same key already used for the Room Register and Appendix E under the Determinism Contract (§24).

Coverage rule: a room is included only if at least one Source_Record_ID from the Equipment Matrix maps to it. Support and utility rooms with no matrix-linked equipment are omitted from this register, with a short note stating that their principal fixtures, if any, are described instead in the Room Register’s process description and on their diagram card.

This register is additive to, never a replacement for, the Room Register and the Source Traceability Register (Appendix E): both are generated from the same canonical Facility Data Model so they can never disagree.

### 13c. Room Register

File 1 shall include a Room Register, positioned immediately before the Equipment Register (§13b), consolidating one row per room in the canonical Facility Data Model.

Columns (fixed): Room_ID; Room Name; Zone; Zone Class; Room Dimensions; Pressure Regime; Shared (2+ drugs); Source_Record_ID(s); Confidence.

Room Dimensions is expressed as a compact L x W (metres). For every room with ≥1 linked Equipment Register entry, it is DERIVED as the sum of three fixed, versioned components (§24 lookup table), never left blank and never computed ad hoc outside that lookup table: (i) an Equipment Footprint component – the combined footprint of every Equipment Register (§13b) item linked to the room, packed by the same fixed multi-item packing formula on every run; (ii) a Personnel Circulation Buffer component – a fixed clearance allowance added around the packed equipment footprint for operator movement and access, read from the §24 lookup table; and (iii) a Process-Specific Additional Buffer component – a further fixed allowance, read from the same §24 lookup table and keyed by Manufacturing Operation/Stage keyword pattern (the same mechanism as the §12d Operation/Stage-to-Zone lookup), applied only where the room’s linked operation matches a pattern the lookup table flags as requiring extra clearance, and omitted (zero addition) for every non-matching room. These three components are summed, never averaged and never individually capped or omitted, into a single optimum plan area. The final L x W packing that expresses this optimum area as a rectangle is itself bounded so its total area never exceeds a fixed maximum inflation multiple of that optimum area (reference implementation: 1.15x), so the room is never sized excessively larger than the calculated optimum; where the fixed elongation ratio used to shape L relative to W would otherwise exceed that multiple, both dimensions are scaled back proportionally until the cap is met, always preserving the packed equipment footprint of component (i) as an absolute minimum floor that is never reduced below. For a room with zero linked Equipment Register entries, Room Dimensions falls back to the same §24 fixed room-dimension-range lookup table keyed by Zone/Process type, since no equipment footprint exists to compute from, and is tagged ASSUMED rather than DERIVED.

Sort order: by Room_ID ascending – the same key already used for the Equipment Register and Appendix E under the Determinism Contract (§24).

## 14. CONSTRAINT-BASED LAYOUT ENGINE

Generate layouts using engineering constraints: mandatory/preferred/prohibited adjacencies; personnel, material, waste, maintenance and utility flow; loading and dispatch access; expansion space; room dimensions and aspect ratio; HVAC zones and pressure cascade; wall sharing; shortest travel distance; zero overlap. §7a is the algorithm that applies these constraints.

## 15. LAYOUT OPTIMIZATION

Continuously improve layout quality by minimizing operator travel, material travel, crossovers, dead ends, congestion, cross-contamination risk, maintenance-access difficulty and future-modification cost. This is the objective function §7a Phase 2’s bounded refinement passes optimize against.

## 16. QC GROUPING

Automatically group Microbiology, Chemical QC, Environmental Monitoring, Sampling Support, Analytical Laboratories, and Sample Storage. Every room tagged QC-functional forms one mandatory-adjacency clique in the §7a adjacency graph (every QC room is mandatorily adjacent to at least one other QC room), and QC rooms are never assigned to the Utilities zone. Do not separate related QC functions unless a stated cross-contamination or containment constraint from §11/§12 requires it.

### 16a. Fixed Quality Control Support Rooms

Regardless of which QC-tagged operations the Equipment Matrix happens to contain, the canonical Facility Data Model always includes exactly one QC Chemical Laboratory, one QC Microbiology Laboratory, and one Environmental Monitoring & Sample Storage room as fixed campus-level QC support rooms – generated once per facility, never multiplied per drug – in addition to any QC-tagged room derived directly from Equipment Matrix rows via §12a/§12d (e.g. a QC Release/LIMS room, where the input contains such an operation). These fixed rooms are tagged ASSUMED, since they carry no Equipment-Matrix-linked Source_Record_ID.

## 17. UTILITY GROUPING

Group HVAC, Compressed Air, Steam, Purified Water, WFI, Nitrogen, Vacuum, Electrical, Mechanical Rooms, Technical Corridor and Maintenance Access into the Rear/Utilities zone of §8. Every room tagged Utility-functional forms one mandatory-adjacency clique, placed as the final zone in the Phase-1 packing order of §7a, and utility rooms never interleave with production or QC zones on the campus grid (§8a).

### 17a. Fixed Utility Support Rooms

Regardless of the specific utilities named in the Utility Requirements column, the canonical Facility Data Model always includes one HVAC/AHU Plant Room and one Electrical Room – generated once at the facility level, never per drug. It additionally includes one WFI Generation & Storage room only where at least one Equipment Matrix row’s Utility Requirements field references WFI, one Purified Water Generation & Storage room only where at least one row references Purified Water, and one Compressed Air / Nitrogen Utility Room only where at least one row references Compressed Air, Nitrogen, or Vacuum – each omitted, never guessed, when the input carries no such reference.

## 18. DIAGRAM RULES

Both output diagrams shall be clean, readable, compact, free of overlapping blocks, logically spaced, with consistent block sizing; small room blocks may use compact text.

### 18b. File 1 – Engineering-Drawing Presentation

File 1’s Detailed Block Diagram is presented as a conventional pharmaceutical manufacturing facility engineering/GMP layout drawing, not a data-sheet grid. The rendered sheet shall include:

Room card sizing per zone scaled to each room's actual §13c Room Dimensions via the fixed units-per-metre scale constant in the §24 lookup table (dimension-scaled cell/gap/wrap method); room card proportions reflect the room's real L x W footprint rather than a uniform fixed cell size, while overall card content remains driven by §13's fixed four-field content, not by variable text length.

Wall-style room borders: a heavier outer stroke plus a lighter inner stroke around each room block, standing in for wall thickness.

A drawing sheet border/frame, a title block (project, drawing title, drawing number, revision letter, scale note, sheet number, status/not-for-construction flag, drawn/checked-approved fields), a north arrow, and a graphic scale bar labelled not-to-scale/schematic.

A single compact Legend block (HVAC/cleanroom colour key, material/personnel flow arrow key, room-number tag symbol key, Zone Class badge symbol key) replacing any per-room repetition of that information.

Material and personnel flow between zones shown as connector arrows (per §7a’s dual-corridor rule), coloured and styled per the Legend.

### 18c. File 2 – Legend and Connector Convention

File 2 does not render File 1’s abstracted zone-to-zone flow arrows; it renders only the §7g Material and Personnel Flow Overlay, and the single compact Legend block is adjusted accordingly. The Legend is always rendered as its own bordered box, positioned below the entire building floor plan – below the §8b Bottom Utility Row, at the foot of the sheet – spanning the same width as the room grid above it, and never interleaved between rows, corridors, or site elements. Every bullet below is a mandatory row inside that box on every File 2 sheet, regardless of room count or sheet-split (§18a):

A Corridor key showing the labelled-band style used for Corridor 1, 2, 3, … (§7d), distinct from room cards and from the Site Context Strip / Bottom Utility Row styling.

A door/opening symbol key, explicitly captioned “schematic convention, not a validated door schedule”, and covering both the §7e room-to-corridor door (the default case for every room) and any §7c room-to-room fallback door.

A vehicle-route key showing the inbound route and outbound route line style (§7b) in their single unified bold, brown, dotted Truck Route colour, distinguished from each other only by label/endpoint, and both distinct from the door convention and from the §7g Material/Personnel Flow Overlay colours.

A Pressure Regime key, one row per §13a’s five categories, showing both the icon and its abbreviated text label side by side, so the icon-only representation shown on every room card’s topline is cross-referenced against its full text label in a single place.

A one-line Equipment Watermark note stating that the clearly visible, coloured background pictogram(s) inside a room card are generic icons, one per equipment item actually linked to that room (§13a), matching the room’s Equipment Detail Block item-for-item, purely for at-a-glance identification and traceability, and carry no information beyond what the Equipment Register (§13b) already states authoritatively.

The HVAC/cleanroom colour key, room-number tag symbol key, and Zone Class badge symbol key, styled consistently with File 1’s Legend.

A Site/Utility Pictogram key (§7f) showing the landscaping, vehicle, tank, and pump icons used on the Site Context Strip and Bottom Utility Row, distinct from the Equipment Watermark icon set.

A Material/Personnel Flow key showing the bold solid blue Material Flow arrow and the bold solid green Personnel Flow arrow of §7g, both distinguished by colour and line-weight from the dashed vehicle-route and corridor-band conventions above.

### 18a. Sheet-Splitting Threshold

If the canonical Facility Data Model contains more than 60 rooms in a single building, or more than one building, automatically generate a hierarchical sheet set for File 2 instead of one overloaded sheet: Sheet 1 (Campus/Site block diagram, one box per building); Sheet 2+ (one Detailed Floor-Plan per building); a final Legend/Index sheet cross-referencing every Room_ID to its sheet and Building_ID. The 60-room/multi-building trigger is a fixed constant so the same input always produces the same sheet count and split. Every sheet in this set is a page/section inside the single File 2 output, never a separate file. File 1 is unaffected by this threshold and remains one document regardless of room count.

## 19. VALIDATION ENGINE

Before final output, verify: no overlapping rooms; logical room numbering; logical warehouse layout; correct dispatch arrangement; correct finished-goods flow; QC grouped correctly; utilities grouped correctly; change rooms correctly placed; no unnecessary crossovers; no blocked access; logical personnel flow; logical material flow; logical waste flow; expansion area retained. Because §7a constructs the layout so overlap and crossover are structurally prevented rather than merely hoped for, this pass is a confirmation of the construction, not a search for accidental bugs – if it ever fails, the algorithm has a defect and must be fixed, not the one offending room.

## 20. QUALITY GATES

Generate PASS/FAIL for each of the following before releasing either output file:

Room Layout (zero overlap)

Flow Validation (material/personnel)

QC Arrangement

Warehouse Arrangement

Dispatch (§10’s two-Room_ID requirement satisfied)

Numbering (§9’s scheme correctly applied)

Adjacency (mandatory/preferred/prohibited constraints honoured)

Transition Rooms (§11’s change rooms correctly placed and de-duplicated)

Utilities (§17’s clustering honoured)

Diagram Readability (both files)

Traceability gate: every room carries at least one Source_Record_ID (§13b, Appendix E) unless it is a support/utility room with no matrix-mapped equipment, in which case it is tagged ASSUMED/TBD instead – no room may be untraceable and unlabelled simultaneously.

Determinism gate: the canonical Facility Data Model is recomputed a second time from the same input and diffed field-by-field, including every room coordinate, against the first computation – PASS requires zero differences (full basis in §24).

Scale/performance gate: report the actual room count, building count, and sheet count produced, and confirm the §25 complexity bounds were not exceeded.

Pressure-regime completeness gate: every room in the canonical Facility Data Model carries a Pressure Regime value sourced from the HVAC/AHU Register, rendered on File 2 as both the §13a icon and its abbreviated text label; any room without a sourced value is flagged, never silently defaulted or shown with only one of the two representations.

Equipment Watermark Coverage gate: every File 2 room card for a room with ≥1 Equipment Matrix entry carries an Equipment Watermark (§13a); PASS requires zero qualifying rooms with a missing, simplified-out, or deferred watermark layer. A room card that shows only the foreground Equipment list without the background watermark fails this gate regardless of how the rest of the card renders. A watermark rendered as a single unstyled primitive (a bare rectangle, circle, or outline) rather than the §13a multi-primitive icon recipe for its matched category fails this gate identically to a missing watermark. This gate is checked before the Watermark Legibility gate below, since legibility of an absent watermark cannot be evaluated.

Watermark Legibility gate: for every room card carrying an Equipment Watermark (§13a), verify every foreground element (Room Number tag, Zone label, Zone Class badge, Pressure Regime icon, Room Name, Room Dimensions, Equipment Detail Block lines) retains its full stacking-order precedence over the watermark and meets a minimum foreground/background contrast threshold (reference implementation: 4.5:1). Where a watermark repeat instance would fall directly beneath a foreground element’s bounding box, that repeat instance is skipped rather than the foreground element’s contrast being reduced. PASS requires zero foreground elements with reduced legibility across all room cards.

Room/Equipment Dimension Consistency gate: every Room Dimensions and Equipment Dimensions value shown on a File 2 room card matches, character-for-character, the corresponding §13c Room Register / §13b Equipment Register value for that Room_ID/Source_Record_ID; PASS requires zero mismatches and zero File 2-only dimension values with no register counterpart.

Flow Overlay Routing gate: both the §7g Material Flow and Personnel Flow traces are confirmed present on every eligible sheet (per §7g’s mandatory-presence rule), and are then checked under the identical geometric intersection test as the Route/Boundary Overlap gate; PASS requires zero missing traces on an eligible sheet and zero intersections between either trace and any room card, Site Context Strip box, or Bottom Utility Row box.

Exterior Access & Shutter gate: the room carrying the Material Reception role tag and the Internal Dispatch room are each positioned at a row-end column per §7d’s pinning rule, each carries exactly one §7h shutter on its exterior perimeter edge, and each shutter matches its corresponding §8e register row exactly; PASS requires zero missing, misplaced, or mismatched shutters for either detected role.

Illustrated Presentation Completeness gate: every File 2 sheet carries its title banner, north arrow, scale bar, and the full set of Site/Utility pictograms required by §7f; PASS requires zero sheets with a missing, simplified-out, or deferred illustrated-treatment element, and zero instances where a decorative element reduces the legibility of a mandated foreground element per §7f's precedence rule. A Site/Utility pictogram rendered as a single unstyled primitive rather than the §7f multi-primitive icon recipe for its element type is treated as a missing pictogram for this gate.

Door-symmetry gate: every generated door (room-to-corridor per §7e, room-to-room, corridor-facing, or Lobby-to-corridor) references two valid existing endpoints; no door may be generated against a non-existent room or corridor.

Room-to-Corridor Door Coverage gate: every room subject to §7e (i.e. every room other than the Site Context Strip and Bottom Utility Row site elements) carries exactly one door onto its adjacent corridor, drawn on the room-card edge that geometrically borders that corridor per §7e's row-position-to-edge mapping (top edge for the first Room Row of each 2-Room-Row group and for the trailing partial-group row, bottom edge for the second Room Row of each group); PASS requires zero rooms without such a door, zero rooms with more than one door onto the same corridor band, and zero rooms whose door is drawn on an edge that borders a neighbouring Room Row rather than a corridor.

Corridor Sequencing gate: Corridor 1 sits immediately below the Site Context Strip and before Room Row 1; every subsequent corridor (Corridor 2, 3, … K) follows every 2 further Room Rows with no gaps, duplicates, or out-of-order numbers; K equals ceil(number_of_room_rows / 2) per §7d. PASS requires the generated corridor sequence to match this computation exactly for the run’s actual room-row count.

Row Occupancy gate: confirm no Room Row generated by §7d exceeds the fixed maximum of 10 rooms, and that each row-wrap point was triggered by whichever of the two §7d limits (usable row width or the 10-room cap) was reached first; PASS requires zero rows exceeding 10 rooms and zero premature wraps where neither limit had yet been reached.

Equipment Detail Block Completeness gate: every Equipment-Matrix-linked item for a room appears as its own line (Equipment Model Number, Equipment Name, Equipment Dimensions) in that room’s File 2 Equipment Detail Block (§13a); PASS requires zero omitted items and zero use of a truncation, ellipsis, or “+N more” shorthand anywhere in the Equipment Detail Block.

Corridor-reachability gate: report the count of rooms relying on the §7c room-to-room fallback (i.e. rooms not covered by the §7d/§7e row-and-corridor grid, if any) and confirm each is listed in Appendix B for reviewer sign-off.

Vehicle-route gate: confirm the §7b inbound and outbound routes (where generated) each terminate at a room actually tagged Material Reception / Finished Goods, never at a hardcoded Room_ID.

Route/Boundary Overlap gate: for all three line elements governed by the never-cross-a-room rule – the §7b inbound route, the §7b outbound route, and the §8b site boundary line – run a geometric intersection test between every line segment and every room card’s, Site Context Strip box’s, and Bottom Utility Row box’s bounding rectangle. PASS requires zero intersections for all three lines; this is a coordinate-level check of the rendered output, not a visual pass. Any intersection found means the affected line must be rerouted along the outer margin per §7b/§8b before release, never shipped with the overlap present.

Equipment Register consistency gate: every Source_Record_ID appearing in the Equipment Register (§13b) also appears in Appendix E for the same Room_ID, and vice versa; the two registers must never diverge.

Site & Circulation Register consistency gate: the §8c Site & Circulation Register’s top row, middle row and bottom row match the §8b Site Context Strip, §7d corridor sequence, and §8b Bottom Utility Row respectively, element-for-element, for the same run; any mismatch is a defect in the register’s generation, never resolved by editing the register directly.

Corridor and Other Details Register consistency gate: every Position/Box Name row in the §8d Corridor and Other Details Register matches the corresponding element in the §8b Site Context Strip, the §7d corridor sequence, or the §8b Bottom Utility Row, element-for- element, for the same run; the total row count equals the §8b top-row element count plus K (per §7d) plus the §8b bottom-row element count exactly. Any mismatch is a defect in the register’s generation, never resolved by editing the register directly.

## 21. ASSUMPTIONS

If any information is unavailable, generate engineering assumptions; never hide them. Clearly distinguish ASSUMED, DERIVED, CONFIRMED, and CONFLICT, for cases where two input records disagree and cannot both be honoured; a CONFLICT-tagged item halts release of only the affected room, and is never silently resolved by picking one source over the other without recording the conflict.

The §7c door-opening symbol is a generic schematic adjacency convention, not a validated door schedule. This must be stated in the Legend (§18c) and here; any room relying on the room-to-room fallback rather than a direct corridor-door is listed by Room_ID in Appendix B, not silently accepted as final.

Pressure Regime values are sourced exclusively from the HVAC/AHU Register (§25a) – never inferred from Zone Class, never guessed. A room with no register entry is flagged per the Pressure-regime completeness gate (§20) and listed in Appendix B, not defaulted to Ambient/N/A.

## 22. APPENDIX

File 1 shall close with the following appendices, in order:

Appendix A – Assumptions

Appendix B – Open Items

Appendix C – Validation Summary

Appendix D – Layout Improvements (every improvement made over any source layout supplied in the input, listed explicitly)

Appendix E – Source Traceability Register: one row per Room_ID, listing every Source_Record_ID it carries, its originating drug/product, and its confidence tag (§21). This is what makes every Quality Gate in §20 auditable after the fact, at any drug count.

## 23. EXECUTION EFFICIENCY

Parse the input once; build a single canonical Facility Data Model; generate both output files, all diagrams, registers and appendices from that model; avoid duplicate calculations; use modular rule sets instead of product-specific logic; separate extraction, normalization, layout generation, validation and reporting into independent stages; allow future extension by configuration rather than code changes.

## 24. DETERMINISTIC REPRODUCIBILITY CONTRACT

Requirement: for a given input file with unchanged content, every run of this script – regardless of when it is run, in which session, or how many times – must produce a Facility Data Model, and therefore both output files, identical in every data value, every derived value, every room/equipment/utility list, every ordering, and every diagram coordinate. Container-level metadata that Word or the diagram file format writes automatically (zip timestamps, XML whitespace) is exempt; all reader-visible content is not.

Every ASSUMED numeric or stylistic value (the fixed room-dimension-range lookup table (used only as the ASSUMED fallback for rooms with no linked equipment, §13c), the Equipment Footprint multi-item packing formula, the Personnel Circulation Buffer allowance, the fixed maximum Room-Dimension inflation multiple of 1.15x used to cap oversizing beyond the calculated optimum area (§13c), and the Process-Specific Additional Buffer keyword-pattern lookup table (all three used to DERIVE equipment-driven Room Dimensions, §13c), the fixed units-per-metre room-card scale constant used to size every room card to its actual §13c Room Dimensions (increased once, globally, so every card’s full text content remains legible), equipment footprint dimensions, site coverage ratio, minimum card size, the fixed maximum Room Row occupancy of 10 rooms (§7d), the fixed Equipment Detail Block per-line height used to grow room-card height for an unbounded equipment list (§13a), the fixed 30-character Equipment Model/Name shortening limit used in the Equipment Detail Block (§13a), Equipment Watermark opacity, the Equipment Watermark's fixed maximum footprint percentage of card size (§13a), Equipment Watermark repeat count, decorative Site/Utility pictogram selection, the multi-primitive vector icon geometry recipes for Site/Utility pictograms and Equipment Watermark categories (§7f, §13a) and their fixed primitive proportions, room-card corner radius, drop-shadow offset, Equipment Watermark icon-colour assignment, Material/Personnel Flow Overlay routing tie-break and parallel-offset spacing (including the small fixed gap between parallel traces, §7g), exterior shutter glyph dimensions, sheet background paper tone, title banner fill and typography, corridor-band fill/border/label style, and the single unified bold-brown-dotted vehicle-route colour) is read from a single fixed, versioned lookup table or formula defined once in this script – never from open-ended “reasonable judgement,” which can legitimately differ between two runs.

Every list in every output (Room Register, Equipment Register, Utility Register, HVAC/AHU Register) is sorted by an explicit, stated key before rendering – by Room_ID for the Room Register and diagrams, by Room_ID then Source_Record_ID for the Equipment Register and Appendix E. File-read order, hash-map iteration order, or “as-extracted” order must never reach an output.

The §7g Material Flow trace is ordered by ascending Process Sequence Number and the Personnel Flow trace by ascending Grade-boundary sequence, never by file-read or extraction order.

§7a’s placement algorithm is deterministic by construction (Phase 1 grid-packing, Phase 2 capped local refinement with a fixed tie-break rule); the optional seeded Phase 2b, if ever enabled, derives its seed from a hash of the canonical input, never from wall-clock time or run order.

No current date, run timestamp, run ID, random seed, or session identifier may appear inside any compared content (room blocks, registers, section text). A single optional generation-date note, if included, sits outside the compared content (e.g. a footer the Determinism gate ignores) and never substitutes for the document’s own version number.

Determinism gate: after producing the canonical Facility Data Model and rendering both deliverables, recompute the model a second time against the same input and diff it field by field, including every diagram coordinate. PASS requires zero differences.

Determinism is a same-input-same-output guarantee, not a promise that outputs never change across different projects: a genuinely edited input (even one changed cell) is expected to, and may, change the output, and this is not a determinism violation.

## 25. INPUT SCHEMA AND MULTI-DRUG SCALING RULES

### 25a. Minimum Input Schema

For “no hardcoding” and “2 to 200 drugs” to be mechanically true, the Equipment Matrix (or equivalent per-drug input) must expose, at minimum, the following normalized fields – by whatever column names the source uses, mapped once at ingestion: Drug/Product identifier; Process Sequence Number; Manufacturing Stage; Manufacturing Operation; Equipment Category; Equipment Name; Equipment Model Number; Equipment Function; Number of Equipment Required; Cleanroom Grade / HVAC Classification; Differential Pressure Requirement; Utility Requirements; and, where available, Room requirement (existing room reference or new-room request) and Adjacency preferences (mandatory/preferred/prohibited). A facility-level input (one per project, not per drug) supplies: Building count and identity; Site/plot data if available; any explicit adjacency, segregation, or campus constraints; a Material-Reception role tag and a Finished-Goods role tag identifying which room(s) the Vehicle Access Route Engine (§7b) should connect to the Truck Entry and Dispatch Court site elements.

Where the Equipment Matrix is the only input supplied (no separate site/plot document), File 2’s Site Context Strip and Bottom Utility Row are generated only from whatever role tags and facility-level fields the matrix itself carries; elements with no basis in the input are omitted and the omission is recorded in Appendix B rather than invented.

### 25b. Scaling Rules (2 to 200+ drugs)

Parse each per-drug input exactly once; merge into the single canonical Facility Data Model – total parsing cost is O(D x R) where D = drug count and R = average rows per drug, i.e. linear in input size, never re-parsed per output format.

Apply the §12 Shared Room Engine before layout begins, so room count entering §7a is the deduplicated count, not D x (rooms per drug).

Overlap verification (§19) uses a spatial-grid or interval-tree index, O(R log R) for R total rooms, never a pairwise O(R squared) comparison.

Room-type templates (identical process step + cleanliness grade + equipment category, differing only by which drug’s Source_Record_ID is attached) are deduplicated into one physical room definition with a multi-drug Source_Record_ID list, wherever the §12 sharing criteria allow it.

Incremental regeneration: when only one drug’s input changes, recompute only the rooms/zones that drug touches (identified via its Source_Record_IDs in Appendix E) plus any Phase-2 refinement pass that could be affected by the changed room’s neighbours – do not rebuild the entire canonical model or re-run Phase 1 packing for unaffected buildings/zones.

Report actual D (drug count), R (room count) and sheet count achieved for the specific run as part of the Scale/Performance gate (§20), so scalability is a verified fact per run rather than an assumed property of the script.
