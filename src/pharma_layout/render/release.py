"""The raster as a written artifact, and what a gate is given to check it with.

§16h says how the raster reaches disk, and the sentence is unusually specific
about the part that is normally left implicit:

    Rasterisation parameters -- background, device scale, colour model and
    compression -- are fixed constants, and the output is written once, closed,
    reopened and verified.                                              -- §16h

So this writes, closes, reopens, and decodes what came back. A record filled in
from the bytes about to be written proves nothing about the file: it would say
the same thing after a short write, a full disk or a truncating filesystem, and
those are exactly the failures a release gate exists to catch.

**Why it is a pipeline step rather than part of writing the report.** §16k runs
"after rasterisation" and §16j "before rasterisation, and again after", and this
build rasterised inside ``report()`` -- after every gate had finished. There was
no moment at which either clause could execute. Moving the write ahead of
validation is what creates one.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from pharma_layout.errors import RenderError
from pharma_layout.render.raster import rasterise

__all__ = ["RasterSheet", "write_raster"]


@dataclass(frozen=True, slots=True)
class RasterSheet:
    """One written raster, as the file was found when it was read back."""

    #: The drawing this is a raster of. Named rather than derived, so a gate
    #: reads the composition from the vector this raster actually came from.
    vector: str
    path: str
    byte_count: int
    width_px: int
    height_px: int


def write_raster(vector: Path) -> RasterSheet:
    """Rasterise ``vector`` beside itself, then read the result back.

    Rasterising the emitted file rather than re-rendering is what keeps the two
    from drifting: a parallel drawing routine can fall behind the renderer, and
    a reading of the file it wrote cannot.
    """
    path = vector.with_suffix(".png")
    path.write_bytes(rasterise(vector.read_bytes()))

    written = path.read_bytes()
    try:
        with Image.open(io.BytesIO(written)) as image:
            image.load()
            width, height = image.size
    except OSError as exc:  # Pillow raises OSError for a file it cannot decode.
        raise RenderError(
            "E-RND-013",
            f"The raster written to {path.name} could not be read back.",
            remediation="The vector is the deterministic source; regenerate from the "
            "same approved package rather than redrawing.",
            context={"path": str(path), "bytes": str(len(written))},
        ) from exc

    return RasterSheet(
        vector=str(vector),
        path=str(path),
        byte_count=len(written),
        width_px=width,
        height_px=height,
    )
