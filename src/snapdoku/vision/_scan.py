"""Reading a whole image: steps 1 to 6 put together."""

from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

from snapdoku.board import Board
from snapdoku.vision import CellRead, GridNotFound, Scan
from snapdoku.vision._cells import Cell, cut_cells
from snapdoku.vision._grid import load_grey, locate
from snapdoku.vision._model import CLASSES, classify

Array = np.ndarray[Any, np.dtype[Any]]


def scan(image: Image.Image) -> Scan:
    grey, scale = load_grey(image)
    found = locate(grey)
    if found is None:
        raise GridNotFound("No 9x9 grid was found in the image.")
    corners, flat = found
    reads = read_cells(flat)
    return Scan(
        board=Board(tuple(read.digit for read in reads)),
        reads=reads,
        corners=tuple((float(x) / scale, float(y) / scale) for x, y in corners),
    )


def read_cells(flat: Array) -> tuple[CellRead, ...]:
    """Read the 81 cells of a flattened grid."""
    cells = cut_cells(flat)
    glyphs = [cell.glyph for cell in cells if cell.glyph is not None]
    rows = iter(classify(np.stack(glyphs)) if glyphs else ())
    return tuple(_blank(cell) if cell.glyph is None else _read(cell, next(rows)) for cell in cells)


def _blank(cell: Cell) -> CellRead:
    return CellRead(digit=0, confidence=cell.confidence, alternatives=(), ink=cell.ink)


def _read(cell: Cell, chances: Array) -> CellRead:
    # Class 0, "not a digit", means the same as a digit of 0: nothing to report here.
    order = sorted(range(CLASSES), key=lambda digit: -float(chances[digit]))
    return CellRead(
        digit=order[0],
        confidence=float(chances[order[0]]),
        alternatives=tuple((digit, float(chances[digit])) for digit in order[1:]),
        ink=cell.ink,
    )
