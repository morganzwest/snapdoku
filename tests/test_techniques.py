from collections.abc import Callable, Iterable
from pathlib import Path

import pytest

from snapdoku import techniques
from snapdoku.board import Board
from snapdoku.generator import generate
from snapdoku.solver import solve
from snapdoku.techniques import Explanation, Step, explain, hint

EASY = "530070000600195000098000060800060003400803001700020006060000280000419005000080079"
HARDEST = "800000000003600000070090200050007000000045700000100030001000068008500010090000400"
MEDIUM = "860009000000300500503040910000080090900010700048060030100800000300700000070000004"
HARD = "000007090306009020000540000400030001000000000800004709060400000901000050000000236"
# The first step here only removes candidates.
STARTS_WITH_POINTING = (
    "700000000030070005000400800000700001800500900070062040000001009040030600905000000"
)

CORPUS = (Path(__file__).parents[1] / "benchmarks" / "corpus.txt").read_text("utf-8").splitlines()
LEVELS = ("easy", "medium", "hard")

UNITS = [
    *([r * 9 + c for c in range(9)] for r in range(9)),
    *([r * 9 + c for r in range(9)] for c in range(9)),
    *(
        [r * 9 + c for r in range(b, b + 3) for c in range(a, a + 3)]
        for b in (0, 3, 6)
        for a in (0, 3, 6)
    ),
]


def rows(*lines: str) -> Board:
    """Build a board from its first rows, leaving the rest blank."""
    return Board.parse("".join(lines).ljust(81, "."))


def at(name: str) -> int:
    """Turn a name such as R4C7 into a cell number."""
    return (int(name[1]) - 1) * 9 + int(name[3]) - 1


def pairs(text: str) -> set[tuple[int, int]]:
    """Read `R1C2:34 R5C6:7` as the pairs (R1C2, 3), (R1C2, 4) and (R5C6, 7)."""
    return {
        (at(name), int(digit))
        for name, digits in (item.split(":") for item in text.split())
        for digit in digits
    }


# Each board is small enough to check by hand. It shows one technique, and need not be a proper
# puzzle, so the technique is called directly.
EXAMPLES = [
    pytest.param(
        # R5C5 sees 1 to 4 in its row, 5 and 6 in its column, and 7 and 8 in its box.
        techniques._naked_single,
        rows(
            *("....5....", ".........", "........."),
            *("...7.....", "12.....34", ".....8..."),
            "....6....",
        ),
        "naked single",
        "R5C5:9",
        "",
        "R5C5 must be 9: every other digit is already in its row, column or box.",
        id="naked single",
    ),
    pytest.param(
        # In box 6, the 3s in rows 5 and 6 and columns 8 and 9 leave only R4C7.
        techniques._hidden_single,
        rows(
            *(".......3.", ".........", "........."),
            *(".........", "3........", "...3....."),
            "........3",
        ),
        "hidden single",
        "R4C7:3",
        "",
        "R4C7 must be 3: it is the only place for a 3 in box 6.",
        id="hidden single",
    ),
    pytest.param(
        # Rows 2 and 3 of box 1 are full, so its 5 is somewhere in row 1.
        techniques._pointing,
        rows("...1234..", "123......", "467......"),
        "pointing",
        "",
        "R1C8:5 R1C9:5",
        "In box 1, a 5 can only go in R1C1, R1C2 or R1C3. All three are in row 1, so no other "
        "cell there can be 5: rule out 5 at R1C8 and R1C9.",
        id="pointing",
    ),
    pytest.param(
        # Row 1 is full outside box 1, so its 5 is in box 1.
        techniques._claiming,
        rows("...123467", "123......"),
        "claiming",
        "",
        "R3C1:5 R3C2:5 R3C3:5",
        "In row 1, a 5 can only go in R1C1, R1C2 or R1C3. All three are in box 1, so no other "
        "cell there can be 5: rule out 5 at R3C1, R3C2 and R3C3.",
        id="claiming",
    ),
    pytest.param(
        # Row 1 needs 6 to 9. Its ends both see a 6 and a 7 in their columns.
        techniques._naked_pair,
        rows(
            *(".1234..5.", ".........", "........."),
            *("6........", "7........", "........."),
            *("........6", "........7"),
        ),
        "naked pair",
        "",
        "R1C6:89 R1C7:89",
        "R1C1 and R1C9 can only be 8 or 9, so in row 1 they use up both digits: "
        "rule out 8 at R1C6 and R1C7, and 9 at R1C6 and R1C7.",
        id="naked pair",
    ),
    pytest.param(
        # The 1s and 2s in rows 2 and 3 and column 3 leave two places for each in box 1.
        techniques._hidden_pair,
        rows("...345...", "...12....", "......12.", "..1......", "..2......"),
        "hidden pair",
        "",
        "R1C1:6789 R1C2:6789",
        "In box 1, 1 and 2 can only go in R1C1 and R1C2, so no other digit fits in those cells: "
        "rule out 6 at R1C1 and R1C2, 7 at R1C1 and R1C2, 8 at R1C1 and R1C2, "
        "and 9 at R1C1 and R1C2.",
        id="hidden pair",
    ),
    pytest.param(
        # Row 1 needs 4 to 9. The columns leave 789 at R1C1, 89 at R1C5 and 79 at R1C9.
        techniques._naked_triple,
        rows(
            *(".1.2..3..", ".........", "........."),
            *("4...5...6", "5...6...4", "6...4...5"),
            *("....7....", "........8"),
        ),
        "naked triple",
        "",
        "R1C3:789 R1C6:789 R1C8:789",
        "R1C1, R1C5 and R1C9 can only be 7, 8 or 9, so in row 1 they use up all three digits: "
        "rule out 7 at R1C3, R1C6 and R1C8, 8 at R1C3, R1C6 and R1C8, "
        "and 9 at R1C3, R1C6 and R1C8.",
        id="naked triple",
    ),
    pytest.param(
        # Rows 2 and 3 already have 1, 2 and 3, so in box 1 all of them are in row 1.
        techniques._hidden_triple,
        rows("...456...", "...123...", "......123"),
        "hidden triple",
        "",
        "R1C1:789 R1C2:789 R1C3:789",
        "In box 1, 1, 2 and 3 can only go in R1C1, R1C2 and R1C3, so no other digit fits in "
        "those cells: rule out 7 at R1C1, R1C2 and R1C3, 8 at R1C1, R1C2 and R1C3, "
        "and 9 at R1C1, R1C2 and R1C3.",
        id="hidden triple",
    ),
    pytest.param(
        # Rows 1 and 5 are blank only at their ends. The other 1s leave rows 3 and 6 to clear.
        techniques._x_wing,
        rows(
            *(".2345678.", "...1.....", "........."),
            *("....1....", ".3456782.", "........."),
            *(".1.......", ".......1."),
        ),
        "x-wing",
        "",
        "R3C1:1 R3C9:1 R6C1:1 R6C9:1",
        "In rows 1 and 5, a 1 can only go in columns 1 and 9. Those two rows must use one column "
        "each, so no other cell in columns 1 and 9 can be 1: "
        "rule out 1 at R3C1, R3C9, R6C1 and R6C9.",
        id="x-wing",
    ),
    pytest.param(
        # R1C1 sees 4 to 7 in its row, and 3, 8 and 9 in its box, leaving 1 and 2.
        # R1C5 sees 4 to 7 in its row, and 2, 8 and 9 in its column, leaving 1 and 3.
        # R5C1 sees 1, 4, 5 and 6 in its row, 7 and 8 in its box, and 9 in its column, leaving 2
        # and 3. The only cell that sees both R1C5 and R5C1 is R5C5, which can be 3 or 7.
        techniques._xy_wing,
        rows(
            *(".45..6.7.", ".83.2....", ".9......."),
            *(".7.......", "..1...456", "..8......"),
            *("9...8....", "....9...."),
        ),
        "xy-wing",
        "",
        "R5C5:3",
        "R1C1 can only be 1 or 2. If it is 1, R1C5 must be 3. If it is 2, R5C1 must be 3. Either "
        "way, R1C5 or R5C1 is 3, so no cell that shares a row, column or box with each of them "
        "can be 3: rule out 3 at R5C5.",
        id="xy-wing",
    ),
    pytest.param(
        # Row 1 and column 1 each have two blanks, with one of each in box 1. The other blanks,
        # R1C7 and R6C1, are both seen only by R6C7.
        techniques._turbot_fish,
        rows(
            *("2.3456.78", ".........", "4........"),
            *("5........", "6........", "........."),
            *("7........", "8........", "3........"),
        ),
        "turbot fish",
        "",
        "R6C7:1",
        "In row 1, a 1 can only go in R1C2 or R1C7. In column 1, it can only go in R2C1 or R6C1. "
        "R1C2 and R2C1 are both in box 1, so at least one of them is not 1. That means R1C7 or "
        "R6C1 is 1, so no cell that shares a row, column or box with each of them can be 1: "
        "rule out 1 at R6C7.",
        id="turbot fish, two-string kite",
    ),
    pytest.param(
        # Rows 1 and 5 each have two blanks, with one of each in column 1. The other blanks, R1C4
        # and R5C6, are both seen by the rest of column 6 in box 2 and of column 4 in box 5.
        techniques._turbot_fish,
        rows(
            *(".23.45678", ".........", "........."),
            *(".........", ".3456.782"),
        ),
        "turbot fish",
        "",
        "R2C6:1 R3C6:1 R4C4:1 R6C4:1",
        "In row 1, a 1 can only go in R1C1 or R1C4. In row 5, it can only go in R5C1 or R5C6. "
        "R1C1 and R5C1 are both in column 1, so at least one of them is not 1. That means R1C4 "
        "or R5C6 is 1, so no cell that shares a row, column or box with each of them can be 1: "
        "rule out 1 at R2C6, R3C6, R4C4 and R6C4.",
        id="turbot fish, skyscraper",
    ),
]


@pytest.mark.parametrize(
    ("technique", "board", "name", "placements", "eliminations", "reason"), EXAMPLES
)
def test_technique_on_a_hand_checked_board(
    technique: Callable[[techniques._Grid], Step | None],
    board: Board,
    name: str,
    placements: str,
    eliminations: str,
    reason: str,
) -> None:
    assert not board.conflicts()
    step = technique(techniques._Grid(board))
    assert step is not None
    assert step.technique == name
    assert set(step.placements) == pairs(placements)
    assert set(step.eliminations) == pairs(eliminations)
    assert step.reason == reason


@pytest.mark.parametrize("technique", techniques._TECHNIQUES)
def test_technique_finds_nothing_on_an_empty_board(
    technique: Callable[[techniques._Grid], Step | None],
) -> None:
    assert technique(techniques._Grid(rows())) is None


def test_x_wing_in_columns() -> None:
    # Columns 1 and 5 are blank only at their ends. The other 1s are in columns 2, 4 and 7, and
    # the one in box 3 also clears R1C8 and R1C9.
    board = rows(
        *(".........", "2...3.1..", "3...4...."),
        *("41..5....", "5..16....", "6...7...."),
        *("7...8....", "8...2....", "........."),
    )
    assert not board.conflicts()
    step = techniques._x_wing(techniques._Grid(board))
    assert step is not None
    assert set(step.eliminations) == pairs("R1C3:1 R1C6:1 R9C3:1 R9C6:1 R9C8:1 R9C9:1")
    assert step.reason.startswith(
        "In columns 1 and 5, a 1 can only go in rows 1 and 9. Those two columns must use one row "
        "each, so no other cell in rows 1 and 9 can be 1: "
    )


def test_naked_single_does_not_claim_more_than_the_board_shows() -> None:
    grid = techniques._Grid(rows("12345...."))
    grid.apply(Step("", "hard", (), ((at("R1C9"), 6), (at("R1C9"), 7), (at("R1C9"), 8)), ""))
    step = techniques._naked_single(grid)
    assert step is not None
    assert step.reason == "R1C9 must be 9: every other digit has been ruled out there."


@pytest.mark.parametrize(
    ("line", "difficulty"),
    [(EASY, "easy"), (MEDIUM, "medium"), (HARD, "hard"), (HARDEST, "expert")],
    ids=["easy", "medium", "hard", "hardest"],
)
def test_difficulty(line: str, difficulty: str) -> None:
    explanation = explain(Board.parse(line))
    assert explanation.difficulty == difficulty
    assert explanation.finished == (difficulty != "expert")


def check(board: Board, explanation: Explanation) -> None:
    """Replay an explanation with separate bookkeeping, checking each step against the solution."""
    solution = solve(board).solutions[0].cells
    cells = list(board.cells)
    removed: set[tuple[int, int]] = set()

    def candidates(cell: int) -> set[int]:
        if cells[cell]:
            return set()
        seen = {cells[peer] for unit in UNITS if cell in unit for peer in unit}
        return {d for d in range(1, 10) if d not in seen and (cell, d) not in removed}

    def has_single() -> bool:
        left = [candidates(cell) for cell in range(81)]
        places = [sum(digit in left[c] for c in unit) for unit in UNITS for digit in range(1, 10)]
        return 1 in places or any(len(options) == 1 for options in left)

    for step in explanation.steps:
        assert bool(step.placements) != bool(step.eliminations)
        assert (step.level == "easy") == bool(step.placements)
        assert step.level == "easy" or not has_single()
        for cell, digit in step.placements:
            assert digit in candidates(cell)
            assert solution[cell] == digit
            cells[cell] = digit
        for cell, digit in step.eliminations:
            assert digit in candidates(cell)
            assert solution[cell] != digit
            removed.add((cell, digit))

    assert explanation.finished == (tuple(cells) == solution)
    if explanation.finished:
        levels = [step.level for step in explanation.steps]
        assert explanation.difficulty == max(levels, key=LEVELS.index)
    else:
        assert explanation.difficulty == "expert"
        assert not has_single()


@pytest.mark.parametrize("start", range(0, 200, 50))
def test_every_step_agrees_with_the_solution(start: int) -> None:
    lines = CORPUS[start : start + 50]
    assert len(lines) == 50
    for line in lines:
        board = Board.parse(line)
        explanation = explain(board)
        check(board, explanation)
        assert hint(board) == (explanation.steps[0] if explanation.steps else None)


def check_generated_hard_puzzles(seeds: Iterable[int]) -> set[str]:
    """Check hard puzzles, which the corpus has few of. Returns the techniques they used."""
    used: set[str] = set()
    for seed in seeds:
        board = generate(seed=seed, difficulty="hard")
        explanation = explain(board)
        check(board, explanation)
        assert explanation.difficulty == "hard"
        used |= {step.technique for step in explanation.steps}
    return used


def test_every_step_of_a_hard_puzzle_agrees_with_the_solution() -> None:
    board = Board.parse(HARD)
    check(board, explain(board))
    assert {"xy-wing", "turbot fish"} <= check_generated_hard_puzzles(range(12))


@pytest.mark.slow
@pytest.mark.parametrize("start", range(1000, 1100, 25))
def test_every_step_of_many_hard_puzzles_agrees_with_the_solution(start: int) -> None:
    check_generated_hard_puzzles(range(start, start + 25))


def test_hint_that_only_removes_candidates_explains_itself() -> None:
    step = hint(Board.parse(STARTS_WITH_POINTING))
    assert step is not None
    assert step.placements == ()
    assert step.reason == (
        "In box 7, a 3 can only go in R7C1 or R7C3. Both are in row 7, so no other cell there "
        "can be 3: rule out 3 at R7C7 and R7C8."
    )


def test_no_hint_when_no_technique_helps() -> None:
    assert hint(Board.parse(HARDEST)) is None


def test_complete_board_needs_no_steps() -> None:
    board = solve(Board.parse(EASY)).solutions[0]
    assert hint(board) is None
    assert explain(board) == Explanation((), "easy", True)


@pytest.mark.parametrize("function", [explain, hint])
@pytest.mark.parametrize(
    ("board", "message"),
    [
        (rows("5.......5"), r"invalid: 2 5s in row 1 \(R1C1, R1C9\)"),
        (rows("12345678.", "........9"), "unsolvable"),
        (rows(), "ambiguous"),
    ],
    ids=["invalid", "unsolvable", "ambiguous"],
)
def test_improper_puzzles_are_refused(
    function: Callable[[Board], object], board: Board, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        function(board)
