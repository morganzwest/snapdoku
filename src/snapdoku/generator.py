"""Puzzle generation."""

from __future__ import annotations

import random

from snapdoku.board import Board
from snapdoku.solver import (
    _ALL,
    _PEERS,
    _fill_hidden_singles,
    _most_constrained,
    _place,
    solve,
)
from snapdoku.techniques import explain

DIFFICULTIES = ("easy", "medium", "hard", "expert")
MIN_CLUES = 17  # proven in 2012: no puzzle with 16 clues has a single solution

# Hard is the rarest difficulty, at about 1 minimal puzzle in 9, so 300 attempts all but never miss
# it. Most take 30 to 50 ms, which means that an impossible request fails in 10 to 15 seconds.
MAX_ATTEMPTS = 300


def generate(
    seed: int | None = None, clues: int | None = None, difficulty: str | None = None
) -> Board:
    """Generate a puzzle with exactly one solution.

    The puzzle is minimal, meaning that every clue is needed, unless a number of clues is given.
    The same arguments always give the same puzzle, except when `seed` is None. Raises
    `ValueError` if the request is impossible, or is not met within `MAX_ATTEMPTS` puzzles.
    """
    if clues is not None and not MIN_CLUES <= clues <= 81:
        raise ValueError(f"clues must be from {MIN_CLUES} to 81, not {clues}.")
    if difficulty is not None and difficulty not in DIFFICULTIES:
        raise ValueError(f"difficulty must be one of {', '.join(DIFFICULTIES)}, not {difficulty}.")

    rng = random.Random(seed)
    for _ in range(MAX_ATTEMPTS):
        puzzle = _remove_clues(_random_solution(rng), clues or 0, rng)
        if clues is not None and 81 - puzzle.cells.count(0) != clues:
            continue
        if difficulty is None or explain(puzzle).difficulty == difficulty:
            return puzzle
    wanted = f"{difficulty} puzzle" if difficulty else "puzzle"
    if clues is not None:
        wanted += f" with {clues} clues"
    raise ValueError(
        f"No {wanted} was found in {MAX_ATTEMPTS} attempts. It may be very rare or impossible."
    )


def _random_solution(rng: random.Random) -> list[int]:
    """Fill an empty board, by running the solver's search with digits in random order."""

    def search(candidates: list[int]) -> list[int] | None:
        if not _fill_hidden_singles(candidates):
            return None
        cell = _most_constrained(candidates)
        if cell is None:
            return [left.bit_length() for left in candidates]
        bits = [1 << i for i in range(9) if candidates[cell] >> i & 1]
        rng.shuffle(bits)
        for bit in bits:
            branch = candidates[:]
            if _place(branch, cell, bit) and (solution := search(branch)):
                return solution
        return None

    solution = search([_ALL] * 81)
    assert solution is not None  # an empty board always has a solution
    return solution


def _remove_clues(cells: list[int], clues: int, rng: random.Random) -> Board:
    """Blank cells in random order while the puzzle stays unique, down to a number of clues."""
    order = list(range(81))
    rng.shuffle(order)
    left = 81
    for cell in order:
        if left == clues:
            break
        if not _is_needed(cells, cell):
            cells[cell] = 0
            left -= 1
    return Board(tuple(cells))


def _is_needed(cells: list[int], cell: int) -> bool:
    """Check whether a unique puzzle would gain a second solution without one of its clues.

    Any second solution has another digit in that cell. Trying those digits is faster than
    solving the puzzle without the clue, because each one is a clue in itself.
    """
    seen = {cells[peer] for peer in _PEERS[cell]}
    for digit in range(1, 10):
        if digit != cells[cell] and digit not in seen:
            changed = (*cells[:cell], digit, *cells[cell + 1 :])
            if solve(Board(changed), limit=1).solutions:
                return True
    return False
