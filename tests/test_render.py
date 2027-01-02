import io
import re
from collections.abc import Callable, Iterator
from typing import Literal

import pytest

from snapdoku import render
from snapdoku.board import Board
from snapdoku.render import Console, Editor, Key, Playback, Screen, Style, decode_keys
from snapdoku.solver import TraceEvent

EASY = "530070000600195000098000060800060003400803001700020006060000280000419005000080079"
BOARD = Board.parse(EASY)
SPREADSHEET_ROWS = ["\t".join(EASY[i : i + 9]).replace("0", "") for i in range(0, 81, 9)]
HIDE, SHOW = "\x1b[?25l", "\x1b[?25h"


class Terminal(io.StringIO):
    """A stream that says it is a terminal."""

    def __init__(self, encoding: str = "utf-8") -> None:
        super().__init__()
        self._encoding = encoding

    @property
    def encoding(self) -> str:  # type: ignore[override]
        return self._encoding

    def isatty(self) -> bool:
        return True


@pytest.fixture(autouse=True)
def ansi_works(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand in for the Windows console call, which needs a real console."""
    monkeypatch.setattr(render, "_enable_ansi", lambda stream: True)
    monkeypatch.setenv("COLUMNS", "80")
    monkeypatch.setenv("LINES", "24")


def plain(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)


# Drawing


def test_ascii_grid_can_be_parsed_back() -> None:
    lines = render.draw_grid(BOARD.cells)
    assert lines[:2] == ["+-------+-------+-------+", "| 5 3 . | . 7 . | . . . |"]
    assert Board.parse("\n".join(lines)) == BOARD


def test_box_grid_lines_up() -> None:
    lines = render.draw_grid(BOARD.cells, box=True)
    assert lines[0] == "┌───────┬───────┬───────┐"
    assert len(lines) == 13
    assert {len(line) for line in lines} == {render.GRID_WIDTH}
    assert Board.parse("\n".join(lines)) == BOARD


def test_colour_changes_no_characters() -> None:
    coloured = render.draw_grid(BOARD.cells, {2: Style.GUESS}, colour=True, cursor=4)
    assert plain("\n".join(coloured)) == "\n".join(render.draw_grid(BOARD.cells, cursor=4))


def test_cursor_and_conflicts_show_without_colour() -> None:
    cells = (5, 5, *(0,) * 79)
    assert render.draw_grid(cells, cursor=0, flagged={0, 1})[1].startswith("|[5]5!. |")
    assert "!" not in "".join(render.draw_grid(cells, colour=True, flagged={0, 1}))


@pytest.mark.parametrize("cell", range(81))
def test_cursor_is_drawn_around_its_own_cell(cell: int) -> None:
    cells = [0] * 81
    cells[cell] = 7
    drawn = "\n".join(render.draw_grid(cells, cursor=cell))
    assert drawn.count("[7]") == 1
    assert len(drawn.splitlines()[1]) == render.GRID_WIDTH


# Console


def test_console_uses_everything_a_modern_terminal_has() -> None:
    console = Console(Terminal(), env={})
    assert (console.live, console.colour, console.box) == (True, True, True)


@pytest.mark.parametrize("value", ["1", "0", "false"])
def test_no_color_turns_off_colour_only(value: str) -> None:
    console = Console(Terminal(), env={"NO_COLOR": value})
    assert (console.live, console.colour, console.box) == (True, False, True)


def test_empty_no_color_does_not_count() -> None:
    assert Console(Terminal(), env={"NO_COLOR": ""}).colour


def test_pipes_get_plain_ascii() -> None:
    console = Console(io.StringIO(), env={})
    assert (console.live, console.colour, console.box) == (False, False, False)


def test_dumb_terminal_gets_no_escape_codes() -> None:
    console = Console(Terminal(), env={"TERM": "dumb"})
    assert (console.live, console.colour) == (False, False)


@pytest.mark.parametrize(
    ("encoding", "box"), [("cp1252", False), ("ascii", False), ("cp437", True), ("cp850", True)]
)
def test_box_characters_depend_on_the_encoding(encoding: str, box: bool) -> None:
    console = Console(Terminal(encoding), env={})
    assert console.box is box
    "\n".join(console.grid(BOARD.cells)).encode(encoding)


def test_console_that_rejects_ansi_is_not_live(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(render, "_enable_ansi", lambda stream: False)
    console = Console(Terminal(), env={})
    assert (console.live, console.colour) == (False, False)


def test_has_room(monkeypatch: pytest.MonkeyPatch) -> None:
    console = Console(Terminal(), env={})
    assert console.has_room()
    monkeypatch.setenv("LINES", "12")
    assert not console.has_room()


# Screen


def test_screen_redraws_over_the_last_frame() -> None:
    out = Terminal()
    with Screen(out) as screen:
        screen.draw(["one", "two"])
        assert "\x1b[2A" not in out.getvalue()
        screen.draw(["three"])
        assert "\x1b[2A\rthree\x1b[K\n\x1b[J" in out.getvalue()
    assert out.getvalue().endswith(SHOW)


def test_screen_cuts_lines_that_would_wrap() -> None:
    out = Terminal()
    with Screen(out) as screen:
        screen.draw(["x" * 200])
    assert out.getvalue().count("x") == 79


def test_screen_restores_the_cursor_when_a_write_is_interrupted() -> None:
    class Interrupted(Terminal):
        def flush(self) -> None:
            if HIDE in self.getvalue() and SHOW not in self.getvalue():
                raise KeyboardInterrupt

    out = Interrupted()
    with pytest.raises(KeyboardInterrupt), Screen(out) as screen:
        screen.draw(["one"])
    assert out.getvalue().endswith(SHOW)


# Playback


def test_short_solves_show_every_step() -> None:
    schedule = render.plan_playback(51, speed=20)
    assert schedule.steps == tuple(range(51))
    assert schedule.delay == pytest.approx(1 / 20)
    assert not schedule.skipping


def test_nothing_to_play() -> None:
    assert render.plan_playback(0, speed=20).steps == ()


@pytest.mark.parametrize("speed", [1, 7.5, 20, 30, 45, 200, 1000])
@pytest.mark.parametrize("total", [1, 2, 29, 31, 599, 600, 601, 5_000, 2_000_000])
def test_playback_is_never_long_and_always_ends_on_the_last_step(total: int, speed: float) -> None:
    schedule = render.plan_playback(total, speed)
    steps = schedule.steps
    assert steps[0] == 0
    assert steps[-1] == total - 1
    assert list(steps) == sorted(set(steps))
    assert len(steps) * schedule.delay <= render.LONGEST_SECONDS + 2 * schedule.delay
    # Nothing is hurried unless it has to be.
    assert bool(schedule.skipping) == (total / speed > render.LONGEST_SECONDS)


def test_long_solves_start_and_finish_at_normal_speed() -> None:
    steps = render.plan_playback(50_000, speed=20).steps
    assert steps[:200] == tuple(range(200))
    assert steps[-200:] == tuple(range(49_800, 50_000))


Kind = Literal["given", "single", "guess", "backtrack", "solved"]


def event(kind: Kind, filled: dict[int, int], cell: int | None = None) -> TraceEvent:
    cells = list(BOARD.cells)
    for where, digit in filled.items():
        cells[where] = digit
    return TraceEvent(kind, tuple(cells), cell, filled.get(cell) if cell is not None else None)


def test_playback_colours_each_kind_differently() -> None:
    playback = Playback(BOARD)
    assert set(playback.styles().values()) == {Style.GIVEN}

    playback.apply(event("single", {2: 4}, 2))
    playback.apply(event("guess", {2: 4, 3: 2}, 3))
    playback.apply(event("single", {2: 4, 3: 2, 5: 6}, 5))
    styles = playback.styles()
    assert [styles[c] for c in (0, 2, 3, 5)] == [
        Style.GIVEN,
        Style.DEDUCED,
        Style.GUESS,
        Style.DEDUCED,
    ]
    assert playback.caption == "Deduce R1C6 = 6"

    playback.apply(event("backtrack", {2: 4}, 3))
    assert playback.styles()[3] == Style.BACKTRACK
    assert 5 not in playback.styles()

    # The same digit can come back, this time for a reason.
    playback.apply(event("single", {2: 4, 3: 2}, 3))
    assert playback.styles()[3] == Style.DEDUCED

    colours = [Style.GIVEN, Style.DEDUCED, Style.GUESS, Style.BACKTRACK]
    assert len({style.value for style in colours}) == 4


def test_playback_accepts_events_without_a_cell() -> None:
    playback = Playback(BOARD)
    playback.apply(event("guess", {2: 4}, 2))
    playback.apply(event("backtrack", {}))
    assert playback.caption == "Dead end, take back"
    assert 2 not in playback.styles()


def fake_trace(board: Board) -> Iterator[TraceEvent]:
    yield event("given", {}, None)
    yield event("guess", {2: 1}, 2)
    yield event("backtrack", {}, 2)
    yield event("single", {2: 4}, 2)
    yield event("solved", {2: 4})


def test_play_draws_each_step_and_returns_the_last_board() -> None:
    out = Terminal()
    now = 0.0
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        nonlocal now
        waits.append(seconds)
        now += seconds

    shown = render.play(BOARD, fake_trace, Console(out, env={}), 10, sleep, lambda: now)
    assert shown[2] == 4
    text = plain(out.getvalue())
    assert text.count("┌") == 5  # the puzzle, then four steps
    for caption in ("Guess R1C3 = 1", "Dead end, take back R1C3", "Deduce R1C3 = 4", "Step 4 of 4"):
        assert caption in text
    assert waits == [pytest.approx(0.1)] * 4
    assert out.getvalue().endswith(SHOW)


def test_play_makes_up_for_time_spent_drawing() -> None:
    # Every look at the clock costs 30 ms here, except that waits also pass the time.
    now = 0.0
    waits: list[float] = []

    def clock() -> float:
        nonlocal now
        now += 0.03
        return now

    def sleep(seconds: float) -> None:
        nonlocal now
        waits.append(seconds)
        now += seconds

    render.play(BOARD, fake_trace, Console(Terminal(), env={}), 10, sleep, clock)
    assert waits == [pytest.approx(0.07)] * 4


def test_play_restores_the_cursor_on_ctrl_c() -> None:
    def interrupt(seconds: float) -> None:
        raise KeyboardInterrupt

    out = Terminal()
    with pytest.raises(KeyboardInterrupt):
        render.play(BOARD, fake_trace, Console(out, env={}), 10, interrupt)
    assert out.getvalue().index(HIDE) < out.getvalue().index(SHOW)
    assert out.getvalue().endswith(SHOW)


def test_play_without_colour_writes_no_colour_codes() -> None:
    out = Terminal()
    render.play(BOARD, fake_trace, Console(out, env={"NO_COLOR": "1"}), 10, lambda s: None)
    assert set(re.findall(r"\x1b\[[0-9;]*m", out.getvalue())) == {"\x1b[0m"}


# Keys


@pytest.mark.parametrize(
    ("burst", "names"),
    [
        ("\x1b[A\x1b[B\x1b[C\x1b[D", ["up", "down", "right", "left"]),
        ("\x1bOA\x1bOH\x1bOF", ["up", "home", "end"]),
        ("\x1b[3~\x1b[1~\x1b[4~", ["delete", "home", "end"]),
        ("\x7f\b", ["backspace", "backspace"]),
        ("\r", ["enter"]),
        ("\n", ["enter"]),
        ("\r\n", ["enter"]),
        ("\x1b", ["escape"]),
        ("\x03", ["interrupt"]),
        ("\x1b[15~\x1b[1;5C\x01", []),  # F5, Ctrl+Right and Ctrl+A do nothing
        ("5\r", ["text", "enter"]),
        ("", []),
    ],
)
def test_decode_keys(burst: str, names: list[str]) -> None:
    assert [key.name for key in decode_keys(burst)] == names


def test_decode_pastes() -> None:
    assert decode_keys("\x1b[200~53\r7\x1b[201~\x1b[A") == [Key("paste", "53\r7"), Key("up")]
    assert decode_keys(f"\x1b[200~{EASY}") == [Key("paste", EASY)]  # the end never came
    rows = "\r".join(EASY[i : i + 9] for i in range(0, 81, 9)) + "\r"
    assert decode_keys(rows) == [Key("paste", rows)]
    assert decode_keys("53") == [Key("text", "5"), Key("text", "3")]
    for short in ("5\t\t7", "5,,7", "53\r6"):
        assert decode_keys(short) == [Key("paste", short)]
    assert [key.name for key in decode_keys("5\r")] == ["text", "enter"]


def feed(characters: str) -> tuple[Callable[[], str], Callable[[float], bool]]:
    left = list(characters)
    return lambda: left.pop(0), lambda seconds: bool(left)


def test_windows_keys() -> None:
    burst = render.read_windows_burst(*feed("\xe0H\xe0P\xe0M\xe0K\x00G\xe0O\xe0S\xe0\x865\r"))
    assert [key.name for key in decode_keys(burst)] == [
        *("up", "down", "right", "left", "home", "end", "delete", "text", "enter"),
    ]


def test_a_paste_delivered_in_pieces_is_kept_together() -> None:
    # Each character comes 100 ms after the last, as if the computer were busy.
    pasted = "\r\n".join(EASY[i : i + 9] for i in range(0, 81, 9))
    left = list(pasted)
    burst = render.read_windows_burst(
        lambda: left.pop(0), lambda seconds: bool(left) and (seconds > 0.1 or len(left) > 79)
    )
    assert decode_keys(burst) == [Key("paste", pasted)]
    # A single key must not wait that long.
    assert render.read_windows_burst(*feed("5")) == "5"
    assert render._quiet_seconds("5") == render._quiet_seconds("\x1b[A") < 0.05


def test_unix_burst_joins_split_characters_and_waits_for_the_end_of_a_paste() -> None:
    chunks = [b"\x1b[200~5", b"\xc3", b"\xa9\x1b[201~"]
    waits: list[float] = []

    def waiting(seconds: float) -> bool:
        waits.append(seconds)
        return bool(chunks)

    assert render.read_unix_burst(lambda: chunks.pop(0), waiting) == "\x1b[200~5é\x1b[201~"
    assert waits[0] > waits[-1]


def test_unix_burst_reports_a_closed_terminal() -> None:
    with pytest.raises(EOFError):
        render.read_unix_burst(lambda: b"", lambda seconds: False)


# Editor


def typed(*keys: str) -> Editor:
    editor = Editor()
    for burst in keys:
        for key in decode_keys(burst):
            editor.press(key)
    return editor


UP, DOWN, RIGHT, LEFT, HOME, END = (f"\x1b[{code}" for code in "ABCDHF")


def test_typing_a_whole_puzzle_one_key_at_a_time() -> None:
    editor = typed(*EASY.replace("0", " "))
    assert editor.board() == BOARD
    assert editor.cursor == 80


@pytest.mark.parametrize("blank", list("0._* "))
def test_every_way_to_leave_a_blank(blank: str) -> None:
    editor = typed("5", LEFT, blank)
    assert editor.board() == Board((0,) * 81)
    assert editor.cursor == 1


def test_arrows_wrap() -> None:
    assert typed(UP).cursor == 72
    assert typed(UP, DOWN).cursor == 0
    assert typed(LEFT).cursor == 80
    assert typed(LEFT, RIGHT).cursor == 0
    assert typed(DOWN, RIGHT, RIGHT, HOME).cursor == 9
    assert typed(DOWN, END).cursor == 17


def test_backspace_after_typing_removes_what_was_typed() -> None:
    editor = typed("1", "2", "3", "\x7f", "\x7f")
    assert editor.cells[:3] == [1, 0, 0]
    assert editor.cursor == 1


def test_backspace_after_moving_clears_the_cell_under_the_cursor() -> None:
    editor = typed("1", "2", LEFT, LEFT, "\x7f")
    assert editor.cells[:2] == [0, 2]
    # Typing over the first of two digits, then taking it back, leaves the second alone.
    editor = typed("1", "2", LEFT, LEFT, "3", "\x7f")
    assert editor.cells[:2] == [0, 2]


def test_backspace_and_delete_at_the_ends() -> None:
    assert typed("\x7f").cursor == 0
    assert typed(LEFT, "7", "\x7f").cells[80] == 0
    assert typed("7", LEFT, "\x1b[3~").cells[0] == 0


def test_other_characters_are_ignored() -> None:
    editor = typed("x", "é", "²", "٣")
    assert editor.cells == [0] * 81
    assert editor.cursor == 0


@pytest.mark.parametrize("newline", ["\n", "\r", "\r\n"])
@pytest.mark.parametrize("box", [False, True])
def test_pasting_a_whole_grid_replaces_everything(newline: str, box: bool) -> None:
    drawn = newline.join(render.draw_grid(BOARD.cells, box=box))
    editor = typed("9", "9", DOWN, f"\x1b[200~{drawn}\x1b[201~")
    assert editor.board() == BOARD


def test_spreadsheet_paste_preserves_empty_cells() -> None:
    editor = typed("9", DOWN, "\r\n".join(SPREADSHEET_ROWS))
    assert editor.board() == BOARD
    assert editor.cursor == 0
    assert editor.message == ""


def test_malformed_spreadsheet_does_not_fall_back_to_typing_digits() -> None:
    rows = SPREADSHEET_ROWS.copy()
    rows[0] = rows[0][:-1]  # One missing blank cell.
    editor = typed("7", "\n".join(rows))
    assert editor.board().to_line() == "7" + "0" * 80
    assert editor.cursor == 1
    assert "Cannot paste" in editor.message and "line 1" in editor.message


def test_short_tabbed_paste_does_not_slide_digits_left() -> None:
    editor = typed("5\t\t7")
    assert editor.cells == [0] * 81
    assert "Cannot paste" in editor.message


def test_pasting_part_of_a_grid_fills_from_the_cursor() -> None:
    editor = typed(DOWN, "\x1b[200~12\n345678912\n3\x1b[201~")
    assert editor.board().to_line()[9:28] == "120000000" + "345678912" + "3"


def paste(text: str, *before: str) -> Editor:
    return typed(*before, f"\x1b[200~{text}\x1b[201~")


@pytest.mark.parametrize(
    "text",
    [
        "\n120000000\r\n345678912\r\n",
        "120000000345678912",
        "1 2 . | . . . | . . .\n------+-------+------\n3 4 5 | 6 7 8 | 9 1 2",
        "┌───────┬───────┬───────┐\n│ 1 2 . │ . . . │ . . . │\n│ 3 4 5 │ 6 7 8 │ 9 1 2 │",
        "1 2 0  0 0 0  0 0 0\n  345  678  912",
        "1\t2\t0\t0\t0\t0\t0\t0\t0\n3\t4\t5\t6\t7\t8\t9\t1\t2",
    ],
)
def test_pasting_rows_with_every_blank_written(text: str) -> None:
    editor = paste(text, DOWN)
    assert editor.board().to_line() == "0" * 9 + "120000000" + "345678912" + "0" * 54
    assert editor.message == ""


def test_pasting_from_the_middle_of_a_row() -> None:
    assert paste("507", RIGHT).board().to_line()[:9] == "050700000"
    # The end of one row and then a whole one, as selected in a terminal.
    editor = paste("12\n345678912", END, LEFT)
    assert editor.board().to_line()[:18] == "000000012" + "345678912"


@pytest.mark.parametrize(
    ("text", "before", "message"),
    [
        ("53  7", (), "Write 0"),
        ("53 7", (), "Write 0"),
        ("  7", (), "Write 0"),
        ("5,,7", (), "Write 0"),
        ("| 5 | 3 |   | 7 |", (), "Write 0"),
        ("53--7----", (), "Write 0"),
        ("530070000\n---------\n098000060", (), "Write 0"),
        ("530070000\n\n098000060", (), "Write 0"),
        ("\t\t\n1\t2\t3", (), "Write 0"),
        ("\n".join(["53070000", *(EASY[i : i + 9] for i in range(9, 81, 9))]), (), "found 80"),
        (EASY[:80], (), "one row on each line"),
        ("123\n456", (RIGHT,), "first column"),
        ("1234", (END,), "does not fit"),
        ("12\n34", (UP,), "does not fit"),
    ],
)
def test_pasting_something_unclear_changes_nothing(
    text: str, before: tuple[str, ...], message: str
) -> None:
    editor = paste(text, "7", LEFT, *before)
    assert editor.board().to_line() == "7" + "0" * 80
    assert editor.cursor == typed("7", LEFT, *before).cursor
    assert message in editor.message


def test_pasting_something_else_changes_nothing_and_says_why() -> None:
    editor = typed("7", "\x1b[200~hello world\x1b[201~")
    assert editor.board().to_line().count("0") == 80
    assert "'h'" in editor.message
    editor.press(Key("right"))
    assert editor.message == ""


def test_conflicts_show_as_they_are_typed() -> None:
    editor = typed("5", "5")
    assert editor.conflicts() == {0, 1}
    lines = editor.frame(Console(Terminal(), env={}))
    red = f"\x1b[{Style.CONFLICT.value}m5"
    assert lines[1].count(red) == 2
    assert "2 5s in row 1 (R1C1, R1C2)" in lines
    editor.press(Key("backspace"))
    assert editor.conflicts() == set()


def test_edit_returns_the_board_once_it_passes_the_check() -> None:
    bursts = iter(["5", "\r", EASY, "\r"])
    asked: list[Board] = []

    def check(board: Board) -> str | None:
        asked.append(board)
        return None if board == BOARD else "Not that one."

    out = Terminal()
    assert render.edit(lambda: next(bursts), Console(out, env={}), check) == BOARD
    assert len(asked) == 2
    assert "Not that one." in out.getvalue()
    assert out.getvalue().endswith(SHOW)


def test_edit_can_be_left() -> None:
    out = Terminal()
    assert render.edit(lambda: "\x1b", Console(out, env={}), lambda board: None) is None
    with pytest.raises(KeyboardInterrupt):
        render.edit(lambda: "\x03", Console(out, env={}), lambda board: None)
    assert out.getvalue().endswith(SHOW)


def test_the_frames_fit_the_room_we_ask_for() -> None:
    console = Console(Terminal(), env={})
    lines = Editor().frame(console)
    assert len(lines) < render._FRAME_HEIGHT
    assert max(len(plain(line)) for line in lines) < render._FRAME_WIDTH
