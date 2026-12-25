"""Reading a Sudoku from an image. Needs the `vision` extra."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from snapdoku.board import Board
from snapdoku.solver import SolveResult

if TYPE_CHECKING:
    from PIL import Image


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
    """The board as read. `corners` locate the grid in the source image."""

    board: Board
    reads: tuple[CellRead, ...]
    corners: tuple[tuple[float, float], ...]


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

    Raises `GridNotFound` if there is no 9x9 grid.
    """
    from snapdoku.vision._scan import scan as read_image

    return read_image(image)


def scan_and_solve(image: Image.Image) -> ScanResult:
    """Read a puzzle from an image and solve it, reporting any corrected digits."""
    raise NotImplementedError


def draw_solution(image: Image.Image, result: ScanResult) -> Image.Image:
    """Draw the solved digits onto a copy of the source image."""
    raise NotImplementedError
