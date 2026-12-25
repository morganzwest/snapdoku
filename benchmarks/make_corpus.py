"""Create corpus.txt: 200 minimal puzzles, each with exactly one solution.

The corpus was made once and committed, so that results stay comparable. Rerunning this script
gives the same file, unless Python's `random` or the approach below changes.
"""

from __future__ import annotations

import random
from pathlib import Path

from snapdoku.board import Board
from snapdoku.solver import Status, solve

SEED = 2026
PUZZLES = 200


def minimal_puzzle(rng: random.Random) -> Board:
    """Add random digits until one solution is left, then remove every clue it does not need."""
    cells = [0] * 81
    while (result := solve(Board(tuple(cells)))).status is not Status.UNIQUE:
        cell = rng.choice([cell for cell in range(81) if not cells[cell]])
        for digit in rng.sample(range(1, 10), 9):
            cells[cell] = digit
            if solve(Board(tuple(cells)), limit=1).solutions:
                break

    # Start again from the full solution, so any cell can keep its clue, not only those drawn above.
    cells = list(result.solutions[0].cells)
    for cell in rng.sample(range(81), 81):
        digit, cells[cell] = cells[cell], 0
        if solve(Board(tuple(cells))).status is not Status.UNIQUE:
            cells[cell] = digit
    return Board(tuple(cells))


def main() -> None:
    rng = random.Random(SEED)
    lines = [minimal_puzzle(rng).to_line() for _ in range(PUZZLES)]
    path = Path(__file__).with_name("corpus.txt")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
