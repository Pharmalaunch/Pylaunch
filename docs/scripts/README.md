# Instruction scripts

The specifications this tool implements. Every `§`-reference in `src/` points
into one of these documents — `matrix/build.py` cites "Step 1 §3, §6, §10", and
`matrix/checks.py` implements Step 2 §10's thirteen assertions — so a reader who
cannot open them cannot check the code against what it claims to follow.

They were not committed until now, and the cost was concrete: Step 2 §10's
assertion table was unavailable while the gate set was being written, and the
work stopped until the document was found on the author's machine. A
specification that lives in one person's Downloads folder is a specification the
project does not have.

## The chain

`chain.py` runs six stages. Four follow a numbered script, the facility stage
follows two of three successive designs for the same job, and one is the gap
noted at the bottom.

| Stage | Script | Cited by | Read the |
|---|---|---|---|
| `matrix` | [Step 1 — equipment matrix](../../src/pharma_layout/instructions/scripts/step-1-equipment-matrix.md) | `matrix/build.py`, `archetype.py`, `attributes.py`, `operations.py` | the `.md` in the package |
| `combine` | [Step 2 — plant-level combined matrix](../../src/pharma_layout/instructions/scripts/step-2-plant-level-combined-matrix.md) | `matrix/combine.py`, `identity.py`, `plant.py`, `gmp_rules.py`, `summary.py`, `tabs.py`, `checks.py`, `assertions.py` | the `.md` in the package |
| `vendors` | [Step 3 — vendor listing](../../src/pharma_layout/instructions/scripts/step-3-vendor-listing.md) | `vendor/`, `tiers/vendorlist.py` — **not yet migrated to the plant-level spec** | the `.md` in the package |
| `generate` | [Step 5 — facility generator](../../src/pharma_layout/instructions/scripts/step-5-facility-generator.md) | `layout/`, `report/` still implement SPEC-v2 §7–§16; `programme.py` cites SPEC-v3 §17a–§17c | the `.md` in the package |
| `plan` | [Step 6 — planning package](../../src/pharma_layout/instructions/scripts/step-6-planning-package.md) | `plan/` — `orchestrator.py` and `documents/m01`–`m12`, one per §7 output | the `.md` in the package |
| `sop` | *not committed* — see below | `sop/`, which cites "Step 4 §1, §2, §3" | — |

The `generate` stage straddles two designs, which is worth knowing before
reading its code against either: the room and register work follows SPEC-v2,
and the area programme — a v3 addition — was pulled forward on its own. The
superseded first design, `facility-v1-room-driven-layout.docx`
([`../SPEC-v1.md`](../SPEC-v1.md)), is here for the lineage; several config
defaults still name its behaviour as the alternative to the current one. Step 5
supersedes both, and closing the gap is the migration the report measures.

**The facility stage is mid-migration, and the table says where it is.** The
`generate` column names Step 5 because that is the specification in force, but
the code still implements SPEC-v2 with SPEC-v3's §17a–§17c pulled forward.
`pharmalayout instructions report --slot step-5` gives the current distance
between the two, computed rather than remembered.

`facility-v1-room-driven-layout.docx` and
`facility-v2-room-and-equipment-registers.docx` stay here for the lineage;
`facility-v3` moved to [`superseded/`](superseded/) when Step 5 replaced it.
Their curated Markdown is `docs/SPEC-v*.md` rather than an extraction — which is
why those three were never re-extracted, and why `docs/SPEC-v3.md` survives:
`programme.py` still cites §17a–§17c against it.
[`../SPEC-evolution.md`](../SPEC-evolution.md) explains how v1 → v2 → v3 relate.

**The numbering is the author's, not the pipeline's, and they do not line up.**
Step 6 §2 calls the facility generator "the Step-5 Facility Generator", and
`sop/volume0.py` cites its own script as "Step 4". So the `generate` stage
implements what Step 6 calls Step 5, and the `sop` stage implements a Step 4
that runs last. Reading the stage column rather than the step number is the way
to avoid that trap.

**The SOP script is the one gap left.** `sop/` cites §-numbers throughout, and
`SOP Instructions.docx` in the author's Downloads matches its Parts I–IV — but
that document has no §0.8, which `volume0.py` cites, so it is probably an
earlier revision than the code was written against. It is left out rather than
committed as if confirmed; committing the wrong revision of a specification is
worse than committing none, because the next reader checks the code against it
and finds a disagreement that is not real.

## Superseded

[`superseded/`](superseded/) holds the Step 2 and Step 3 scripts dated
18 Aug 2026, which the 19 Aug pair replaced. They are kept rather than deleted
because the shipped code still implements them in part: the vendor join keys on
`Drug Name`, which is the *old* Step 3's key, and it keeps doing so until the
downstream re-key lands. Reading only the current script would leave that code
looking wrong rather than mid-migration.

It also holds the 19 Aug 2026 Step 3, which the 24 Aug revision replaced. That
one is kept for a different reason: it is the script every `§`-reference written
before 24 Aug was checked against, and the two disagree about where a column
sits. §15 grew from forty-two columns to forty-four — `Approx. Model price in
INR` and `Model Price Status` were inserted at 13 and 14, moving everything
after them — so a code comment citing "§15 column 35" means the *cost* column
under the 19 Aug script and the *envelope area* column under the 24 Aug one.
The superseded copy is what makes that difference checkable rather than a
puzzle.

## Two files per script, in two places

Each step script is committed twice.

- The **`.docx` is authoritative**, and stays here. It is what the author edits,
  and what a revision arrives as.
- The **`.md` is what is read**, and lives in the package, at
  [`src/pharma_layout/instructions/scripts/`](../../src/pharma_layout/instructions/scripts/).
  Git cannot diff a Word document and `grep` cannot search one, so the
  extraction is what makes a `§`-reference in the code followable, and what
  makes a revised specification arrive as a reviewable diff instead of an
  opaque blob.

**Why they are not side by side.** Only `src/pharma_layout` ships in the wheel,
and the running program needs the extraction: it falls back to the committed one
when nobody has bound a revision, so a fresh install can say which script it is
following rather than "unknown". Keeping a copy here as well would produce
exactly what this file warns about below — two versions of one document, free to
disagree.

`docs/SPEC-v1.md`, `-v2` and `-v3` are unaffected. They are *curated* Markdown
rather than extractor output, which is why they were never re-extracted.

The extractions are generated by
[`scripts/extract_script_docx.py`](../../scripts/extract_script_docx.py), now a
shim over `pharma_layout.instructions.extract`, and are not edited by hand. Its
output is deterministic, and
`tests/instructions/test_extract.py` re-extracts every committed `.docx` and
compares it byte-for-byte with the `.md` beside it.

## The library, at run time

The scripts are no longer only development artifacts. `pharmalayout
instructions` — and the **Instruction scripts** pane in the local app — bind a
revision to a stage, and then say what it costs:

```bash
pharmalayout instructions list                     # what governs each of the six stages
pharmalayout instructions bind --slot step-5 X.docx
pharmalayout instructions report --slot step-5     # what changed, covers, contradicts
pharmalayout instructions export --slot step-5     # promote a bind into this repository
```

A bind is local to the machine that made it. `export` is what puts it here, and
that separation is deliberate: the store is what a machine is running, and this
directory is what the code's `§`-references point into.

The report answers three questions. **Covered** and **uncited** come from
cross-referencing the document's clauses against every `spec_ref` on a gate, the
238 assumption-ledger entries, and the `§`-references in prose. **Stale** is the
one that matters: citations naming a clause the revision no longer has. That is
the §15 failure recorded above, caught automatically.

## When a script is revised

Replace the `.docx` with the new revision, re-extract, and commit both:

```bash
./.venv/bin/python scripts/extract_script_docx.py docs/scripts/step-2-plant-level-combined-matrix.docx src/pharma_layout/instructions/scripts/step-2-plant-level-combined-matrix.md
```

or, equivalently, `pharmalayout instructions extract SOURCE DEST`.

The `.md` diff is the specification change, and it is what a reviewer reads to
decide what the code now owes.
