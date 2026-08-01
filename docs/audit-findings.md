# Audit findings

Method, scope and confidence are stated before the findings, because a finding
is only worth what the evidence behind it is worth.

**Status: every finding below is fixed.** Each one's reproduction now lives in
the suite proper — `tests/test_audit_regressions.py`, and for the config
findings `tests/test_config_coverage.py` — restated as behaviour rather than as
a scan of the source. `tests/audit/`, where they failed on purpose, is gone.

```bash
pytest -q                       # 768 passed
```

## How these were produced

Static analysis was used only to generate candidates, never to conclude. It was
wrong four times out of four during this audit:

| Technique | Said | Why it was wrong |
|---|---|---|
| Dead-key scan, regex | 181 unreached | missed f-string keys |
| …with f-strings handled | 155 | missed single-quoted keys |
| …AST-based | 151 | keys passed as *parameters* are invisible statically |
| Ghost error codes | 5 never raised | `E-DRV-002`/`E-DRV-003` both fire at runtime |

The answer came from **runtime instrumentation** — wrapping the config getters
and the error constructor, then running the whole suite plus 30 pipeline runs
over 5 real and 7 synthetic workbooks. True figure: **30** unreached keys, not
151. Static analysis over-reported by 5×.

That instrumentation is now permanent: `tests/conftest.py` records every config
path the code asks for, and `tests/test_config_coverage.py` fails if a declared
setting is never read and not on the reserved list.

## Findings

### A-1 · Schedule column headings are drawn unmeasured — **High** · fixed

**Claim.** Commit `34f2272`, "every column wraps, not just the equipment name",
and `G23_SCHEDULE_CONTAINMENT` written to close the class.

**Reality.** Every *cell* was wrapped. The *headings* were not. In
`render/schedule.py`, `width` was used only to advance the pen:

```python
for (_, title, _), width in zip(self.keys, widths, strict=True):
    canvas.text("SCHEDULE_HEADING", ..., title, ...)   # title never fitted to width
    x = x + width
```

**Reproduction.** A schema-valid setting produced a broken sheet:

```
--set layout.max_rooms_per_row=2
# [FAIL] G23_SCHEDULE_CONTAINMENT — collisions: 2
#   'L X W' overruns 'PRODUCT' by 6.2
```

**Grade.** Proven by execution.

**Fixed.** The title is truncated to `width - 2 * _CELL_PAD`, exactly as
`_cells_of` already did for cells — truncated rather than wrapped, because the
header band is one line deep by construction. Held by
`TestA1ScheduleHeadings`, which paints the schedule at four box widths down to
420 units and asserts no heading leaves its box or runs into its neighbour.

---

### A-2 · The pack configures three gates that do not exist — **Medium** · fixed

`gates.G10_DIAGRAM_READABILITY`, `gates.G14_PRESSURE_COMPLETENESS` and
`gates.G24_CORRIDOR_REACHABILITY` carried `severity` settings. None was
registered. Conversely **18 of the 19 real gates had no config entry at all** —
only `G13` did.

So an operator opening the pack to downgrade a gate found a `gates` block
containing three phantoms and none of the gates they actually had. Note
`G24_CORRIDOR_REACHABILITY` vs the real `G24_ROW_OCCUPANCY`: the id was reused.

**Grade.** Proven by execution.

**Fixed.** The three are deleted, and
`test_config_coverage.py::test_every_configured_gate_is_registered` asserts
`configured ⊆ registered`.

---

### A-3 · Settings declared and never read — **Medium** · fixed

30 of 519 config leaves were never requested across the entire suite plus 30
real runs. 17 were File 1's registers — legitimately dormant. The other 13 sat
on live paths:

| Key | Reality | Resolution |
|---|---|---|
| `format.ellipsis` | `truncate`/`shorten` hardcoded `"…"`; no caller passed the configured value | wired up |
| `ingest.sheet_pick.min_required_hits` = 8 | never compared to; any sheet with ≥1 required field was accepted | enforced |
| `ingest.sheet_pick.strategy` | never read or validated | validated, `E-ING-007` |
| `format.thousands_separator` | `DimFormatter` honoured `decimal_separator` and ignored this | wired up |
| `format.locale`, `format.area_places`, `operation_synonyms.report_to` | never read | reserved: File 1 |
| `meta.extends` | pack inheritance, never implemented | removed |
| `project.show_generation_date` | never read; enabling it would fight the determinism contract | removed |
| `sheets.filename_template` | every sheet is a page of one file, so there is no per-sheet name | removed |
| `overrides.by_derivation_key`, `overrides.by_zone` | a schema'd, documented, **unimplemented** feature — `derive/rooms.py` told the reader to write in it | removed, docstring corrected |

`min_required_hits` had a visible consequence: a non-matrix workbook was
reported as `E-ING-003 Sheet 'Drugs' is missing 10 required field(s)` —
pointing at a sheet — where the declared quorum gives `E-ING-002`, "no
worksheet resembles a matrix".

**Grade.** Proven by execution (runtime instrumentation).

**Fixed.** Four keys removed, three wired up, the rest reserved with a stated
reason in `RESERVED`. The guard is now permanent and runs both directions: a
declared key that nothing reads fails, and a key reserved as dormant that turns
out to be read also fails.

---

### A-4 · The calibration numbers cannot be checked by anyone — **High** · fixed

20+ numeric claims across 10 files cited "the calibration matrix": *"about a
sixth of the sheet"*, *"49 legal swaps, 0 change it"*, *"eighty-two lines"*,
*"1096 against 178"*, *"230 units apart"*.

**No workbook was tracked.** `tests/fixtures`, `tests/golden` and
`tests/reference` were all empty directories. The file those numbers were
measured against was not in the repository and is no longer on this machine.

**Grade.** Proven by execution.

**Fixed**, in three parts:

1. `tests/fixtures/calibration.xlsx` is tracked — 25 aseptic operations × 2
   products → 36 rooms, 7 rows, 4 corridors, 25 shared — and rebuildable from
   `tests/fixtures/build_calibration.py`.
2. The live claims are re-derived against it and corrected:

   | Claim | Was | Now |
   |---|---|---|
   | scaled height wastes | "about a sixth" (16.7%) | cards fill **82.3%** of their row bands |
   | legal swaps offered | 49 | **37**, and still **0** change the term |
   | Phase 2 applies | "none" | **one** swap, 9,657 → 9,435 units of travel |
   | open items on the fixture | nine | **six** |

3. The live numbers are pinned by `TestA4CalibrationNumbersAreStillTrue`, and
   the sentences that quote them are themselves asserted by
   `TestTheProseMatchesTheMeasurement`, which reads the docstrings and compares
   the figures to a live run. Pinning a number in a test while repeating it in
   prose is two copies of one fact, and only one of them can fail. The remaining figures describe *past* states that justified a fix;
   they now say "the workbook this was calibrated against" rather than naming a
   fixture a reader would try, and fail, to reproduce them from.

---

### A-5 · 9.1% of the suite skipped silently on any other machine — **High** · fixed

**65 of 713 tests** required `~/Downloads/_Equipment_Matrix.xlsx` — untracked,
outside the repository, in a user's Downloads folder.

```
648 passed, 65 skipped
tests/test_layout.py    10 skip sites (the geometry sweep, the scale tests)
tests/test_facility.py   3
tests/test_pipeline.py   1
```

Demonstrated live: the same commit reported **654 passed** earlier and **648
passed, 65 skipped** later, purely because that file disappeared. Nothing
failed. Nothing warned. This compounded A-4 — the tests that would re-derive
the calibration claims were the ones that did not run.

**Grade.** Proven by execution.

**Fixed.** The `real` fixture points at the tracked workbook and **asserts**
rather than skips. 713 passed, 0 skipped, on any machine.

---

### A-6 · The app mutates shared session state outside its lock — **Low** · fixed

`ThreadingHTTPServer` serves concurrently. `_run` held `session.lock`;
`_prepare` and `_choose` did not, and both read-modify-write `uploads`,
`options` and `sheets`. Two tabs, or an impatient double-click, reach it.

**Grade.** Proven by construction — no race was *observed*, hence Low.

**Fixed.** Both mutations moved inside `with self.session.lock:`.
`TestA5SessionStateRaces` drives eight concurrent uploads through real sockets
and asserts every one is answered with a distinct token. A race is not
deterministically reproducible, so that test asserts the property rather than
claiming to fail on the old code.

---

### A-7 · A verification the source claimed but never had — closed by this audit

`layout/spatial.py` stated:

> The brute-force pairwise scan is kept as the oracle the index is tested
> against… an index and a reference implementation that agree on a thousand
> random rectangle sets is a stronger claim than either alone.

**No oracle existed** — not in the tests, not in the module. The sentence
described a practice, not a test.

It has now been written (`tests/property/test_spatial_properties.py`). **The
claim was true**: the kd-tree index and brute force agree on 400 generated
rectangle sets, including the degenerate and duplicated cases. Accurate, but
unverified for the whole life of the file.

## Found while fixing

Seven more, each fixed where it was found. The last two arrived after the audit
was committed, on a routine re-run — which is itself the finding under
*A suite that was a lottery* below.

- **A malformed `.xlsx` escaped as a bare traceback.** `zipfile.BadZipFile` is
  not an `OSError` or a `ValueError`, so a truncated, empty or renamed file
  went straight through `_load_frames` with no code and no remediation. Found
  by the generated fuzz suite on its first run. Now `E-ING-002`, naming the
  cause, alongside `InvalidFileException` and a corrupt-XML `ParseError`.
- **A sharing rationale that misstated the input.** Where one product declared
  a compatibility and the other declared nothing, the register row read "Both
  products declare sharing permitted". It now names who declared, and says so
  when the other product stated nothing.
- **`pairs_evaluated` was floored at 1**, so a room with a single product
  reported one pair evaluated when there was no pair to evaluate.
- **The Phase-2 tie-break did not match its own contract.** The module
  documents ascending Room_ID; the code took the first candidate in loop order,
  which is *position* order — the same thing only until the first swap has been
  applied. Now explicit.
- **`docs/CONFIG.md` claimed to be generated and was not.** Seven whole
  sections added since it was last written (`schedule`, `legend`, `zone_runs`,
  `numbering`, `palette`, `dispatch`, `change_rooms`) were missing, and it
  still documented three deleted keys. Regenerated, and
  `test_the_committed_reference_is_current` now fails when it drifts.
- **`truncate` returned an ellipsis wider than the box it was fitting.** When
  the limit is narrower than the mark itself, nothing fits — and the method
  returned the mark anyway. At size 5 into a 1-unit limit that draws 5 units,
  wider than the 2.78-unit text it replaced: the exact overflow A-1 was about,
  in the method the A-1 fix calls. It now returns nothing, which is honest and
  fits. **The property test had been written around it** — the assertion
  carried `if out != "…"` and a docstring calling the case "stated behaviour" —
  so the carve-out is gone and the counterexample is pinned as its own test.
- **A cell of 1.8e308 escaped the reader as a bare `OverflowError`.** Written as
  the largest finite float, it reads back as infinity and the converter raises
  while deciding whether it is a whole number. `OverflowError` is an
  `ArithmeticError`, so the `ValueError` clause two lines above never saw it.
  Same shape as the `BadZipFile` defect, found by the same fuzz test on a later
  seed; now `E-ING-002` with a remediation naming what to look for.

### A suite that was a lottery

Both of the above appeared on a re-run of a suite that had passed. Hypothesis
draws different examples every run unless told not to, so this project — whose
entire contract is that a run is reproducible — had a test suite that was not.
A random red is indistinguishable from a broken checkout to anyone who receives
this repository.

The seed is now fixed (`settings.register_profile("pharmalayout",
derandomize=True)` in `tests/conftest.py`), so a green run stays green and a
reported failure reproduces on the machine it came from. Both defects above are
pinned as ordinary example-based tests, checked on every run whatever
hypothesis explores. Before locking it, six random seeds were run clean, and
the pure-function properties were run at 2,000 examples each — also clean.
Hunting is still one flag away: `pytest --hypothesis-profile=hunt`.

The honest cost: fixed exploration finds no new bugs on later runs. That is the
right trade for a deliverable and the wrong one for a laboratory, so both modes
exist and the default is the reproducible one.

## What was checked and found sound

Not everything examined was broken. Recorded so the negatives are as visible as
the positives:

- **Geometry** — 13 properties over generated rectangles: overlap symmetry,
  union commutativity and associativity, inset non-inversion, polyline bounds
  containment. All hold.
- **Text measurement** — 12 properties: monospace advance exactly
  proportional, additivity over concatenation, letter-spacing charged per *gap*
  not per glyph, `wrap` never loses or reorders a word. All hold, in both
  faces. The thirteenth — `truncate` never exceeds its limit — did **not**
  hold; see *Found while fixing*. It holds now, without a carve-out.
- **Determinism core** — 7 properties: `canonical_json` invariant under mapping
  insertion order, digests follow the bytes, `Decimal` survives the round trip.
  All hold.
- **Spatial index** — agrees with brute force on 400 generated sets.
- **Every declared limit, at its boundary** — `max_rows`, `max_cell_chars`,
  `blank_run_terminator`, `max_rooms`, `max_equipment_items_per_room`,
  `max_sheets`, `max_svg_bytes`. All five `LimitExceeded` sites compare with
  `>`, so the stated limit is the largest legal value in every case. **No
  off-by-one found.**
- **Cross-process byte identity** — the artifacts are identical across
  `PYTHONHASHSEED` 0 / 12345 / random, `TZ` UTC and Pacific/Kiritimati, `LC_ALL`
  C and en_US.UTF-8, two working directories, and repeat runs.
- **Ingest robustness** — generated hostile workbooks (RTL text, zero-width
  marks, formula injection, 8,500-character cells, embedded newlines, NaN and
  infinity, booleans where text was meant, a header below a title block, a
  phantom blank extent) plus 11 real non-matrix workbooks. Every one either
  read cleanly or refused with a coded error and a remediation.
- **No schema-valid configuration reaches a blocking gate.** Probed across
  `max_rooms_per_row`, `units_per_metre`, `min_size_units`, `schedule.columns`,
  `legend.enabled` and both sharing policies on two inputs, after A-1 was
  fixed. This is the good result; it also means the exit-3 contract has to be
  tested with the failure injected at the gate, which is what `tests/test_cli.py`
  now does.
- **Pipeline** — 30 runs across 5 real and 7 synthetic workbooks, two sharing
  policies, 14 to 270 rooms. Zero unexpected refusals, zero blocking failures.

Coverage moved 93% → **95%**; `cli.py` 59% → **94%**; `spatial.py` → **100%**.

## Still not covered

Stated plainly, because an audit that implies completeness it does not have is
the failure it exists to prevent.

- **The line-by-line logic review is partial.** `derive/sharing` and
  `layout/refine` were read closely and produced the findings above.
  `derive/rooms`, `normalize/grades`, `derive/dimensions`, `layout/rows`,
  `layout/grid`, `layout/flows`, `layout/routes` and `derive/support` were not
  read line by line. No claim is made about them beyond what the property,
  boundary and gate tests cover.
- **The 4,000-room ceiling has never been exercised** with real rooms. It is
  tested at its boundary by lowering the limit, not by deriving 4,000 rooms.
  Largest real run here: 270.
- **Flow overlay routes every inter-row leg via the right margin**, measured
  earlier at ~16% of drawn line length. The input that produced that figure is
  gone; not re-measured.
