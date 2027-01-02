import pytest

from snapdoku.board import Board, BoardError, cell_name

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
        Board.parse(EASY).to_grid(),
    ],
)
def test_parse_accepts_every_documented_format(text: str) -> None:
    assert Board.parse(text).to_line() == EASY


def test_parse_keeps_completely_empty_spreadsheet_rows() -> None:
    rows = ["\t" * 8] * 9
    rows[4] = "\t" * 4 + "7" + "\t" * 4
    assert Board.parse("\n".join(rows)).to_line() == "0" * 40 + "7" + "0" * 40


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
