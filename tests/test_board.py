import pytest

from snapdoku.board import Board, BoardError, cell_name
from snapdoku.solver import solve

EASY = "530070000600195000098000060800060003400803001700020006060000280000419005000080079"
ROWS = [EASY[i : i + 9] for i in range(0, 81, 9)]


@pytest.mark.parametrize(
    "text",
    [
        EASY,
        "\n".join(ROWS),
        "\r\n".join(ROWS) + "\r\n",
        EASY.replace("0", "."),
        EASY.replace("0", "_"),
        EASY.replace("0", "*"),
        "\n".join(",".join(row) for row in ROWS),
        "\n".join(", ".join(row) + "," for row in ROWS),
        "\n".join(",".join(row).replace("0", "") for row in ROWS),
        ",".join(EASY),
        "\n".join("\t".join(row) for row in ROWS),
        "\r\n".join("\t".join(row).replace("0", "") for row in ROWS),
        "\n".join("\t".join(row).replace("0", "") + "\t" for row in ROWS),
        "\n".join(f"\t{row[:3]}\t{row[3:6]}\t{row[6:]}" for row in ROWS),
        "\n".join("\t\t".join("\t".join(row[i : i + 3]) for i in (0, 3, 6)) for row in ROWS),
        "\n".join(EASY[i : i + 40] for i in range(0, 81, 40)),
        Board.parse(EASY).to_grid(),
    ],
)
def test_parse_accepts_every_documented_format(text: str) -> None:
    assert Board.parse(text).to_line() == EASY


def test_parse_keeps_completely_empty_spreadsheet_rows() -> None:
    rows = ["\t" * 8] * 9
    rows[4] = "\t" * 4 + "7" + "\t" * 4
    assert Board.parse("\n".join(rows)).to_line() == "0" * 40 + "7" + "0" * 40


def test_parse_reads_spreadsheets_with_space_or_lines_between_boxes() -> None:
    rows = ["\t".join(row) for row in ROWS]
    for gap in ("", "\t" * 8):
        text = "\n".join([*rows[:3], gap, *rows[3:6], gap, *rows[6:]])
        assert Board.parse(text).to_line() == EASY
        assert Board.parse(text.replace("0", "")).to_line() == EASY
    lined = ["\t".join([*row[:3], "|", *row[3:6], "|", *row[6:]]) for row in ROWS]
    assert Board.parse("\n".join(lined)).to_line() == EASY
    assert Board.parse("\r\n".join(lined).replace("0", "")).to_line() == EASY


CSV = [",".join(row).replace("0", "") for row in ROWS]
TABS = [row.replace(",", "\t") for row in CSV]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        # These all add up to 81, so only the lengths of the lines show that digits would move.
        ("\n".join(["5,3,,7,,,,", "6,,,1,9,5,,,,2", *CSV[2:]]), "9 cells at line 1, not 8"),
        ("\n".join(["53007000", CSV[1], "0" + ROWS[2], *CSV[3:]]), "Line 2 does not start"),
        ("\n".join(["5 3\t\t7 0 0 0 0 0 0", *TABS[1:]]), "9 cells at line 1, not 10"),
        # The tabs at the end of each line are gone.
        ("\n".join(row.rstrip() for row in TABS), "9 cells at line 1, not 5"),
        ("\r\n".join(row.rstrip() for row in TABS), "9 cells at line 1, not 5"),
        # An empty column is not always space between boxes. Here the first column has row numbers.
        ("\n".join(f"{row}\t1\t2\t\t4\t5\t6\t7\t8\t9" for row in range(1, 10)), "at line 1"),
        ("\n".join(TABS[:8]), "81 cells, but found 72"),
        (EASY.replace("0", " "), "81 cells, but found 30"),
    ],
)
def test_parse_refuses_rows_with_missing_blanks(text: str, message: str) -> None:
    with pytest.raises(BoardError, match=message) as refused:
        Board.parse(text)
    assert str(refused.value).endswith("Write 0 for each blank.")


def test_parse_names_the_bad_character_and_where_it_is() -> None:
    rows = ROWS.copy()
    rows[2] = "09x000060"
    with pytest.raises(BoardError, match="'x' at line 3, column 3"):
        Board.parse("\n".join(rows))
    with pytest.raises(BoardError, match="'x' at line 3, column 5"):
        Board.parse("\n".join(",".join(row) for row in rows))


@pytest.mark.parametrize("text", ["", EASY[:-1], EASY + "1", "٣" + EASY[1:]])
def test_parse_rejects_wrong_sizes_and_other_numerals(text: str) -> None:
    with pytest.raises(BoardError):
        Board.parse(text)


def test_from_rows() -> None:
    rows = [[int(char) for char in row] for row in ROWS]
    assert Board.from_rows(rows).to_line() == EASY
    with pytest.raises(BoardError):
        Board.from_rows(rows[:8])
    with pytest.raises(BoardError):
        Board.from_rows([*rows[:8], [1, 2]])


@pytest.mark.parametrize("cells", [(0,) * 80, (0,) * 80 + (10,), (0,) * 80 + (-1,)])
def test_board_checks_its_cells(cells: tuple[int, ...]) -> None:
    with pytest.raises(BoardError):
        Board(cells)


class Whole:
    """An integer of another type, as NumPy has."""

    def __init__(self, value: int) -> None:
        self.value = value

    def __index__(self) -> int:
        return self.value


def test_board_turns_other_integers_into_int() -> None:
    plain = Board.parse(EASY)
    for cells in (tuple(Whole(int(char)) for char in EASY), [int(char) for char in EASY]):
        board = Board(cells)
        assert type(board.cells) is tuple
        assert {type(digit) for digit in board.cells} == {int}
        assert board == plain
        assert hash(board) == hash(plain)
    assert type(Board((True, *(0,) * 80)).cells[0]) is int


@pytest.mark.parametrize("dtype", ["int64", "uint8"])
def test_board_from_a_numpy_array_can_be_solved(dtype: str) -> None:
    np = pytest.importorskip("numpy")
    flat = np.array([int(char) for char in EASY], dtype=dtype)
    plain = Board.parse(EASY)
    for board in (Board.from_rows(flat.reshape(9, 9)), Board(flat)):
        assert board == plain
        assert hash(board) == hash(plain)
        assert solve(board) == solve(plain)


@pytest.mark.parametrize("value", [5.0, "5", None, 10, -1, Whole(10)])
def test_board_names_the_cell_that_is_not_a_digit(value: object) -> None:
    with pytest.raises(BoardError, match=r"^R4C7 must be an integer from 0 to 9, not "):
        Board((*(0,) * 33, value, *(0,) * 47))


def test_conflicts_finds_rows_columns_and_boxes() -> None:
    assert Board.parse(EASY).conflicts() == ()

    pair = Board((0,) * 79 + (5, 5)).conflicts()
    assert [(c.unit, c.digit, c.cells) for c in pair] == [
        ("row 9", 5, (79, 80)),
        ("box 9", 5, (79, 80)),
    ]
    assert str(pair[0]) == "2 5s in row 9 (R9C8, R9C9)"

    column = Board((7, *(0,) * 71, 7, *(0,) * 8)).conflicts()
    assert [c.unit for c in column] == ["column 1"]


def test_to_grid() -> None:
    lines = Board.parse(EASY).to_grid().splitlines()
    assert lines[0] == "5 3 . | . 7 . | . . ."
    assert lines[3] == "------+-------+------"
    assert len(lines) == 11


def test_cell_name() -> None:
    assert [cell_name(cell) for cell in (0, 33, 80)] == ["R1C1", "R4C7", "R9C9"]
