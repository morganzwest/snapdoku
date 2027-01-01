"""Reading a Sudoku from an image. Needs the `vision` extra."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from snapdoku.board import Board
from snapdoku.solver import SolveResult

if TYPE_CHECKING:
    from PIL import Image

# The kinds of image that the command line opens, for `Image.open(file, formats=IMAGE_FORMATS)`.
# This includes MPO, which some phone cameras use: Pillow opens it under the name JPEG.
IMAGE_FORMATS = ("PNG", "JPEG", "GIF", "BMP", "TIFF", "WEBP", "AVIF")


class GridNotFound(ValueError):
    """No Sudoku grid was found in the image."""


@dataclass(frozen=True, slots=True)
class CellRead:
    """What was read in one cell. A digit of 0 means blank."""

    digit: int
    confidence: float
    alternatives: tuple[tuple[int, float], ...]
    ink: float


@dataclass(frozen=True, slots=True)
class Scan:
    """The board as read.

    `corners` locate the grid in the source image, clockwise from the top left of the puzzle.
    `turned` is how far clockwise the puzzle is turned there: 0, 90, 180 or 270 degrees.
    """

    board: Board
    reads: tuple[CellRead, ...]
    corners: tuple[tuple[float, float], ...]
    turned: int = 0


@dataclass(frozen=True, slots=True)
class ScanResult:
    """A scan and its solution. `corrections` are `(cell, read, corrected)`."""

    scan: Scan
    result: SolveResult
    corrections: tuple[tuple[int, int, int], ...]
    doubtful: tuple[int, ...]


def scan(image: Image.Image) -> Scan:
    """Find the grid in an image and read its digits.

    The digits are reported as read, even if they break the rules. For each cell,
    `alternatives` lists every other digit with its probability, most likely first, where 0 is
    blank. It is empty when the cell had nothing in it to classify.

    If the digits have no single answer and some are doubtful, the grid is also read sideways and
    upside down. One of those is used only if its digits are clearly surer, and `turned` says so.

    This takes an image that is already open. To accept the same kinds of file as the command line,
    open it with `Image.open(file, formats=IMAGE_FORMATS)`.

    Raises `GridNotFound` if there is no 9x9 grid.
    """
    from snapdoku.vision._scan import scan as read_image

    return read_image(image)


def scan_and_solve(image: Image.Image) -> ScanResult:
    """Read a puzzle from an image and solve it.

    If the digits as read have no solution, one or two doubtful ones are corrected, but only when
    exactly one correction leads to a single answer. Digits that were read clearly are never
    changed. `corrections` always lists what was.
    `result` is for the corrected board, while `scan.board` keeps the digits as they were read.
    `doubtful` lists the other cells read with less than 90% confidence.

    A single answer does not prove that the image was read correctly, so show both boards.
    """
    from snapdoku.vision._repair import check

    return check(scan(image))


def draw_solution(image: Image.Image, result: ScanResult) -> Image.Image:
    """Return a copy of the image with the answer written in the blank cells.

    The copy is turned only if the image has an orientation tag that asks for it. The answer is the
    same way up as the puzzle. Cells that were corrected are outlined.

    The `info` of the copy has the `icc_profile` of the original, if it describes RGB colours, and
    its `dpi`. Nothing else is kept, such as a location. Pillow does not write these to every kind
    of file by itself, so pass them to `save` as well.

    Raises `ValueError` if there is no single answer to draw.
    """
    from snapdoku.vision._draw import draw

    return draw(image, result)
