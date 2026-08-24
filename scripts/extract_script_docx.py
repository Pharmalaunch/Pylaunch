#!/usr/bin/env python
"""Extract a governing instruction script from .docx to Markdown.

The extraction itself now lives in
:mod:`pharma_layout.instructions.extract`, because the running program performs
it on documents somebody has just uploaded and not only on files already sat in
`docs/`. This stays as the command `docs/scripts/README.md` documents, so a
revision arriving the old way is handled the old way.

Output is deterministic: the same input produces the same bytes, and re-running
it after a script is revised gives a diff of what changed in the specification.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pharma_layout.instructions.extract import to_markdown


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="the .docx to extract")
    parser.add_argument("destination", type=Path, help="the .md to write")
    parser.add_argument(
        "--source-name",
        default=None,
        help="the name to record in the provenance header, if it differs from the file's",
    )
    args = parser.parse_args()
    modified = dt.datetime.fromtimestamp(args.source.stat().st_mtime, tz=dt.UTC)
    args.destination.write_text(
        to_markdown(
            args.source.read_bytes(),
            source_name=args.source_name or args.source.name,
            modified=modified,
        )
    )
    sys.stdout.write(f"{args.source.name} -> {args.destination}\n")


if __name__ == "__main__":
    main()
