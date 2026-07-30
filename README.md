# pharma-layout

Deterministic generator for conceptual pharmaceutical facility layout packages.

Reads an Equipment Matrix workbook and emits the two files the governing spec
mandates:

* **File 1** — a Word governing document: room, equipment, utility, HVAC/AHU,
  personnel-transition, circulation and shutter registers, a computed
  quality-gate summary, and appendices A–E.
* **File 2** — a floor-plan SVG: dimension-scaled room cards, corridor bands,
  doors, truck routes, material/personnel flow overlay and the mandated legend.

Both are generated from one canonical Facility Data Model, so they cannot
disagree on any value.

## What makes it different from writing the drawing by hand

**Reproducible.** The same input content produces byte-identical output, every
run. Re-saving the workbook does not change the result; editing a cell does.

**Auditable.** Every derived value carries the rule that produced it and the
source rows that fed it. `pharmalayout explain OUT R-17` prints the whole chain
from spreadsheet row to packed coordinate.

**Honest about assumptions.** The spec names values it never supplies. Each one
is registered in an assumption ledger with a rationale and a spec reference, and
Appendix A is generated from that ledger — so the document cannot understate
what was assumed.

**Actually validated.** All 31 quality gates are computed from the rendered
geometry. A gate result cannot exist without the evidence that produced it.

## Quick start

**Not a developer?** Double-click `Start PharmaLayout (Mac).command` or
`Start PharmaLayout (Windows).bat` and follow `START HERE.md`. It opens a page
in your browser: drop the spreadsheet on it, and the drawing appears. Nothing to
install, nothing leaves the machine.

Otherwise:

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
pharmalayout generate path/to/Equipment_Matrix.xlsx --out ./out
```

`pharmalayout app` opens the same local page from an existing checkout. It is a
front end only — every run goes through the same pipeline and prints the same
report, so a drawing made through the page is byte-identical to one made with
`generate`, and a test asserts it.

Inspect an input without generating anything:

```bash
pharmalayout inspect path/to/Equipment_Matrix.xlsx
```

## Documentation

* `docs/CONFIG.md` — generated reference for every configuration key
* `docs/ARCHITECTURE.md` — the six pipeline stages and their contracts
* `config/lut-v2.0.json` — the versioned lookup table

## Development

```bash
pytest                    # test suite
mypy src/pharma_layout    # strict type checking
ruff check . && black --check .
```
