"""Using the solver to catch misread digits."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from itertools import combinations, product

from snapdoku.board import Board
from snapdoku.solver import SolveResult, Status, solve
from snapdoku.vision import CellRead, Scan, ScanResult

SURE = 0.90  # reads below this confidence are doubtful, and only those may be corrected
_SUSPECTS = 12  # how many cells to try changing
_CHOICES = 2  # how many other digits to try in each
_MAX_SOLVES = 200

Change = tuple[tuple[int, int], ...]  # (cell, new digit) for each cell changed


def check(scan: Scan, solver: Callable[[Board], SolveResult] = solve) -> ScanResult:
    """Solve the board that was read, correcting doubtful digits if there is exactly one way to.

    Digits that were read clearly are never changed. If they have no solution, the puzzle itself is
    wrong, and changing one would give the answer to a different puzzle.
    """
    result = solver(scan.board)
    change: Change = ()
    if result.status in (Status.INVALID, Status.UNSOLVABLE):
        repair = _find_repair(scan, result, solver)
        if repair is not None:
            change, result = repair
    corrected = {cell for cell, _ in change}
    return ScanResult(
        scan=scan,
        result=result,
        corrections=tuple((cell, scan.board.cells[cell], digit) for cell, digit in change),
        doubtful=tuple(
            cell
            for cell, read in enumerate(scan.reads)
            if read.confidence < SURE and cell not in corrected
        ),
    )


def _find_repair(
    scan: Scan, result: SolveResult, solver: Callable[[Board], SolveResult]
) -> tuple[Change, SolveResult] | None:
    """Return the only change to one cell, or failing that to two, that gives one solution.

    Returns None if there is no such change, if there are several, or if there were too many to
    try them all, because then nothing shows that the one found is the only one.
    """
    suspects = _suspects(scan, result)
    choices = {cell: _choices(scan.reads[cell]) for cell in suspects}
    solves = 0
    for size in (1, 2):
        found: dict[Board, tuple[Change, SolveResult]] = {}
        for change in _changes(suspects, choices, size):
            board = _changed(scan.board, change)
            if board.conflicts():
                continue
            if solves == _MAX_SOLVES:
                return None
            solves += 1
            tried = solver(board)
            if tried.status != Status.UNIQUE:
                continue
            # Clearing a cell and correcting its digit can lead to the same answer. They are one
            # repair, not two, and the first one found, with the digit, says more.
            found.setdefault(tried.solutions[0], (change, tried))
            if len(found) > 1:
                return None
        if found:
            return next(iter(found.values()))
    return None


def _suspects(scan: Scan, result: SolveResult) -> list[int]:
    """List the doubtful cells, starting with those in conflicts and then the least confident."""
    clashing = {cell for conflict in result.conflicts for cell in conflict.cells}
    reads = scan.reads
    cells = [cell for cell, read in enumerate(reads) if read.confidence < SURE]
    cells.sort(key=lambda cell: (cell not in clashing, reads[cell].confidence))
    return cells[:_SUSPECTS]


def _choices(read: CellRead) -> tuple[int, ...]:
    """List what else a cell could hold: its next most likely digits, then blank."""
    digits = [digit for digit, _ in read.alternatives if digit][:_CHOICES]
    return (*digits, 0) if read.digit else tuple(digits)


def _changes(
    cells: Sequence[int], choices: dict[int, tuple[int, ...]], size: int
) -> Iterator[Change]:
    """Yield every way to change `size` cells, those that leave the fewest blank first."""
    every = [
        tuple(zip(group, digits, strict=True))
        for group in combinations(cells, size)
        for digits in product(*(choices[cell] for cell in group))
    ]
    yield from sorted(every, key=lambda change: sum(not digit for _, digit in change))


def _changed(board: Board, change: Change) -> Board:
    cells = list(board.cells)
    for cell, digit in change:
        cells[cell] = digit
    return Board(tuple(cells))
