# Step 5 — §8b: the room set, before anything sizes it

Conventions: [CLAUDE.md](../../../CLAUDE.md). Read the stage, never the step number.

Written after a reference floor plan for the *same input* was supplied and
compared feature-by-feature. That comparison put us at 49% of what the reference
carries, and then said something more useful than the percentage: we generate
the wrong number of rooms, so the sizing engine queued behind this would have
sized a facility that does not exist.

## The finding

`derive/rooms.py` states its own grouping key:

> Group every row across every product by its **derivation key** — the
> normalised Manufacturing Operation plus the normalised Cleanroom Grade text.

One room per operation *sentence*. §8b asks for something else:

> Two or more operations may share a physical room only when their operation and
> equipment function, Room Background Classification, containment and
> segregation requirements, cleaning strategy, material-transfer needs and
> process compatibility allow sharing.                                    — §8b

Function is the criterion. We use the sentence, so four rows that are all stopper
and seal washing become four rooms:

    Stopper washing, siliconisation and moist-heat sterilisation
    Stopper washing and moist-heat sterilisation
    Lyophilisation stopper washing, siliconisation and moist-heat sterilisation
    Aluminium seal washing and moist-heat sterilisation

The reference puts washing and depyrogenation in one room and says so in the
name — `R-009  Continuous dry-heat depyrogenating tunnel wi + Automatic stopper
washe`. It carries two `Filling` rooms, two `Sampling`, two `Sealing`: grouped by
function and split by grade, never by sentence.

### The counts, on the same 65 source rows

| | Reference | Ours |
|---|---|---|
| Process rooms | ~16 | **53** |
| Support rooms | 14 | 13 |
| Transitions | 15 | 4, folded in as ordinary rooms |
| **Total spaces** | **45** | **66** |

## The input already states the answer

This is the part that decides the approach. A synonym taxonomy mapping
operations onto functions would be an **invented element** under §1d, and it
would need a maintained table that the next matrix breaks. It is not needed. The
matrix carries a `stage` column, already ingested, already on `SourceRecord`,
and used today for everything except the thing it is for.

Measured over the tracked matrix, option 1, 65 rows:

| Grouping key | Process rooms |
|---|---|
| operation + grade text — **today** | **53** |
| full stage + grade text | 34 |
| bare stage + grade text | **24** |
| bare stage alone | 14 |
| `room_ref` | unusable — blank on all 65 rows |
| *reference* | *~16* |

"Bare stage" is the stage with its stream prefix removed: the column carries
`Diluent - Packaging` and `Kit Assembly - Packaging` beside `Packaging`, and the
reference names the bare function. The stream is not lost by this — §8b requires
that a shared room "may participate at different positions in different
process-flow graphs" with "every served stream retained as a separate node and
edge set", which is a property of the flow graph, not of the room identity.

**The stage field is authoritative and not a guess.** `Sterile Powder Handling`
is a stage value in the matrix and is reference room `R-004`. `Lyophilisation`,
`Compounding`, `Dispensing`, `Sealing`, `Inspection`, `Packaging`,
`Component Preparation` are all both.

## Slices

### F1 — group on the stated function

Change the derivation key from operation text to bare stage, keeping grade text
as the splitter. 53 process rooms become 24.

The room *name* has to change with it, and this is not cosmetic: today the name
is "the operation text of the lowest-sequence constituent row, reproduced
verbatim", which was defensible when a room held one operation and is a
falsehood when it holds six. The reference names the function and appends merged
members with `+`. A merged room named after one of its members claims the others
are not there.

Acceptance: 24 process rooms on the tracked matrix; every source row still
reaches exactly one room; no row silently dropped; the stream set on each room
is the union of its members'.

### F2 — grade text against resolved class

24 against the reference's ~16. The residue is grade *text* splitting rooms that
resolve to one class:

    Component Preparation   Grade A (tunnel cooling zone ...     2 rows
    Component Preparation   Grade A (tunnel cooling zone ...     1 row
    Filling                 Grade C with local unidirect ...     1 row
    Filling                 Grade C with local unidirect ...     1 row

`derive/rooms.py` defends the text key explicitly — `Grade C/D (support area)`
and `Grade C/D (infeed) cascading to Grade A (discharge)` "resolve to different
classes and must not merge, which a class-keyed grouping would achieve only by
accident". **That claim is testable and has not been tested.** If those two
strings resolve to different classes, a class-keyed grouping separates them *on
purpose* rather than by accident, and the stated reason for the text key does not
hold. Measure before changing it, and if the claim survives, normalise the text
rather than replacing the key.

### F3 — transitions as their own records

15 in the reference against our 4 change rooms. §8d requires one transition per
grade step, separate material airlocks, wash spaces, through-wall transfer
elements, and a separate egress chain for the two most stringent grades. §8e-1
sizes them by their own rule and forbids 2B from giving them a neighbour's
dimension. Its own slice, after F1: transitions sized by the generic engine would
have to be redone.

### F4 — §8e, which is what this was all for

Unchanged from its own plan, and now operating on a room set worth sizing.

## Risks

1. **Every room id moves.** Numbering is assigned after change rooms and support
   rooms are inserted; changing the room set renumbers everything downstream —
   the register, the drawing, File 4, every fixture that names a room.
2. **The test diff is wide and shallow**, and every assertion naming `R-nn` is
   suspect. Assert counts, coverage and identities; never a specific number.
3. **F1 without F2 lands at 24, not 16**, and that is a legitimate stopping
   point rather than a failure — 24 is a facility with rooms per function and
   per grade text. Say which figure is being claimed.
4. **Do not let the reference become the specification.** It is one generated
   output of the same script and may itself be wrong. Where it and §8b disagree,
   the script wins and the disagreement gets recorded.
