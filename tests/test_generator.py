import random

import pytest

from snapdoku import generator
from snapdoku.board import Board
from snapdoku.generator import generate
from snapdoku.solver import Status, solve
from snapdoku.techniques import explain


def clue_count(board: Board) -> int:
    return 81 - board.cells.count(0)


def is_unique(board: Board) -> bool:
    return solve(board).status is Status.UNIQUE


def is_minimal(board: Board) -> bool:
    """Check that removing any one clue makes the puzzle ambiguous."""
    return all(
        solve(Board((*board.cells[:cell], 0, *board.cells[cell + 1 :]))).status is Status.MULTIPLE
        for cell, digit in enumerate(board.cells)
        if digit
    )


def test_same_seed_gives_the_same_puzzle() -> None:
    assert generate(seed=1) == generate(seed=1)
    assert generate(seed=1) != generate(seed=2)
    assert generate(seed=1, clues=30) == generate(seed=1, clues=30)


def test_seed_gives_the_same_puzzle_on_every_python_version() -> None:
    # Update this if a new version of the generator is meant to give different puzzles.
    assert generate(seed=2026).to_line() == (
        "860009000000300500503040910000080090900010700048060030100800000300700000070000004"
    )


def test_global_random_state_is_neither_used_nor_changed() -> None:
    random.seed(1)
    before = random.getstate()
    first = generate(seed=3)
    assert random.getstate() == before
    random.seed(2)
    assert generate(seed=3) == first


def test_no_seed_gives_a_different_puzzle_each_time() -> None:
    assert generate() != generate()


@pytest.mark.parametrize("start", [0, 10, 20])
def test_puzzles_are_unique_and_minimal(start: int) -> None:
    for seed in range(start, start + 10):
        puzzle = generate(seed=seed)
        assert is_unique(puzzle)
        assert is_minimal(puzzle)


@pytest.mark.slow
@pytest.mark.parametrize("start", range(1000, 1500, 100))
def test_many_puzzles_are_unique_and_minimal(start: int) -> None:
    for seed in range(start, start + 100):
        puzzle = generate(seed=seed)
        assert is_unique(puzzle)
        assert is_minimal(puzzle)


@pytest.mark.parametrize("clues", [23, 30, 50, 80, 81])
def test_clue_count(clues: int) -> None:
    puzzle = generate(seed=5, clues=clues)
    assert clue_count(puzzle) == clues
    assert is_unique(puzzle)


# Hard puzzles are rare, so these seeds were chosen because they find one quickly.
@pytest.mark.parametrize(
    ("difficulty", "seeds"),
    [("easy", range(5)), ("medium", range(5)), ("hard", (7, 9)), ("expert", range(5))],
)
def test_difficulty(difficulty: str, seeds: range | tuple[int, ...]) -> None:
    for seed in seeds:
        puzzle = generate(seed=seed, difficulty=difficulty)
        assert explain(puzzle).difficulty == difficulty
        assert is_minimal(puzzle)


@pytest.mark.slow
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_hard_puzzles_from_seeds_that_were_not_chosen(seed: int) -> None:
    puzzle = generate(seed=seed, difficulty="hard")
    assert explain(puzzle).difficulty == "hard"
    assert is_minimal(puzzle)


def test_difficulty_with_a_clue_count() -> None:
    puzzle = generate(seed=0, clues=28, difficulty="medium")
    assert clue_count(puzzle) == 28
    assert explain(puzzle).difficulty == "medium"


@pytest.mark.parametrize("clues", [-1, 0, 16, 82])
def test_impossible_clue_count_is_refused(clues: int) -> None:
    with pytest.raises(ValueError, match=f"clues must be from 17 to 81, not {clues}"):
        generate(seed=0, clues=clues)


def test_unknown_difficulty_is_refused() -> None:
    with pytest.raises(ValueError, match="easy, medium, hard, expert, not fiendish"):
        generate(seed=0, difficulty="fiendish")


@pytest.mark.parametrize(
    ("clues", "difficulty", "wanted"),
    [
        (17, None, "No puzzle with 17 clues was found in 3 attempts"),
        (None, "hard", "No hard puzzle was found in 3 attempts"),
        (80, "expert", "No expert puzzle with 80 clues was found in 3 attempts"),
    ],
)
def test_gives_up_after_a_fixed_number_of_attempts(
    monkeypatch: pytest.MonkeyPatch, clues: int | None, difficulty: str | None, wanted: str
) -> None:
    monkeypatch.setattr(generator, "MAX_ATTEMPTS", 3)
    with pytest.raises(ValueError, match=wanted):
        generate(seed=0, clues=clues, difficulty=difficulty)
