"""What the frozen executable starts.

A file of its own rather than freezing ``pharma_layout/launch.py`` directly.
PyInstaller runs its entry script as ``__main__``, and a module that is also
importable would then exist twice under two names -- once as ``__main__`` and
once as ``pharma_layout.launch`` -- each with its own copy of anything it holds.
Nothing here holds state today, and this is one line rather than a rule someone
has to remember not to break.

It calls the same :func:`~pharma_layout.launch.main` the double-click launchers
call, so the executable and the scripts start the same program in the same
place: the page, saving to Documents/PharmaLayout.
"""

from __future__ import annotations

import multiprocessing

from pharma_layout.launch import main

if __name__ == "__main__":
    # Required before anything else on Windows. A frozen program that spawns a
    # process re-executes the bundle, which without this re-runs the whole
    # start-up and opens a second server on a second port -- forever, until the
    # machine runs out of them. Nothing here spawns one today; a dependency
    # that does would find the guard already in place.
    multiprocessing.freeze_support()
    raise SystemExit(main())
