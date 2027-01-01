"""Reading every digit in an image."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
from PIL import Image

from snapdoku.board import Board
from snapdoku.solver import Status, solve
from snapdoku.vision import CellRead, GridNotFound, Scan
from snapdoku.vision._cells import Cell, cut_cells
from snapdoku.vision._grid import load_grey, locate
from snapdoku.vision._model import CLASSES, classify
from snapdoku.vision._repair import SURE

Array = np.ndarray[Any, np.dtype[Any]]
Lap = Callable[[str], None]
Reads = tuple[CellRead, ...]

_CLEARLY = 0.5  # a turn is only used if it leaves less than this share of the doubt of any other
_FEWEST_CLUES = 17  # no puzzle with fewer has a single answer, and they are little to go by


def _no_lap(stage: str) -> None:
    pass


def scan(image: Image.Image, lap: Lap = _no_lap) -> Scan:
    """Read an image, calling `lap` with `find`, `cut` and `read` as each of those stages ends."""
    grey, scale = load_grey(image)
    found = locate(grey)
    if found is None:
        raise GridNotFound("No 9x9 grid was found in the image.")
    lap("find")
    corners, flat = found
    reads, turns = _turn_upright(flat, read_cells(flat, lap))
    lap("read")
    return Scan(
        board=_board(reads),
        reads=reads,
        # Start from the corner that is at the top left once the puzzle is upright.
        corners=tuple(
            (float(x) / scale, float(y) / scale) for x, y in np.roll(corners, -turns, axis=0)
        ),
        turned=90 * turns,
    )


def _board(reads: Reads) -> Board:
    return Board(tuple(read.digit for read in reads))


def _turn_upright(flat: Array, reads: Reads) -> tuple[Reads, int]:
    """Read the grid the other ways up too, if it makes no sense as it is.

    Returns the best reading, and how many quarter turns clockwise the puzzle had been given.
    """
    doubtful = any(read.confidence < SURE for read in reads)
    if not doubtful or solve(_board(reads)).status == Status.UNIQUE:
        return reads, 0
    readings = [reads, *(read_cells(np.rot90(flat, turns)) for turns in (1, 2, 3))]
    turns = _pick_turn(readings)
    return readings[turns], turns


def _pick_turn(readings: Sequence[Reads]) -> int:
    """Return the place of the reading that is clearly the surest of its digits, or else 0."""
    digits = [[read.confidence for read in reads if read.digit] for reads in readings]
    most = max(map(len, digits))
    # A digit that is missing from a reading, such as a 1 that looks like a dash, is a doubt too.
    doubts = [most - sum(confidences) for confidences in digits]
    best = doubts.index(min(doubts))
    others = doubts[:best] + doubts[best + 1 :]
    if most < _FEWEST_CLUES or doubts[best] >= _CLEARLY * min(others):
        return 0
    return best


def read_cells(flat: Array, lap: Lap = _no_lap) -> Reads:
    """Read the 81 cells of a flattened grid."""
    cells = cut_cells(flat)
    lap("cut")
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
