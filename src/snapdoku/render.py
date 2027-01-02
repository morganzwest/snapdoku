"""Drawing grids in a terminal, animating a solve, and the interactive editor.

State (`Editor`, `Playback`), key decoding (`decode_keys`) and drawing (`draw_grid`) know nothing
about the terminal. `Console`, `Screen` and `open_keyboard` are the only parts that touch it.
"""

from __future__ import annotations

import codecs
import os
import re
import shutil
import sys
import time
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from types import TracebackType
from typing import Final, Literal, TextIO

from snapdoku.board import Board, BoardError, cell_name
from snapdoku.solver import TraceEvent

# Grid drawing ---------------------------------------------------------------------------------


class Style(Enum):
    """Why a cell looks the way it does. Values are ANSI colour codes."""

    GIVEN = "1"
    DEDUCED = "36"
    GUESS = "1;33"
    BACKTRACK = "1;97;41"
    CONFLICT = "1;4;31"
    CORRECTED = "1;35"
    DOUBTFUL = "1;30;43"
    BLANK = "2"


@dataclass(frozen=True, slots=True)
class _Lines:
    top: tuple[str, str, str]
    middle: tuple[str, str, str]
    bottom: tuple[str, str, str]
    across: str
    down: str


_BOX = _Lines(("┌", "┬", "┐"), ("├", "┼", "┤"), ("└", "┴", "┘"), "─", "│")
_ASCII = _Lines(("+", "+", "+"), ("+", "+", "+"), ("+", "+", "+"), "-", "|")
_BOX_CHARACTERS = "┌┬┐├┼┤└┴┘─│"

GRID_WIDTH: Final = 25


def paint(text: str, code: str, colour: bool) -> str:
    """Wrap text in an ANSI colour code, or leave it alone when colour is off."""
    return f"\x1b[{code}m{text}\x1b[0m" if colour else text


def draw_grid(
    cells: Sequence[int],
    styles: Mapping[int, Style] | None = None,
    *,
    box: bool = False,
    colour: bool = False,
    cursor: int | None = None,
    flagged: Collection[int] = (),
) -> list[str]:
    """Draw a board as lines of text.

    `Board.parse` can read back either style of plain grid. The cursor is
    shown in brackets. When there is no colour to show them, flagged cells get exclamation marks.
    """
    lines = _BOX if box else _ASCII
    styles = styles or {}

    def rule(ends: tuple[str, str, str]) -> str:
        left, join, right = ends
        return left + join.join([lines.across * 7] * 3) + right

    def gap(left: int | None, right: int | None) -> str:
        if cursor is not None and cursor in (left, right):
            return "]" if left == cursor else "["
        if not colour and (left in flagged or right in flagged):
            return "!"
        return " "

    def digit(cell: int) -> str:
        value = cells[cell]
        style = styles.get(cell, Style.GIVEN if value else Style.BLANK)
        code = f"{style.value};7" if cell == cursor else style.value
        return paint(str(value or "."), code, colour)

    drawn = [rule(lines.top)]
    for row in range(9):
        if row in (3, 6):
            drawn.append(rule(lines.middle))
        text = lines.down
        for first in range(row * 9, row * 9 + 9, 3):
            a, b, c = first, first + 1, first + 2
            text += gap(None, a) + digit(a) + gap(a, b) + digit(b) + gap(b, c) + digit(c)
            text += gap(c, None) + lines.down
        drawn.append(text)
    drawn.append(rule(lines.bottom))
    return drawn


def beside(left: Sequence[str], right: Sequence[str], titles: tuple[str, str]) -> list[str]:
    """Put two grids next to each other under their titles."""
    space = "   "
    heading = titles[0].ljust(GRID_WIDTH) + space + titles[1]
    return [heading, *(a + space + b for a, b in zip(left, right, strict=True))]


# Terminal output ------------------------------------------------------------------------------


class Console:
    """An output stream, and what it is able to show."""

    def __init__(self, stream: TextIO, env: Mapping[str, str] | None = None) -> None:
        env = os.environ if env is None else env
        self.stream = stream
        terminal = stream.isatty()
        # Whether the cursor can be moved, which animation and the editor need.
        self.live = terminal and env.get("TERM") != "dumb" and _enable_ansi(stream)
        self.colour = self.live and not env.get("NO_COLOR")
        # Box characters are for people. Pipes and files get ASCII that `Board.parse` can read.
        self.box = terminal and _can_encode(stream, _BOX_CHARACTERS)

    def grid(
        self,
        cells: Sequence[int],
        styles: Mapping[int, Style] | None = None,
        *,
        cursor: int | None = None,
        flagged: Collection[int] = (),
    ) -> list[str]:
        """Draw a board in the best way this stream supports."""
        return draw_grid(
            cells, styles, box=self.box, colour=self.colour, cursor=cursor, flagged=flagged
        )

    def print(self, lines: str | Iterable[str]) -> None:
        """Write one or more lines."""
        text = lines if isinstance(lines, str) else "\n".join(lines)
        self.stream.write(text + "\n")

    def has_room(self) -> bool:
        """Report whether an animation or the editor fits in the window."""
        size = shutil.get_terminal_size()
        return size.columns > _FRAME_WIDTH and size.lines > _FRAME_HEIGHT


_FRAME_WIDTH = 46
_FRAME_HEIGHT = 17


def _can_encode(stream: TextIO, text: str) -> bool:
    try:
        text.encode(stream.encoding or "ascii")
    except (UnicodeEncodeError, LookupError):
        return False
    return True


class Screen:
    """A block of lines redrawn in place. Leaving it always gives the cursor back."""

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream
        self._height = 0
        self._hidden = False

    def __enter__(self) -> Screen:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._hidden:
            self._stream.write("\x1b[0m\x1b[?25h")
            self._stream.flush()

    def draw(self, lines: Sequence[str]) -> None:
        """Replace the previous frame with this one."""
        # A line that wraps would put the next redraw in the wrong place. Styled lines are short.
        width = shutil.get_terminal_size().columns - 1
        fitted = [line if "\x1b" in line else line[:width] for line in lines]
        up = f"\x1b[{self._height}A" if self._height else ""
        body = "".join(f"{line}\x1b[K\n" for line in fitted)
        # Set first, so that Ctrl+C part way through the write still restores the cursor.
        self._hidden = True
        self._stream.write(f"\x1b[?25l{up}\r{body}\x1b[J")
        self._stream.flush()
        self._height = len(lines)


# Animation ------------------------------------------------------------------------------------

DEFAULT_SPEED: Final = 20.0
LONGEST_SECONDS: Final = 30
_FRAMES_PER_SECOND = 30


@dataclass(frozen=True, slots=True)
class Schedule:
    """Which steps to draw, and how long to show each one."""

    steps: tuple[int, ...]
    delay: float
    skipping: range  # the steps passed over quickly


def plan_playback(total: int, speed: float) -> Schedule:
    """Choose which of `total` steps to draw at `speed` steps a second.

    A solve that would run past `LONGEST_SECONDS` keeps its first and last thirds of the time at
    normal speed, and fast-forwards through the middle. The last step is always drawn.
    """
    rate = min(speed, _FRAMES_PER_SECOND)
    stride = speed / rate
    frames = int(rate * LONGEST_SECONDS)
    if total <= frames * stride:
        steps = {int(i * stride) for i in range(int(total / stride) + 1)}
        skipping = range(0)
    else:
        third = frames // 3
        near = int(third * stride)
        skipping = range(near, total - near)
        middle = frames - 2 * third
        steps = {int(i * stride) for i in range(third)}
        steps |= {total - 1 - int(i * stride) for i in range(third)}
        steps |= {near + len(skipping) * i // middle for i in range(middle)}
    steps = {step for step in steps if step < total} | ({total - 1} if total else set())
    return Schedule(tuple(sorted(steps)), 1 / rate, skipping)


class Playback:
    """The board during a solve, remembering how each digit got there."""

    def __init__(self, board: Board) -> None:
        self._givens = {cell for cell, digit in enumerate(board.cells) if digit}
        self._guesses: dict[int, int] = {}
        self._failed: int | None = None
        self.cells = board.cells
        self.caption = "The puzzle"

    def apply(self, event: TraceEvent) -> None:
        """Move on by one event."""
        self.cells = event.cells
        self._failed = None
        self._guesses = {c: d for c, d in self._guesses.items() if self.cells[c] == d}
        where = "" if event.cell is None else f" {cell_name(event.cell)}"
        what = "" if event.digit is None else f" = {event.digit}"
        match event.kind:
            case "guess":
                if event.cell is not None:
                    self._guesses[event.cell] = self.cells[event.cell]
                self.caption = f"Guess{where}{what}"
            case "backtrack":
                self._failed = event.cell
                if event.cell is not None:
                    self._guesses.pop(event.cell, None)
                self.caption = f"Dead end, take back{where}{what}"
            case "single":
                if event.cell is not None:
                    self._guesses.pop(event.cell, None)
                self.caption = f"Deduce{where}{what}"
            case "solved":
                self.caption = "Solved"
            case "given":
                self.caption = "The puzzle"

    def styles(self) -> dict[int, Style]:
        """Colour each filled cell by how it was filled, and the cell just taken back."""
        styles = {
            cell: Style.GIVEN
            if cell in self._givens
            else Style.GUESS
            if cell in self._guesses
            else Style.DEDUCED
            for cell, digit in enumerate(self.cells)
            if digit
        }
        if self._failed is not None:
            styles[self._failed] = Style.BACKTRACK
        return styles


def play(
    board: Board,
    trace: Callable[[Board], Iterable[TraceEvent]],
    console: Console,
    speed: float = DEFAULT_SPEED,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[int, ...]:
    """Animate a solve and return the last board shown."""
    # The trace is run twice, because holding every board of a long search takes too much memory.
    total = sum(event.kind != "given" for event in trace(board))
    schedule = plan_playback(total, speed)
    wanted = set(schedule.steps)
    playback = Playback(board)
    legend = "  ".join(
        paint(style.name.lower(), style.value, console.colour)
        for style in (Style.GIVEN, Style.DEDUCED, Style.GUESS, Style.BACKTRACK)
    )

    with Screen(console.stream) as screen:

        def show(step: int, note: str = "") -> None:
            grid = console.grid(playback.cells, playback.styles())
            count = f"Step {step:,} of {total:,}{note}"
            screen.draw([*grid, playback.caption, count, legend])

        # Keep to a timetable, so that time spent solving and drawing does not add up.
        due = clock()

        def wait() -> None:
            nonlocal due
            due += schedule.delay
            sleep(max(due - clock(), 0))

        show(0)
        wait()
        step = 0
        for event in trace(board):
            playback.apply(event)
            if event.kind == "given":
                continue
            if step in wanted:
                show(step + 1, " (fast-forwarding)" if step in schedule.skipping else "")
                if step + 1 < total:
                    wait()
            step += 1
    return playback.cells


# Keys -----------------------------------------------------------------------------------------

KeyName = Literal[
    "up", "down", "left", "right", "home", "end", "backspace", "delete",
    "enter", "escape", "interrupt", "text", "paste",
]  # fmt: skip


@dataclass(frozen=True, slots=True)
class Key:
    """One key press, or one whole paste. `text` is set for "text" and "paste"."""

    name: KeyName
    text: str = ""


_ESCAPES: dict[str, KeyName] = {
    "\x1b[A": "up", "\x1b[B": "down", "\x1b[C": "right", "\x1b[D": "left",
    "\x1bOA": "up", "\x1bOB": "down", "\x1bOC": "right", "\x1bOD": "left",
    "\x1b[H": "home", "\x1b[F": "end", "\x1bOH": "home", "\x1bOF": "end",
    "\x1b[1~": "home", "\x1b[4~": "end", "\x1b[7~": "home", "\x1b[8~": "end",
    "\x1b[3~": "delete",
}  # fmt: skip
_CONTROLS: dict[str, KeyName] = {
    "\r": "enter", "\n": "enter", "\x7f": "backspace", "\b": "backspace",
    "\x1b": "escape", "\x03": "interrupt",
}  # fmt: skip
# Windows reports special keys as a marker character followed by one of these.
_WINDOWS_KEYS = {
    "H": "\x1b[A", "P": "\x1b[B", "M": "\x1b[C", "K": "\x1b[D",
    "G": "\x1b[H", "O": "\x1b[F", "S": "\x1b[3~",
}  # fmt: skip

_PASTE_START = "\x1b[200~"
_PASTE_END = "\x1b[201~"
_TOKEN = re.compile(
    r"\x1b\[200~(?P<paste>.*?)(?:\x1b\[201~|\Z)"
    r"|(?P<escape>\x1b\[[0-?]*[ -/]*[@-~]|\x1bO.)"
    r"|(?P<plain>[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+)"
    r"|(?P<control>.)",
    re.DOTALL,
)
# Not every terminal marks a paste. Nobody types a whole row between two reads of the keyboard.
_PASTE_LENGTH = 9
# Nor does anyone type a tab or a comma, or start a new line, between two digits.
_SHORT_PASTE = re.compile(r"[^\r\n][\t,]|[\t,][^\r\n]|[^\r\n][\r\n]+[^\r\n]")


def decode_keys(burst: str) -> list[Key]:
    """Turn the characters from one read of the keyboard into keys."""
    keys: list[Key] = []
    for token in _TOKEN.finditer(burst):
        if token["paste"] is not None:
            keys.append(Key("paste", token["paste"]))
        elif token["escape"]:
            if name := _ESCAPES.get(token["escape"]):
                keys.append(Key(name))
        elif token["control"]:
            if name := _CONTROLS.get(token["control"]):
                keys.append(Key(name))
        elif len(token["plain"]) >= _PASTE_LENGTH or _SHORT_PASTE.search(token["plain"]):
            keys.append(Key("paste", token["plain"]))
        else:
            for char in token["plain"].replace("\r\n", "\n"):
                named = _CONTROLS.get(char)
                keys.append(Key(named) if named else Key("text", char))
    return keys


# Editor ---------------------------------------------------------------------------------------

_CLEARING = "0._* "
_IGNORED_IN_PASTE = " \t|-+" + _BOX_CHARACTERS
_CELL = r"[0-9._*]"
_GAP = r"(?: ?[|│] ?|[ \t])"
# Part of a row with every blank written: digits that are all together, all apart or in threes.
# With any other spacing, a gap could be a blank.
_PASTED_ROW = re.compile(
    rf"(?:[|│] ?)?(?:{_CELL}+|{_CELL}(?:{_GAP}{_CELL})*|{_CELL}{{3}}(?:{_GAP}{_CELL}{{3}})*)"
    r"(?: ?[|│])? *"
)
_HELP = ("Arrows move, 1-9 fill, 0 or space blank", "Enter solves, Esc quits, or paste a grid")


@dataclass(slots=True)
class Editor:
    """The puzzle being typed in, and where the cursor is."""

    cells: list[int] = field(default_factory=lambda: [0] * 81)
    cursor: int = 0
    message: str = ""
    _advanced: bool = False  # the last key was a digit, which moved the cursor on

    def board(self) -> Board:
        """Return the puzzle as typed so far."""
        return Board(tuple(self.cells))

    def conflicts(self) -> set[int]:
        """Return every cell that breaks a rule."""
        return {cell for conflict in self.board().conflicts() for cell in conflict.cells}

    def press(self, key: Key) -> None:
        """Apply one key. Enter, Escape and Ctrl+C belong to the caller."""
        self.message = ""
        row, column = divmod(self.cursor, 9)
        advanced, self._advanced = self._advanced, False
        match key.name:
            case "up":
                self.cursor = (row - 1) % 9 * 9 + column
            case "down":
                self.cursor = (row + 1) % 9 * 9 + column
            case "left":
                self.cursor = (self.cursor - 1) % 81
            case "right":
                self.cursor = (self.cursor + 1) % 81
            case "home":
                self.cursor = row * 9
            case "end":
                self.cursor = row * 9 + 8
            case "delete":
                self.cells[self.cursor] = 0
            case "backspace":
                # Straight after typing, undo that digit. After moving, clear the cell under
                # the cursor, or the one before if there is nothing here.
                if advanced or not self.cells[self.cursor]:
                    self.cursor = max(self.cursor - 1, 0)
                self.cells[self.cursor] = 0
            case "text":
                self._type(key.text)
            case "paste":
                self._paste(key.text)
            case "enter" | "escape" | "interrupt":
                pass

    def _type(self, char: str) -> None:
        if char in "123456789":
            self.cells[self.cursor] = int(char)
        elif char in _CLEARING:
            self.cells[self.cursor] = 0
        else:
            return
        self._advanced = self.cursor < 80
        self.cursor = min(self.cursor + 1, 80)

    def _paste(self, text: str) -> None:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        try:
            self.cells = list(Board.parse(text).cells)
        except BoardError as error:
            if not set(text) <= set("123456789\n" + _CLEARING + _IGNORED_IN_PASTE):
                self.message = f"Cannot paste that. {error}"
            else:
                self._paste_rows(text, str(error))
        else:
            self.cursor = 0

    def _paste_rows(self, text: str, problem: str) -> None:
        """Fill in part of a grid from the cursor, or change nothing and say why."""
        rows: list[list[str]] = []
        for line in text.strip("\n").rstrip().split("\n"):
            cells = re.findall(_CELL, line)
            if not cells and set(line) & set("+┬┼┴"):
                continue  # the line between boxes
            whole = cells and len(cells) % 9 == 0 and "\t" not in line
            if not whole and not _PASTED_ROW.fullmatch(line):
                self.message = f"Cannot paste that. {problem}"
                return
            rows.append(cells)
        if not 0 < len(rows) < 9:  # nine rows are a whole grid with something missing
            self.message = f"Cannot paste that. {problem}"
            return

        place = self.cursor
        if place % 9 and len(rows) > 1 and all(place % 9 + len(cells) <= 9 for cells in rows):
            self.message = "To paste more than one row, move to the first column."
            return
        starts: list[int] = []
        for cells in rows:
            end = place + len(cells)
            if end > 81 or (place % 9 + len(cells) > 9 and (place % 9 or len(cells) % 9)):
                self.message = (
                    "That does not fit here. Move the cursor, or paste one row on each line."
                )
                return
            starts.append(place)
            place = (end + 8) // 9 * 9  # the start of the next row
        for start, cells in zip(starts, rows, strict=True):
            self.cursor = start
            for char in cells:
                self._type(char)

    def frame(self, console: Console) -> list[str]:
        """Draw the editor."""
        conflicts = self.board().conflicts()
        flagged = {cell for conflict in conflicts for cell in conflict.cells}
        grid = console.grid(
            self.cells,
            dict.fromkeys(flagged, Style.CONFLICT),
            cursor=self.cursor,
            flagged=flagged,
        )
        status = self.message or (str(conflicts[0]) if conflicts else "")
        return [*grid, status, *_HELP]


def edit(
    read: Callable[[], str], console: Console, check: Callable[[Board], str | None]
) -> Board | None:
    """Run the editor until a puzzle passes `check`, or return None if the user quits.

    `read` returns the characters from the keyboard. `check` returns what is wrong, if anything.
    """
    editor = Editor()
    with Screen(console.stream) as screen:
        while True:
            screen.draw(editor.frame(console))
            for key in decode_keys(read()):
                if key.name == "interrupt":
                    raise KeyboardInterrupt
                if key.name == "escape":
                    return None
                if key.name != "enter":
                    editor.press(key)
                    continue
                problem = check(editor.board())
                if problem is None:
                    return editor.board()
                editor.message = problem


# Terminal input -------------------------------------------------------------------------------

_LOOKS_PASTED = re.compile(r"[\d._*,|\s+-]{2}\Z")


def _quiet_seconds(burst: str) -> float:
    """How long a gap in the input means that this key or paste has ended.

    A busy computer can deliver a paste in pieces, so allow for that once it looks like one.
    """
    if burst.rfind(_PASTE_START) > burst.rfind(_PASTE_END):
        return 1.0
    return 0.25 if _LOOKS_PASTED.search(burst) else 0.03


def read_windows_burst(getwch: Callable[[], str], waiting: Callable[[float], bool]) -> str:
    """Read everything that has been typed, with special keys as ANSI escape sequences."""
    burst = ""
    while True:
        char = getwch()
        burst += _WINDOWS_KEYS.get(getwch(), "") if char in "\x00\xe0" else char
        if not waiting(_quiet_seconds(burst)):
            return burst


def read_unix_burst(read: Callable[[], bytes], waiting: Callable[[float], bool]) -> str:
    """Read everything that has been typed. Raises EOFError when the terminal goes away."""
    decoder = codecs.getincrementaldecoder("utf-8")("ignore")
    burst = ""
    while True:
        data = read()
        if not data:
            raise EOFError
        burst += decoder.decode(data)
        if not waiting(_quiet_seconds(burst)):
            return burst


if sys.platform == "win32":
    import ctypes
    import msvcrt

    def _enable_ansi(stream: TextIO) -> bool:
        """Ask the Windows console to understand ANSI codes. Older ones need to be told."""
        enable_virtual_terminal_processing = 0x0004
        try:
            handle = ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno()))
        except (OSError, ValueError):
            return False
        mode = ctypes.c_uint32()
        kernel32 = ctypes.windll.kernel32
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        wanted = mode.value | enable_virtual_terminal_processing
        return bool(kernel32.SetConsoleMode(handle, wanted))

    @contextmanager
    def open_keyboard(stream: TextIO) -> Iterator[Callable[[], str]]:
        """Read keys as they are pressed, without waiting for Enter."""

        def waiting(seconds: float) -> bool:
            end = time.monotonic() + seconds
            while not msvcrt.kbhit():
                if time.monotonic() >= end:
                    return False
                time.sleep(0.005)
            return True

        yield lambda: read_windows_burst(msvcrt.getwch, waiting)

else:
    import select
    import termios
    import tty

    def _enable_ansi(stream: TextIO) -> bool:
        return True

    @contextmanager
    def open_keyboard(stream: TextIO) -> Iterator[Callable[[], str]]:
        """Read keys as they are pressed, without waiting for Enter."""
        keyboard = sys.stdin.fileno()

        def waiting(seconds: float) -> bool:
            return bool(select.select([keyboard], [], [], seconds)[0])

        before = termios.tcgetattr(keyboard)
        try:
            tty.setcbreak(keyboard)
            stream.write("\x1b[?2004h")  # ask the terminal to mark pastes
            stream.flush()
            yield lambda: read_unix_burst(lambda: os.read(keyboard, 4096), waiting)
        finally:
            stream.write("\x1b[?2004l")
            stream.flush()
            termios.tcsetattr(keyboard, termios.TCSADRAIN, before)
