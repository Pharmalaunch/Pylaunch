# Scale calibration (P-1)

Evidence for assumption-ledger entries **A-001** (`layout.units_per_metre`),
**A-002** (`layout.usable_row_width_units`) and **A-003** (`card.min_size_units`).

Reproduce with:

```bash
.venv/bin/python spike/scale_calibration.py ~/Downloads/_Equipment_Matrix.xlsx
```

## Why this had to be measured

The spec derives a room card's size from the room's real L × W through a fixed
units-per-metre constant, then requires that card to carry a four-line header
plus one line per equipment item with **no cap and no "+N more" shorthand**. It
names the constant as a lookup entry and never supplies a value.

Everything downstream depends on it. Too small and a card physically cannot hold
its own header; too large and the sheet is unusable. Roughly twenty-six days of
layout and render work sit on top of the number, so it was measured against the
real matrix before that work started rather than guessed.

## Input

`_Equipment_Matrix.xlsx`, sheet `Equipment Matrix`, 49 rows → **30 candidate
rooms**.

| | L × W | items | operation |
|---|---|---|---|
| smallest | 4.3 × 3.2 m | 1 | Prefiltration (Bioburden Reduction) |
| largest | 8.5 × 6.3 m | 2 | Quarantine Storage |

## Result

**The first guess was wrong by a factor of three.** The pack shipped with
`units_per_metre: 14`, chosen as a plausible-looking round number. At 14 the
narrowest card is 60 units wide and its topline needs 156 — the header does not
fit on roughly a third of the rooms in this facility.

Topline width required, by variant:

| units | variant |
|---:|---|
| 250 | icon + label, longest zone name |
| 170 | icon + label, shortest zone name |
| **156** | icon + label, zone name abbreviated ← binding case |
| 137 | icon only, shortest zone name |
| 124 | icon only, zone name abbreviated |

The binding case is the narrowest card *after* the degradation ladder has
already abbreviated the zone label. Sweeping against it:

| u/m | narrow card | fits | tallest card | widest | 6-card row |
|---:|---:|:-:|---:|---:|---:|
| 14 | 60 | no | 73 | 120 | 528 |
| 26 | 112 | no | 85 | 222 | 929 |
| 34 | 147 | no | 111 | 290 | 1197 |
| 36 | 155 | no | 118 | 307 | 1264 |
| **38** | **164** | **yes** | 124 | 324 | 1330 |
| 42 | 181 | yes | 131 | 359 | 1464 |
| 48 | 207 | yes | 157 | 410 | 1665 |

**Minimum viable: 38. Adopted: 42**, giving one step of headroom for a longer
room name or an extra badge without another global recalibration — which is what
the spec means by increasing the constant once, globally, rather than tuning it
per project.

## Values adopted

| Key | Value | Basis |
|---|---|---|
| `layout.units_per_metre` | **42** | Minimum viable 38, plus headroom |
| `layout.usable_row_width_units` | **1500** | A six-card row of median width is 1464 |
| `card.min_size_units` | **[180, 130]** | Just below the smallest real card (181 × 134), so the floor stays a rare safeguard rather than the prevailing determinant of card size, as the spec requires |

At 42 u/m card widths run 181 – 359 units (median 234) and heights 134 – 266
(median 173). A ten-card row would be 2448 units, so the ten-room cap and the
1500-unit width limit both bite in practice — which is the behaviour the Row
Occupancy gate checks for.

## A consequence worth recording

Choosing `icon_and_label` for the pressure-regime conflict costs about **32
units on every topline**, which raises the minimum viable scale from roughly 30
to 38 — a sheet about 27 % wider in each axis than the icon-only reading would
need.

That is a real cost of satisfying the pressure-completeness gate literally, and
it is reversible: setting `conformance.C1_pressure_on_card` to `icon_only`
permits `units_per_metre` around 34. The trade is a wider drawing against a gate
that reads the spec's own words. Recorded here so the choice can be revisited
with the number attached rather than re-argued from first principles.

## Caveats

Text widths use an average-advance approximation (0.52 × font size, 0.56 bold),
good to about 5 % for mixed-case Latin. That is adequate for choosing a scale;
P4 replaces it with a real font-metrics table, and the topline-overflow test
runs against that table, not this estimate.

The measurement uses one facility. A matrix with markedly smaller rooms — a
packaging-only or QC-only scope — would need re-running, which is why this
document is evidence for a ledger entry rather than a one-off note.
