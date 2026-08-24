"""The governing instruction scripts, as artifacts this package can read.

Six Word documents specify what the pipeline does, and every `§`-reference in
`src/` points into one of them. Until now they lived only in `docs/scripts/`,
were extracted by a script nothing imported, and left no trace in anything a run
produced -- so the tool that implements six specifications could not say which
revision of any of them it implemented.

This package makes a revision a first-class object: extracted deterministically,
stored by content, diffed against the one it replaces, checked against itself,
and cross-referenced against the `spec_ref` citations the code already carries.

**Nothing here imports a stage.** The one place instruction text is consumed at
run time -- Step 3's vendor prompt -- reaches in through
:mod:`~pharma_layout.instructions.bindings`, which takes the default as an
argument rather than importing the module that owns it.
"""

from __future__ import annotations
