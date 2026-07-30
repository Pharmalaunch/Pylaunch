"""What the double-click launchers run.

One module both platforms' launchers call, so the macOS ``.command`` and the
Windows ``.bat`` stay three lines each and cannot drift apart. It chooses where
drawings are saved and hands off to :func:`~pharma_layout.app.serve`.

Drawings go to the user's Documents folder rather than next to the program.
Somebody who was handed this and told to double-click it should be able to find
what came out without being told where the program lives.
"""

from __future__ import annotations

from pathlib import Path

from pharma_layout.app import serve

__all__ = ["output_dir"]

_FOLDER = "PharmaLayout"


def output_dir(home: Path | None = None) -> Path:
    """Where drawings are saved.

    ``Documents`` where the platform has one, the home directory where it does
    not. Not created here: the caller creates it, so a read-only home surfaces
    as one clear failure at start-up rather than as a puzzling one mid-run.
    """
    base = home or Path.home()
    documents = base / "Documents"
    return (documents if documents.is_dir() else base) / _FOLDER


def main() -> int:
    serve(output_dir())
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
