"""The solving engine."""

from __future__ import annotations

from collections.abc import Generator, Iterator
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from snapdoku.board import Board, Conflict


class Status(StrEnum):
    """What the solver found."""

    UNIQUE = "unique"
    MULTIPLE = "multiple"
    UNSOLVABLE = "unsolvable"
    INVALID = "invalid"
    SOLVED = "solved"  # a solution was found, but uniqueness was not checked


@dataclass(frozen=True, slots=True)
class SolveResult:
    """The outcome of a solve. `nodes` counts search steps, including the first."""

    status: Status
    solutions: tuple[Board, ...]
    nodes: int
    conflicts: tuple[Conflict, ...] = ()


@dataclass(frozen=True, slots=True)
class TraceEvent:
    """One step of a solve, with the full board as it stands afterwards."""

    kind: Literal["given", "single", "guess", "backtrack", "solved"]
    cells: tuple[int, ...]
    cell: int | None
    digit: int | None


_ROWS = [[r * 9 + c for c in range(9)] for r in range(9)]
_COLUMNS = [[r * 9 + c for r in range(9)] for c in range(9)]
_BOXES = [[(b // 3 * 3 + i // 3) * 9 + b % 3 * 3 + i % 3 for i in range(9)] for b in range(9)]
_UNITS = tuple(tuple(unit) for unit in _ROWS + _COLUMNS + _BOXES)
_PEERS = tuple(
    tuple(sorted({peer for unit in _UNITS if cell in unit for peer in unit} - {cell}))
    for cell in range(81)
)

# A cell's candidates are a 9-bit integer: bit 0 means 1 is possible, bit 8 means 9 is.
_ALL = 0b111111111


def solve(board: Board, limit: int = 2) -> SolveResult:
    """Solve a board, stopping once `limit` solutions are found.

    The default limit of 2 is enough to tell a unique solution from several. A limit of 1 is
    faster but leaves uniqueness unchecked, so it reports `SOLVED` rather than `UNIQUE`.
    """
    if limit < 1:
        raise ValueError(f"limit must be at least 1, not {limit}.")
    conflicts = board.conflicts()
    if conflicts:
        return SolveResult(Status.INVALID, (), 0, conflicts)

    solutions, nodes = _solve_cells(board.cells, limit)
    if not solutions:
        status = Status.UNSOLVABLE
    elif limit == 1:
        status = Status.SOLVED
    else:
        status = Status.UNIQUE if len(solutions) == 1 else Status.MULTIPLE
    return SolveResult(status, tuple(Board(cells) for cells in solutions), nodes)


def solve_trace(board: Board) -> Iterator[TraceEvent]:
    """Yield each step of a solve, for animation, stopping at the first solution.

    Every given comes first, then the search. A `backtrack` names the guess being undone, and its
    board is the one from before that guess. If there is no solution, no `solved` event appears.
    """
    shown = [0] * 81
    for cell, digit in enumerate(board.cells):
        if digit:
            shown[cell] = digit
            yield TraceEvent("given", tuple(shown), cell, digit)

    candidates = [_ALL] * 81
    for cell, digit in enumerate(board.cells):
        if digit and not (yield from _trace_place(candidates, shown, cell, 1 << (digit - 1))):
            return
    yield from _trace_search(candidates, shown)


def _solve_cells(cells: tuple[int, ...], limit: int) -> tuple[list[tuple[int, ...]], int]:
    """Return the solutions and the number of search nodes, stopping at `limit` solutions."""
    candidates = [_ALL] * 81
    for cell, digit in enumerate(cells):
        if digit and not _place(candidates, cell, 1 << (digit - 1)):
            return [], 0
    solutions: list[tuple[int, ...]] = []
    nodes = 0

    def search(candidates: list[int]) -> None:
        nonlocal nodes
        nodes += 1
        if not _fill_hidden_singles(candidates):
            return
        guesses = _guesses(candidates)
        if not guesses:
            solutions.append(tuple(left.bit_length() for left in candidates))
            return
        for cell, bit in guesses:
            if len(solutions) == limit:
                return
            branch = candidates[:]
            if _place(branch, cell, bit):
                search(branch)

    search(candidates)
    return solutions, nodes


def _place(candidates: list[int], cell: int, bit: int) -> bool:
    """Fix a digit and every naked single that follows. False means a contradiction."""
    stack = [(cell, bit)]
    while stack:
        cell, bit = stack.pop()
        if not candidates[cell] & bit:
            return False
        candidates[cell] = bit
        for peer in _PEERS[cell]:
            left = candidates[peer]
            if left & bit:
                left ^= bit
                if not left:
                    return False
                candidates[peer] = left
                if not left & (left - 1):  # one candidate left
                    stack.append((peer, left))
    return True


def _fill_hidden_singles(candidates: list[int]) -> bool:
    """Place hidden singles until none remain. False means a contradiction."""
    to_check = 27
    while True:
        for unit in _UNITS:
            once = twice = 0  # digits possible in at least one cell, and in at least two
            for cell in unit:
                left = candidates[cell]
                twice |= once & left
                once |= left
            if once != _ALL:  # some digit has nowhere to go
                return False
            once &= ~twice
            for cell in unit:
                bit = candidates[cell] & once
                if bit and candidates[cell] != bit:
                    if bit & (bit - 1):  # two digits both need this cell
                        return False
                    if not _place(candidates, cell, bit):
                        return False
                    to_check = 28  # every unit again, after this one is counted below
            to_check -= 1
            if not to_check:
                return True


def _most_constrained(candidates: list[int]) -> int | None:
    """Find the first unsolved cell with the fewest candidates, or None if all are solved."""
    best = None
    fewest = 10
    for cell, left in enumerate(candidates):
        if left & (left - 1):
            count = left.bit_count()
            if count == 2:  # nothing unsolved can have fewer
                return cell
            if count < fewest:
                best, fewest = cell, count
    return best


def _guesses(candidates: list[int]) -> list[tuple[int, int]]:
    """List the cells and digits to try next, one of which must be right. Empty when solved.

    These are the digits of the cell with the fewest. If it has more than two, a digit with only
    two places left in a unit is better. Without that, some impossible puzzles take hours.
    """
    cell = _most_constrained(candidates)
    if cell is None:
        return []
    left = candidates[cell]
    if left.bit_count() > 2:
        for unit in _UNITS:
            once = twice = more = 0
            for other in unit:
                more |= twice & candidates[other]
                twice |= once & candidates[other]
                once |= candidates[other]
            if two := twice & ~more:
                bit = two & -two
                return [(other, bit) for other in unit if candidates[other] & bit]
    return [(cell, 1 << i) for i in range(9) if left >> i & 1]


def _trace_place(
    candidates: list[int], shown: list[int], cell: int, bit: int
) -> Generator[TraceEvent, None, bool]:
    """Do the same as `_place`, yielding a `single` for each cell not already shown."""
    stack = [(cell, bit)]
    while stack:
        cell, bit = stack.pop()
        if not candidates[cell] & bit:
            return False
        candidates[cell] = bit
        if not shown[cell]:
            shown[cell] = bit.bit_length()
            yield TraceEvent("single", tuple(shown), cell, shown[cell])
        for peer in _PEERS[cell]:
            if candidates[peer] & bit:
                candidates[peer] ^= bit
                left = candidates[peer]
                if not left:
                    return False
                if not left & (left - 1):
                    stack.append((peer, left))
    return True


def _trace_hidden_singles(
    candidates: list[int], shown: list[int]
) -> Generator[TraceEvent, None, bool]:
    """Do the same as `_fill_hidden_singles`, yielding a `single` for each placement."""
    to_check = 27
    while True:
        for unit in _UNITS:
            once = twice = 0
            for cell in unit:
                twice |= once & candidates[cell]
                once |= candidates[cell]
            if once != _ALL:
                return False
            once &= ~twice
            for cell in unit:
                bit = candidates[cell] & once
                if bit and candidates[cell] != bit:
                    if bit & (bit - 1):
                        return False
                    if not (yield from _trace_place(candidates, shown, cell, bit)):
                        return False
                    to_check = 28
            to_check -= 1
            if not to_check:
                return True


def _trace_search(candidates: list[int], shown: list[int]) -> Generator[TraceEvent, None, bool]:
    """Search as `_solve_cells` does. Returns True once a solution has been yielded."""
    if not (yield from _trace_hidden_singles(candidates, shown)):
        return False
    guesses = _guesses(candidates)
    if not guesses:
        yield TraceEvent("solved", tuple(shown), None, None)
        return True
    for cell, bit in guesses:
        digit = bit.bit_length()
        branch, branch_shown = candidates[:], shown[:]
        branch_shown[cell] = digit
        yield TraceEvent("guess", tuple(branch_shown), cell, digit)
        if (yield from _trace_place(branch, branch_shown, cell, bit)) and (
            yield from _trace_search(branch, branch_shown)
        ):
            return True
        yield TraceEvent("backtrack", tuple(shown), cell, digit)
    return False
