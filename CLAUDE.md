# pharma-layout — working conventions

Every plan in `docs/superpowers/plans/` cites this file as the authority for how
work is done here, and until now it did not exist: the rules lived in the
preamble of each plan and in `tests/test_static_guards.py`. This is that file,
reconstructed from both. Where the two disagree, **the test wins** — a rule a
machine checks is a rule, and a rule only a document states is a hope.

## What this is

A deterministic generator for pharmaceutical facility documents. Six Word
instruction scripts specify what it does; `docs/scripts/README.md` maps each to
the stage that answers to it, and `pharmalayout instructions report` says how far
the code currently is from any one of them.

**Read the stage, never the step number.** The author's numbering and the
pipeline's do not line up: the `generate` stage implements what the documents
call Step 5, and the `sop` stage implements a Step 4 that runs last.

## Non-negotiables

- **New source files stay under 500 lines.** This is a convention for new work,
  not an enforced rule — 23 files already exceed it (`app.py`, `render/sheet.py`,
  `cli.py`, `render/card.py`, `validate/gates/structure.py`, `render/legend.py`
  among them) and no test checks it. The consequence in practice: put new work in
  a new module rather than growing one of those.
- **TDD.** The failing test is written and *seen to fail* first.
- **Every assertion must be falsifiable.** A Phase C review found tests asserting
  a substring of an unconditional literal, and a critical defect had shipped
  green behind them. Assert model-specific figures and emitted objects, never
  generated prose.
- **Conventional commits, and never a `Co-Authored-By` trailer.** No commit in
  this repository's history carries one; the Bash tool's default template
  suggests one, and it is wrong here.
- **`ruff check src tests` and `mypy src` clean before every commit.** Do **not**
  run `ruff format`. `ruff check --fix` for import order is fine — but re-read
  what it rewrote before anchoring a later edit on that text.
- **Plans before execution.** Each phase gets its own document in
  `docs/superpowers/plans/`, written before it runs.

## Adding a config value

Five edits, and `tests/test_assumptions.py` fails without them:

1. `src/pharma_layout/config/packs/lut.schema.json` — type and description.
2. `src/pharma_layout/config/packs/lut-v2.0.json` — the value.
3. `src/pharma_layout/config/packs/assumptions.json` — a ledger entry matching
   the 238 siblings' format, including `review_status`.
4. `pharmalayout config docs --out docs/CONFIG.md`.
5. `pharmalayout config docs --assumptions --out docs/ASSUMPTIONS.md`.

Step 3 is skipped only for the subtrees `config/assumptions.py::_NOT_ASSUMPTIONS`
exempts — `meta.`, `output.`, `registers.` and the rest — which hold identity and
plumbing rather than engineering claims.

A value we **choose** needs a measurement in `spike/` as its `evidence`, as
`A-001` does for `layout.units_per_metre`. A value a script **states** cites the
script instead.

**Edit these files textually.** A JSON round-trip reformats floats — `0.10`
became `0.1` across the pack the first time this was done by parsing and
re-dumping.

## What the machine enforces

`tests/test_static_guards.py` checks these by AST, and the docstring on each says
why:

| Rule | The test |
|---|---|
| No wall-clock or randomness in a stage | `test_no_wallclock_or_randomness_in_stages` |
| No unordered collections in the model | `test_model_holds_no_unordered_collections` |
| Dataclasses in the model are frozen | `test_frozen_dataclasses_in_the_model` |
| No bare or broad `except` | `test_no_bare_or_broad_except` |
| No `str(x or "")` — `nan` is truthy, so it yields the literal `"nan"` | `test_no_str_or_empty_idiom` |
| No `config.get` with a default | `test_no_config_get_with_default` |
| No literal Room IDs in source | `test_no_literal_room_ids` |
| No module-level mutable state | `test_no_module_level_mutable_state` |
| Stage imports are forward-only | `test_stage_imports_are_forward_only` |
| No group imports another group's code | `test_no_group_imports_another_groups_code` |
| The shared kernel writes nothing | `test_the_shared_kernel_writes_nothing` |
| `pyplot` is never imported | `test_pyplot_is_not_imported` |
| The library never prints — only `cli.py`, `app.py` and `tools/` | `test_library_does_not_print` |
| Every raised error code is unique to one message | `test_every_raised_code_is_unique_to_one_message` |
| Every error prefix is documented in `errors.py` | `test_error_prefixes_are_documented` |
| A handler never re-acquires the session lock it runs under | `test_no_method_re_acquires_the_session_lock_it_runs_under` |

Named rather than numbered on purpose: adding `instructions` to `STAGE_ORDER`
moved every line in that file, and a table of line numbers would have been wrong
the same afternoon it was written.

The import order is `STAGE_ORDER` at the top of that file. A module may import
from itself or anything earlier, never later. That ordering is what keeps the
three artifact groups talking through files rather than imports, and it is why
`instructions` sits early: a stage may read its bound instruction, and no
instruction may reach into a stage.

## The library returns, the front end prints

`run_summary` is a list of lines, and `instructions.report` returns them too, so
the terminal and the local page describe one run — or one specification — the
same way without either owning the wording. New user-facing output follows that
shape.

## Running it

```bash
./.venv/bin/python -m pytest          # ~2,500 tests, about nine minutes
./.venv/bin/python -m ruff check src tests
./.venv/bin/python -m mypy src
```

The local app is `pharmalayout app`, or `.claude/launch.json`'s
`pharmalayout-app` on port 8787 writing to `out/preview`.
