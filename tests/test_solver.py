import dataclasses
import random
from pathlib import Path

import pytest

from snapdoku.board import Board
from snapdoku.solver import Status, TraceEvent, solve, solve_trace

EASY = "530070000600195000098000060800060003400803001700020006060000280000419005000080079"
HARDEST = "800000000003600000070090200050007000000045700000100030001000068008500010090000400"
CLUE17 = "000000000000003085001020000000507000004000100090000000500000073002010000000040009"
DUPLICATE = "0" * 79 + "55"
EASY_SOLUTION = "534678912672195348198342567859761423426853791713924856961537284287419635345286179"
# R1C9 needs a 9, but column 9 already has one.
UNSOLVABLE = "123456780" + "0" * 26 + "9" + "0" * 45

CORPUS = Path(__file__).parents[1] / "benchmarks" / "corpus.txt"

UNITS = [
    *([r * 9 + c for c in range(9)] for r in range(9)),
    *([r * 9 + c for r in range(9)] for c in range(9)),
    *(
        [r * 9 + c for r in range(b, b + 3) for c in range(a, a + 3)]
        for b in (0, 3, 6)
        for a in (0, 3, 6)
    ),
]


def assert_solves(puzzle: Board, solution: Board) -> None:
    for unit in UNITS:
        assert sorted(solution.cells[cell] for cell in unit) == list(range(1, 10))
    for given, digit in zip(puzzle.cells, solution.cells, strict=True):
        assert given in (0, digit)


def brute_force(cells: list[int], limit: int = 2) -> list[tuple[int, ...]]:
    """Try every digit in the first blank cell. Slow, but simple enough to trust."""
    if 0 not in cells:
        return [tuple(cells)]
    cell = cells.index(0)
    seen = {cells[other] for unit in UNITS if cell in unit for other in unit}
    found: list[tuple[int, ...]] = []
    for digit in range(1, 10):
        if digit not in seen and len(found) < limit:
            cells[cell] = digit
            found += brute_force(cells, limit - len(found))
            cells[cell] = 0
    return found


@pytest.mark.parametrize(
    ("line", "first_nodes", "unique_nodes"),
    [(EASY, 1, 1), (HARDEST, 141, 265), (CLUE17, 1, 1)],
    ids=["easy", "hardest", "clue17"],
)
def test_named_puzzles_are_unique_within_their_node_targets(
    line: str, first_nodes: int, unique_nodes: int
) -> None:
    puzzle = Board.parse(line)
    first, unique = solve(puzzle, limit=1), solve(puzzle)
    assert (first.status, unique.status) == (Status.SOLVED, Status.UNIQUE)
    assert first.solutions == unique.solutions
    assert len(unique.solutions) == 1
    assert_solves(puzzle, unique.solutions[0])
    assert first.nodes <= first_nodes
    assert unique.nodes <= unique_nodes


def test_easy_has_the_known_solution() -> None:
    assert solve(Board.parse(EASY)).solutions[0].to_line() == EASY_SOLUTION


@pytest.mark.parametrize("limit", [1, 2])
def test_duplicate_givens_are_invalid_without_searching(limit: int) -> None:
    puzzle = Board.parse(DUPLICATE)
    result = solve(puzzle, limit)
    assert (result.status, result.solutions, result.nodes) == (Status.INVALID, (), 0)
    assert result.conflicts == puzzle.conflicts() != ()


def test_impossible_puzzle_is_refused_quickly() -> None:
    # Always choosing the cell with the fewest digits takes hours to rule this one out.
    puzzle = "000005080000601043000000000010500000000106000300000005530000061000000004000000000"
    result = solve(Board.parse(puzzle))
    assert result.status is Status.UNSOLVABLE
    assert result.nodes < 5000


@pytest.mark.parametrize("limit", [1, 2])
def test_unsolvable_is_not_reported_as_invalid(limit: int) -> None:
    puzzle = Board.parse(UNSOLVABLE)
    assert puzzle.conflicts() == ()
    result = solve(puzzle, limit)
    assert (result.status, result.solutions, result.conflicts) == (Status.UNSOLVABLE, (), ())


def test_blank_board_has_multiple_solutions() -> None:
    blank = Board((0,) * 81)
    result = solve(blank)
    assert result.status is Status.MULTIPLE
    assert len(set(result.solutions)) == 2
    for solution in result.solutions:
        assert_solves(blank, solution)
    assert solve(blank, limit=1).status is Status.SOLVED
    assert len(set(solve(blank, limit=5).solutions)) == 5


def test_completed_board_is_its_own_solution() -> None:
    done = Board.parse(EASY_SOLUTION)
    result = solve(done)
    assert (result.status, result.solutions, result.nodes) == (Status.UNIQUE, (done,), 1)


def test_limit_must_be_positive() -> None:
    with pytest.raises(ValueError, match="limit"):
        solve(Board.parse(EASY), limit=0)


def test_corpus_is_unique() -> None:
    puzzles = [Board.parse(line) for line in CORPUS.read_text(encoding="utf-8").splitlines()]
    assert len(set(puzzles)) == 200
    for puzzle in puzzles:
        result = solve(puzzle)
        assert result.status is Status.UNIQUE
        assert_solves(puzzle, result.solutions[0])


@pytest.mark.slow
@pytest.mark.parametrize("part", range(4))
def test_corpus_is_minimal(part: int) -> None:
    for line in CORPUS.read_text(encoding="utf-8").splitlines()[part::4]:
        for cell, char in enumerate(line):
            if char != "0":
                fewer = Board.parse(line[:cell] + "0" + line[cell + 1 :])
                assert solve(fewer).status is Status.MULTIPLE


def test_agrees_with_brute_force() -> None:
    """Compare every solution, on boards that are unique, ambiguous or have a wrong digit."""
    rng = random.Random(1)
    solution = Board.parse(EASY_SOLUTION).cells
    boards = [Board.parse(EASY)]
    for blanks in range(30, 55):
        cells = list(solution)
        blanked = rng.sample(range(81), blanks)
        for cell in blanked:
            cells[cell] = 0
        boards.append(Board(tuple(cells)))
        cells[blanked[0]] = solution[blanked[0]] % 9 + 1
        boards.append(Board(tuple(cells)))

    seen = set()
    for board in boards:
        if board.conflicts():
            continue
        expected = brute_force(list(board.cells), limit=1000)
        assert len(expected) < 1000
        found = solve(board, limit=1000).solutions
        assert sorted(solved.cells for solved in found) == expected
        seen.add(solve(board).status)
    assert seen == {Status.UNIQUE, Status.MULTIPLE, Status.UNSOLVABLE}


@pytest.mark.parametrize("line", [EASY, HARDEST, CLUE17], ids=["easy", "hardest", "clue17"])
def test_trace_replays_to_the_same_solution(line: str) -> None:
    puzzle = Board.parse(line)
    events = list(solve_trace(puzzle))
    solution = solve(puzzle, limit=1).solutions[0]
    assert events[-1] == TraceEvent("solved", solution.cells, None, None)

    givens = [event for event in events if event.kind == "given"]
    assert events[: len(givens)] == givens
    assert givens[-1].cells == puzzle.cells

    board = [0] * 81
    before_guess: list[tuple[int | None, int | None, list[int]]] = []
    for event in events[:-1]:
        assert event.cell is not None and event.digit is not None
        if event.kind == "backtrack":
            cell, digit, board = before_guess.pop()
            assert (event.cell, event.digit) == (cell, digit)
        else:
            if event.kind == "guess":
                before_guess.append((event.cell, event.digit, board.copy()))
            assert board[event.cell] == 0
            board[event.cell] = event.digit
        assert event.cells == tuple(board)
    assert tuple(board) == solution.cells


@pytest.mark.parametrize("line", [DUPLICATE, UNSOLVABLE])
def test_trace_of_a_board_without_a_solution_never_says_solved(line: str) -> None:
    kinds = {event.kind for event in solve_trace(Board.parse(line))}
    assert "given" in kinds
    assert "solved" not in kinds


def test_trace_events_are_immutable() -> None:
    event = next(solve_trace(Board.parse(EASY)))
    with pytest.raises(dataclasses.FrozenInstanceError):
        event.digit = 1  # type: ignore[misc]
