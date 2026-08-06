"""The twelve document modules, one per output (Step 6 §4a).

Each exposes one function -- ``build(plan, out_dir) -> Path`` -- that assembles
its own document, writes it and stops. A module reads only the canonical model
and never another module's file, which is what makes any one of them
re-runnable on its own and what keeps the twelve consistent: they agree because
they read one model, not because they were written to agree.
"""

from __future__ import annotations
