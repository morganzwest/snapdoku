"""The command line, run against stand-ins for the solver, techniques, generator and vision."""

import io
import json
import subprocess
import sys
import warnings
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from snapdoku import cli, generator, render, solver, techniques, vision
from snapdoku.board import Board
from snapdoku.solver import SolveResult, Status, TraceEvent
from snapdoku.techniques import Explanation, Step
from snapdoku.vision import CellRead, GridNotFound, Scan, ScanResult

EASY = "530070000600195000098000060800060003400803001700020006060000280000419005000080079"
SOLVED = "534678912672195348198342567859761423426853791713924856961537284287419635345286179"
OTHER = SOLVED[:2] + "9" + SOLVED[3:]
AMBIGUOUS = "0" * 81
UNSOLVABLE = "1" + "0" * 80
INVALID = "0" * 79 + "55"
PNG = b"\x89PNG\r\n\x1a\n rest of the file"
SHOW_CURSOR = "\x1b[?25h"

STEP = Step("hidden single", "easy", ((33, 3),), (), "R4C7 must be 3.")


@pytest.fixture(autouse=True)
def solving(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Replace the solver, and record the limits it is called with."""
    limits: list[int] = []

    def solve(board: Board, limit: int = 2) -> SolveResult:
        limits.append(limit)
        line = board.to_line()
        if board.conflicts():
            return SolveResult(Status.INVALID, (), 0, board.conflicts())
        if line == UNSOLVABLE:
            return SolveResult(Status.UNSOLVABLE, (), 5)
        found = (Board.parse(SOLVED), Board.parse(OTHER))
        if limit == 1:
            return SolveResult(Status.SOLVED, found[:1], 1)
        if line == AMBIGUOUS:
            return SolveResult(Status.MULTIPLE, found, 9)
        return SolveResult(Status.UNIQUE, found[:1], 1)

    def solve_trace(board: Board) -> Iterator[TraceEvent]:
        cells = list(board.cells)
        for cell, digit in enumerate(Board.parse(SOLVED).cells):
            if not cells[cell]:
                cells[cell] = digit
                yield TraceEvent("single", tuple(cells), cell, digit)
        yield TraceEvent("solved", tuple(cells), None, None)

    monkeypatch.setattr(solver, "solve", solve)
    monkeypatch.setattr(solver, "solve_trace", solve_trace)
    monkeypatch.setattr(
        techniques, "explain", lambda board: Explanation((STEP, STEP), "medium", True)
    )
    monkeypatch.setattr(techniques, "hint", lambda board: STEP)
    return limits


def give_stdin(monkeypatch: pytest.MonkeyPatch, data: bytes, terminal: bool = False) -> None:
    stdin = io.TextIOWrapper(io.BytesIO(data))
    monkeypatch.setattr(stdin, "isatty", lambda: terminal, raising=False)
    monkeypatch.setattr(sys, "stdin", stdin)


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Make stdout and stdin look like a modern terminal."""
    monkeypatch.setattr(render, "_enable_ansi", lambda stream: True)
    # pytest swaps the stream between setting up and running a test, so patch its class.
    monkeypatch.setattr(type(sys.stdout), "isatty", lambda self: self is sys.stdout)
    monkeypatch.setenv("COLUMNS", "80")
    monkeypatch.setenv("LINES", "24")
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.delenv("NO_COLOR", raising=False)
    give_stdin(monkeypatch, b"", terminal=True)


Run = Callable[..., tuple[int, str, str]]


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str]) -> Run:
    def run(*args: str) -> tuple[int, str, str]:
        code = cli.main(args)
        out, err = capsys.readouterr()
        assert "Traceback" not in err
        assert "Unexpected error" not in err
        return code, out, err

    return run


# solve, from text


def test_solve_prints_a_plain_grid_that_can_be_piped_on(run: Run, solving: list[int]) -> None:
    code, out, err = run("solve", EASY)
    assert (code, err) == (0, "")
    assert out.isascii()
    assert Board.parse(out).to_line() == SOLVED
    assert solving == [2]


def test_first_skips_the_uniqueness_check(run: Run, solving: list[int]) -> None:
    code, out, _ = run("solve", "--first", AMBIGUOUS)
    assert code == 0
    assert Board.parse(out).to_line() == SOLVED
    assert solving == [1]


@pytest.mark.parametrize(
    ("puzzle", "message"),
    [
        (INVALID, "2 5s in row 9 (R9C8, R9C9)"),
        (UNSOLVABLE, "no solution"),
        (AMBIGUOUS, "more than one solution. For example, R1C3 can be 4 or 9."),
    ],
)
@pytest.mark.parametrize("command", ["solve", "explain", "hint", "rate"])
def test_a_bad_puzzle_exits_1_with_nothing_on_stdout(
    run: Run, command: str, puzzle: str, message: str
) -> None:
    code, out, err = run(command, puzzle)
    assert (code, out) == (1, "")
    assert message in err


@pytest.mark.parametrize(
    "data",
    [
        EASY.encode(),
        b"\xef\xbb\xbf" + EASY.encode(),
        EASY.encode("utf-16"),  # Windows PowerShell 5 redirection
        "\r\n".join(render.draw_grid(Board.parse(EASY).cells)).encode(),
        "\r\n".join(render.draw_grid(Board.parse(EASY).cells, box=True)).encode(),
        "\n".join("\t".join(EASY[i : i + 9]) for i in range(0, 81, 9)).replace("0", "").encode(),
    ],
)
def test_solve_reads_files_and_stdin(
    run: Run, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, data: bytes
) -> None:
    path = tmp_path / "puzzle.txt"
    path.write_bytes(data)
    assert run("solve", str(path))[0] == 0
    give_stdin(monkeypatch, data)
    assert run("solve", "-")[0] == 0
    give_stdin(monkeypatch, data)
    assert run("solve")[0] == 0


def test_stdin_that_is_a_terminal_gets_a_prompt(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    give_stdin(monkeypatch, EASY.encode(), terminal=True)
    code, _, err = run("solve", "-")
    assert code == 0
    assert "paste a puzzle" in err


def test_solve_json(run: Run) -> None:
    code, out, _ = run("solve", "--json", EASY)
    assert code == 0
    assert json.loads(out) == {
        "status": "unique",
        "puzzle": EASY,
        "solution": SOLVED,
        "solutions": [SOLVED],
        "nodes": 1,
        "conflicts": [],
    }


def test_solve_json_for_bad_puzzles(run: Run) -> None:
    code, out, _ = run("solve", "--json", INVALID)
    assert code == 1
    assert json.loads(out)["conflicts"][0] == {
        "unit": "row 9",
        "digit": 5,
        "cells": ["R9C8", "R9C9"],
    }
    code, out, _ = run("solve", "--json", AMBIGUOUS)
    found = json.loads(out)
    assert code == 1
    assert (found["solution"], found["solutions"]) == (None, [SOLVED, OTHER])


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ([], "required"),
        (["dance"], "invalid choice"),
        (["solve", "--quickly", EASY], "unrecognized"),
        (["solve", EASY[:-1]], "found 80"),
        (["solve", "nowhere.png"], "no file called nowhere.png"),
        (["solve", "--clipboard", EASY], "not both"),
        (["solve", "--watch", "--json", EASY], "together"),
        (["solve", "--speed", "5", EASY], "--watch"),
        (["solve", "--watch", "--speed", "0", EASY], "from 1 to 1000"),
        (["solve", "--watch", "--speed", "nan", EASY], "from 1 to 1000"),
        (["solve", "--watch", "--speed", "fast", EASY], "from 1 to 1000"),
        (["solve", "-o", "out.png", EASY], "--output"),
        (["explain"], "required"),
        (["generate", "--clues", "16"], "17 to 81"),
        (["generate", "--clues", "many"], "17 to 81"),
        (["generate", "--difficulty", "silly"], "invalid choice"),
        (["generate", "--count", "0"], "1 or more"),
        (["generate", "--count", "many"], "1 or more"),
        (["generate", "--line", "--json"], "together"),
    ],
)
def test_bad_arguments_exit_2(run: Run, args: list[str], message: str) -> None:
    code, out, err = run(*args)
    assert (code, out) == (2, "")
    assert message in err


def test_solve_with_no_input_exits_2(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    give_stdin(monkeypatch, b"", terminal=True)
    assert run("solve")[0] == 2


def test_unreadable_files_exit_2(run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert run("solve", str(tmp_path))[0] == 2
    path = tmp_path / "puzzle.png"
    path.write_bytes(b"\x00\xff\x80 not an image")
    code, _, err = run("solve", str(path))
    assert code == 2
    assert "not text, or an image" in err

    def refuse(self: Path) -> bytes:
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "read_bytes", refuse)
    code, _, err = run("solve", str(path))
    assert code == 2
    assert "Permission denied" in err


def test_a_message_the_console_cannot_encode_is_still_printed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(raw, encoding="cp1252"))
    assert cli.main(["solve", "数独.png"]) == 2
    sys.stderr.flush()
    assert b"??.png" in raw.getvalue()


@pytest.mark.parametrize("encoding", ["cp1252", "ascii"])
def test_a_console_without_box_characters_gets_ascii(
    terminal: None, monkeypatch: pytest.MonkeyPatch, encoding: str
) -> None:
    raw = io.BytesIO()
    stdout = io.TextIOWrapper(raw, encoding=encoding)
    monkeypatch.setattr(stdout, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(sys, "stdout", stdout)
    assert cli.main(["solve", EASY]) == 0
    assert b"+-------+" in raw.getvalue()
    assert b"?" not in raw.getvalue()


def test_a_terminal_gets_colour_and_boxes_unless_told_otherwise(
    run: Run, terminal: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, out, _ = run("solve", EASY)
    assert "┌" in out
    assert "\x1b[" in out
    monkeypatch.setenv("NO_COLOR", "1")
    _, out, _ = run("solve", EASY)
    assert "┌" in out
    assert "\x1b" not in out


# solve --watch


def test_watch_animates_and_does_not_repeat_the_answer(
    run: Run, terminal: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    delays: list[float] = []
    play = partial(render.play, sleep=delays.append, clock=lambda: 0.0)
    monkeypatch.setattr(render, "play", play)
    code, out, _ = run("solve", "--watch", "--speed", "25", EASY)
    assert code == 0
    assert delays[:2] == [1 / 25, 2 / 25]  # the clock is stopped, so the time due grows
    assert "Step 52 of 52" in out
    assert out.endswith(SHOW_CURSOR)


def test_watch_ctrl_c_restores_the_cursor_and_exits_130(
    run: Run, terminal: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupt(seconds: float) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(render, "play", partial(render.play, sleep=interrupt))
    code, out, err = run("solve", "--watch", EASY)
    assert (code, err) == (130, "")
    assert out.endswith(SHOW_CURSOR)


def test_watch_into_a_pipe_just_solves(run: Run) -> None:
    code, out, err = run("solve", "--watch", EASY)
    assert code == 0
    assert Board.parse(out).to_line() == SOLVED
    assert "not a terminal" in err


def test_watch_does_not_animate_an_invalid_puzzle(run: Run, terminal: None) -> None:
    code, out, _ = run("solve", "--watch", INVALID)
    assert (code, out) == (1, "")


# solve, from images


class FakeImage:
    def __init__(self) -> None:
        self.saved: list[str] = []
        self.mode = "RGBA"
        self.format = "PNG"
        self.info: dict[str, object] = {}

    def load(self) -> None: ...

    def convert(self, mode: str) -> "FakeImage":
        self.mode = mode
        return self

    def save(self, path: str) -> None:
        if path.endswith(".xyz"):
            raise ValueError("unknown file extension: .xyz")
        self.saved.append(path)


def make_scan(
    read: str = EASY,
    status: Status = Status.UNIQUE,
    corrections: tuple[tuple[int, int, int], ...] = (),
    doubtful: tuple[int, ...] = (),
    turned: int = 0,
) -> ScanResult:
    board = Board.parse(read)
    reads = tuple(
        CellRead(digit, 0.71 if cell in doubtful else 0.99, (), 0.2 if digit else 0.0)
        for cell, digit in enumerate(board.cells)
    )
    solutions = {
        Status.UNIQUE: (Board.parse(SOLVED),),
        Status.MULTIPLE: (Board.parse(SOLVED), Board.parse(OTHER)),
    }.get(status, ())
    result = SolveResult(status, solutions, 1, board.conflicts())
    return ScanResult(Scan(board, reads, (), turned), result, corrections, doubtful)


@pytest.fixture
def image(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    """Replace Pillow and the vision package, and write a file that looks like an image."""
    fake = FakeImage()
    pillow: Any = ModuleType("PIL")
    pillow.Image = SimpleNamespace(
        open=lambda file, formats: fake,
        DecompressionBombWarning=RuntimeWarning,
        DecompressionBombError=RuntimeError,
    )
    pillow.ImageGrab = SimpleNamespace(grabclipboard=lambda: None)
    monkeypatch.setitem(sys.modules, "PIL", pillow)
    monkeypatch.setattr(cli, "_clipboard_command", lambda: None)
    path = tmp_path / "screenshot"  # with no extension, so only the content can tell
    path.write_bytes(PNG)

    def scans(outcome: ScanResult) -> None:
        monkeypatch.setattr(vision, "scan_and_solve", lambda given: outcome)

    scans(make_scan())
    monkeypatch.setattr(vision, "draw_solution", lambda given, outcome: fake)
    return SimpleNamespace(path=str(path), scans=scans, pillow=pillow, fake=fake)


def two_grids(out: str) -> tuple[str, str]:
    lines = out.splitlines()
    assert lines[0].split() == ["Read", "Answer"]
    return tuple(  # type: ignore[return-value]
        Board.parse("\n".join(line[part] for line in lines[1:14])).to_line()
        for part in (slice(0, 25), slice(28, 53))
    )


@pytest.mark.parametrize(
    "start",
    [
        PNG,
        b"\xff\xd8\xff\xe0",
        b"GIF89a",
        b"RIFF\x00\x00\x00\x00WEBPVP8 ",
        b"BM\x00\x00",
        b"II*\x00",
        b"\x00\x00\x00\x18ftypheic",
    ],
)
def test_images_are_recognised_by_content(run: Run, image: SimpleNamespace, start: bytes) -> None:
    Path(image.path).write_bytes(start)
    code, out, err = run("solve", image.path)
    assert (code, err) == (0, "")
    assert two_grids(out) == (EASY, SOLVED)


def test_text_named_like_an_image_is_read_as_text(run: Run, tmp_path: Path) -> None:
    path = tmp_path / "puzzle.png"
    path.write_text(EASY)
    assert run("solve", str(path))[0] == 0


def test_text_with_an_image_marker_in_it_is_read_as_text(run: Run, tmp_path: Path) -> None:
    path = tmp_path / "notes"
    path.write_text("The ftyp marker follows a length in a real image.")
    code, _, err = run("solve", str(path))
    assert code == 2
    assert "Cannot read a puzzle" in err


def test_an_image_can_come_from_stdin(
    run: Run, image: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    give_stdin(monkeypatch, PNG)
    assert two_grids(run("solve", "-")[1]) == (EASY, SOLVED)


def test_corrected_and_doubtful_cells_are_always_reported(run: Run, image: SimpleNamespace) -> None:
    misread = "8" + EASY[1:]
    image.scans(make_scan(misread, corrections=((0, 8, 5), (2, 0, 4)), doubtful=(4,)))
    code, out, err = run("solve", image.path)
    assert code == 0
    assert two_grids(out) == (misread, SOLVED)
    assert err.splitlines() == [
        "Read R1C1 as 8, corrected to 5.",
        "Read R1C3 as blank, corrected to 4.",
        "Not sure about R1C5: read as 7, 71% confident.",
    ]

    code, out, json_err = run("solve", "--json", image.path)
    found = json.loads(out)
    assert code == 0
    assert json_err == err
    assert found["read"] == misread
    assert found["puzzle"] == "534" + EASY[3:]
    assert found["corrections"] == [
        {"cell": "R1C1", "read": 8, "corrected": 5},
        {"cell": "R1C3", "read": 0, "corrected": 4},
    ]
    assert found["doubtful"] == [{"cell": "R1C5", "read": 7, "confidence": 0.71}]


@pytest.mark.parametrize(
    ("turned", "way"), [(90, "on its side"), (180, "upside down"), (270, "on its side")]
)
def test_a_turned_picture_is_always_reported(
    run: Run, image: SimpleNamespace, turned: int, way: str
) -> None:
    note = f"The picture is {way}, so it was turned to read the puzzle."
    image.scans(make_scan(turned=turned))
    code, out, err = run("solve", image.path)
    assert (code, two_grids(out), err.splitlines()) == (0, (EASY, SOLVED), [note])
    code, out, err = run("solve", "--json", image.path)
    assert (code, json.loads(out)["turned"], err.splitlines()) == (0, turned, [note])

    image.scans(make_scan(INVALID, Status.INVALID, doubtful=(0,), turned=turned))
    assert note in run("solve", image.path)[2].splitlines()

    image.scans(make_scan())
    _, out, err = run("solve", "--json", image.path)
    assert (json.loads(out)["turned"], err) == (0, "")


def test_corrected_and_doubtful_cells_stand_out(
    run: Run, image: SimpleNamespace, terminal: None
) -> None:
    image.scans(make_scan(corrections=((2, 0, 4),), doubtful=(4,)))
    _, out, _ = run("solve", image.path)
    assert out.count(f"\x1b[{render.Style.CORRECTED.value}m") == 2
    assert out.count(f"\x1b[{render.Style.DOUBTFUL.value}m") == 2


@pytest.mark.parametrize("status", [Status.INVALID, Status.UNSOLVABLE, Status.MULTIPLE])
def test_a_read_without_one_solution_exits_3(
    run: Run, image: SimpleNamespace, status: Status
) -> None:
    read = INVALID if status == Status.INVALID else EASY
    image.scans(make_scan(read, status, doubtful=(80,)))
    code, out, err = run("solve", "-o", "out.png", image.path)
    assert (code, out) == (3, "")
    assert ("in case a digit was missed" if status == Status.MULTIPLE else "misread") in err
    assert "+-------+" in err  # the digits that were read
    assert image.fake.saved == []
    assert run("solve", "--json", image.path)[0] == 3


def test_a_missed_clue_points_at_blank_cells_with_ink(run: Run, image: SimpleNamespace) -> None:
    outcome = make_scan(status=Status.MULTIPLE)
    reads = list(outcome.scan.reads)
    reads[2], reads[3] = CellRead(0, 0.6, (), 0.02), CellRead(0, 0.6, (), 0.05)
    scan = Scan(outcome.scan.board, tuple(reads), ())
    image.scans(ScanResult(scan, outcome.result, (), ()))
    assert "Read as blank, but not empty: R1C4, R1C3." in run("solve", image.path)[2]


def test_no_grid_exits_3(run: Run, image: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    for text, message in (("", "No Sudoku grid"), ("Nothing square here.", "Nothing square")):

        def fail(given: object, text: str = text) -> ScanResult:
            raise GridNotFound(text)

        monkeypatch.setattr(vision, "scan_and_solve", fail)
        code, out, err = run("solve", image.path)
        assert (code, out) == (3, "")
        assert message in err


def test_output_saves_the_drawing(run: Run, image: SimpleNamespace) -> None:
    code, _, err = run("solve", image.path, "-o", "out.png")
    assert (code, image.fake.saved, image.fake.mode) == (0, ["out.png"], "RGBA")
    assert "Saved out.png" in err
    run("solve", image.path, "--output", "out.JPG")
    assert image.fake.mode == "RGB"


def test_output_that_cannot_be_saved_exits_2(run: Run, image: SimpleNamespace) -> None:
    code, out, err = run("solve", image.path, "-o", "out.xyz")
    assert code == 2
    assert "Answer" in out  # the work is not lost
    assert "Cannot save out.xyz" in err


def test_first_on_an_image_says_it_has_no_effect(run: Run, image: SimpleNamespace) -> None:
    code, _, err = run("solve", "--first", image.path)
    assert code == 0
    assert "--first has no effect" in err


def test_watch_on_an_image_animates_the_corrected_puzzle(
    run: Run, image: SimpleNamespace, terminal: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    played: list[str] = []

    def play(board: Board, *_: object) -> tuple[int, ...]:
        played.append(board.to_line())
        return Board.parse(SOLVED).cells

    monkeypatch.setattr(render, "play", play)
    image.scans(make_scan("8" + EASY[1:], corrections=((0, 8, 5),)))
    code, out, _ = run("solve", "--watch", image.path)
    assert (code, played) == (0, [EASY])
    assert "Read" in out


def test_a_damaged_image_exits_2(run: Run, image: SimpleNamespace) -> None:
    def fail(file: object, formats: object) -> None:
        raise SyntaxError("broken PNG file")

    image.pillow.Image.open = fail
    code, _, err = run("solve", image.path)
    assert code == 2
    assert "may be damaged" in err


def test_images_that_are_too_large_or_in_lab_colour_exit_2(
    run: Run, image: SimpleNamespace
) -> None:
    def fail(file: object, formats: object) -> None:
        raise image.pillow.Image.DecompressionBombError("decompression bomb")

    image.fake.mode = "LAB"
    code, _, err = run("solve", image.path)
    assert code == 2
    assert "LAB colour" in err
    image.pillow.Image.open = fail
    code, _, err = run("solve", image.path)
    assert code == 2
    assert "too large" in err


def test_a_large_image_opens_without_a_warning(
    run: Run, image: SimpleNamespace, recwarn: pytest.WarningsRecorder
) -> None:
    def warn(file: object, formats: object) -> FakeImage:
        warnings.warn("could be a decompression bomb", RuntimeWarning, stacklevel=1)
        return image.fake

    image.pillow.Image.open = warn
    assert run("solve", image.path)[0] == 0
    assert not recwarn.list


def test_a_mistake_in_a_clearly_read_puzzle_exits_1(run: Run, image: SimpleNamespace) -> None:
    image.scans(make_scan(INVALID, Status.INVALID))
    code, out, err = run("solve", image.path)
    assert (code, out) == (1, "")
    assert "the puzzle itself may have a mistake" in err
    assert "misread" not in err


def test_empty_text_is_not_stdin(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    give_stdin(monkeypatch, EASY.encode())
    code, out, _ = run("solve", "")
    assert (code, out) == (2, "")


def test_other_commands_send_images_to_solve(run: Run, image: SimpleNamespace) -> None:
    code, _, err = run("rate", image.path)
    assert code == 2
    assert "snapdoku solve" in err


@pytest.mark.parametrize("args", [["screenshot"], ["--clipboard"]])
def test_missing_pillow_gives_the_install_command(
    run: Run, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, args: list[str]
) -> None:
    (tmp_path / "screenshot").write_bytes(PNG)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(sys.modules, "PIL", None)
    code, _, err = run("solve", *args)
    assert code == 2
    assert 'pip install "snapdoku[vision] @ git+https://' in err


def test_missing_opencv_gives_the_install_command(
    run: Run, image: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(given: object) -> ScanResult:
        raise ModuleNotFoundError("No module named 'cv2'", name="cv2")

    monkeypatch.setattr(vision, "scan_and_solve", fail)
    code, _, err = run("solve", image.path)
    assert code == 2
    assert 'pip install "snapdoku[vision] @ git+https://' in err


def test_opencv_that_will_not_load_says_so(
    run: Run, image: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(given: object) -> ScanResult:
        raise ImportError("libGL.so.1: cannot open shared object file")

    monkeypatch.setattr(vision, "scan_and_solve", fail)
    code, _, err = run("solve", image.path)
    assert code == 2
    assert "libGL.so.1" in err


# solve --clipboard


def test_clipboard_image(run: Run, image: SimpleNamespace) -> None:
    image.pillow.ImageGrab.grabclipboard = lambda: image.fake
    assert two_grids(run("solve", "--clipboard")[1]) == (EASY, SOLVED)


def test_clipboard_files(run: Run, image: SimpleNamespace, tmp_path: Path) -> None:
    notes = tmp_path / "notes.txt"
    notes.write_text("hello")
    image.pillow.ImageGrab.grabclipboard = lambda: [str(tmp_path), str(notes), image.path]
    code, _, err = run("solve", "--clipboard")
    assert code == 0
    assert image.path in err
    image.pillow.ImageGrab.grabclipboard = lambda: [str(notes)]
    code, _, err = run("solve", "--clipboard")
    assert code == 2
    assert "not images" in err


def test_clipboard_with_nothing_useful(run: Run, image: SimpleNamespace) -> None:
    code, _, err = run("solve", "--clipboard")
    assert code == 2
    assert "no image on the clipboard" in err


def test_clipboard_on_an_unsupported_platform(run: Run, image: SimpleNamespace) -> None:
    def fail() -> None:
        raise NotImplementedError("wl-paste or xclip is required")

    image.pillow.ImageGrab.grabclipboard = fail
    code, _, err = run("solve", "--clipboard")
    assert code == 2
    assert "wl-paste or xclip is required" in err
    assert "Save the image to a file" in err


def test_clipboard_image_of_another_kind_exits_2(run: Run, image: SimpleNamespace) -> None:
    image.fake.format = "PPM"
    image.pillow.ImageGrab.grabclipboard = lambda: image.fake
    code, _, err = run("solve", "--clipboard")
    assert code == 2
    assert "Cannot open the clipboard as an image" in err


@pytest.mark.parametrize(
    ("platform", "displays", "tools", "expected"),
    [
        ("win32", (), ("wl-paste", "xclip"), None),
        ("darwin", ("DISPLAY",), ("wl-paste", "xclip"), None),
        ("linux", ("WAYLAND_DISPLAY", "DISPLAY"), ("wl-paste", "xclip"), "wl-paste"),
        ("linux", ("DISPLAY",), ("wl-paste", "xclip"), "xclip"),
        ("linux", (), ("wl-paste", "xclip"), "wl-paste"),
        ("linux", (), ("xclip",), "xclip"),
        ("linux", ("WAYLAND_DISPLAY",), ("xclip",), None),
        ("linux", ("DISPLAY",), (), None),
    ],
)
def test_clipboard_command(
    monkeypatch: pytest.MonkeyPatch,
    platform: str,
    displays: tuple[str, ...],
    tools: tuple[str, ...],
    expected: str | None,
) -> None:
    for name in ("WAYLAND_DISPLAY", "DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    for name in displays:
        monkeypatch.setenv(name, ":0")
    monkeypatch.setattr(cli, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(
        cli, "shutil", SimpleNamespace(which=lambda tool: tool if tool in tools else None)
    )
    command = cli._clipboard_command()
    assert (command and command[0]) == expected


def test_clipboard_image_from_a_command(
    run: Run, image: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def prints(code: str) -> None:
        monkeypatch.setattr(cli, "_clipboard_command", lambda: [sys.executable, "-c", code])

    opened: list[tuple[bytes, object]] = []

    def record(file: io.BytesIO, formats: object) -> FakeImage:
        opened.append((file.read(), formats))
        return image.fake

    image.pillow.Image.open = record
    prints(f"import sys; sys.stdout.buffer.write({PNG!r})")
    assert two_grids(run("solve", "--clipboard")[1]) == (EASY, SOLVED)
    assert opened == [(PNG, vision.IMAGE_FORMATS)]

    prints("import sys; sys.exit('Nothing is copied')")
    code, _, err = run("solve", "--clipboard")
    assert code == 2
    assert "There is no image on the clipboard. Nothing is copied" in err


# explain, hint, rate, generate, bench


def test_explain(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    code, out, _ = run("explain", EASY)
    assert code == 0
    assert out.splitlines() == [
        "1. hidden single: R4C7 must be 3.",
        "2. hidden single: R4C7 must be 3.",
        "Difficulty: medium",
    ]
    monkeypatch.setattr(techniques, "explain", lambda board: Explanation((), "expert", False))
    assert "trial and error" in run("explain", EASY)[1]


def test_hint(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    assert run("hint", EASY) == (0, "hidden single: R4C7 must be 3.\n", "")
    monkeypatch.setattr(techniques, "hint", lambda board: None)
    assert "trial and error" in run("hint", EASY)[1]
    assert run("hint", SOLVED) == (0, "This puzzle is already solved.\n", "")


def test_rate(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    assert run("rate", EASY) == (0, "medium\n", "")
    give_stdin(monkeypatch, EASY.encode())
    assert run("rate", "-") == (0, "medium\n", "")


def test_generate(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[dict[str, Any]] = []

    def generate(**options: Any) -> Board:
        asked.append(options)
        return Board.parse(EASY)

    monkeypatch.setattr(generator, "generate", generate)
    code, out, _ = run("generate")
    assert code == 0
    assert Board.parse(out).to_line() == EASY
    run("generate", "--difficulty", "hard", "--clues", "30", "--seed", "7")
    assert asked == [
        {"seed": None, "clues": None, "difficulty": None},
        {"seed": 7, "clues": 30, "difficulty": "hard"},
    ]


def test_generate_that_gives_up_exits_2(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    def generate(**options: Any) -> Board:
        raise RuntimeError("No hard puzzle with 80 clues after 100 tries.")

    monkeypatch.setattr(generator, "generate", generate)
    code, _, err = run("generate", "--clues", "80", "--difficulty", "hard")
    assert code == 2
    assert "after 100 tries" in err


def test_explain_json(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    step_with_elims = Step("pointing pair", "medium", (), ((12, 8), (14, 8)), "Rule out 8.")
    monkeypatch.setattr(
        techniques,
        "explain",
        lambda board: Explanation((STEP, step_with_elims), "medium", True),
    )
    code, out, err = run("explain", "--json", EASY)
    assert (code, err) == (0, "")
    assert json.loads(out) == {
        "puzzle": EASY,
        "difficulty": "medium",
        "finished": True,
        "steps": [
            {
                "technique": "hidden single",
                "level": "easy",
                "placements": [{"cell": "R4C7", "digit": 3}],
                "eliminations": [],
                "reason": "R4C7 must be 3.",
            },
            {
                "technique": "pointing pair",
                "level": "medium",
                "placements": [],
                "eliminations": [
                    {"cell": "R2C4", "digit": 8},
                    {"cell": "R2C6", "digit": 8},
                ],
                "reason": "Rule out 8.",
            },
        ],
    }

    monkeypatch.setattr(techniques, "explain", lambda board: Explanation((), "expert", False))
    code, out, _ = run("explain", "--json", EASY)
    assert code == 0
    assert json.loads(out) == {
        "puzzle": EASY,
        "difficulty": "expert",
        "finished": False,
        "steps": [],
    }


def test_hint_json(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    code, out, err = run("hint", "--json", EASY)
    assert (code, err) == (0, "")
    assert json.loads(out) == {
        "puzzle": EASY,
        "solved": False,
        "step": {
            "technique": "hidden single",
            "level": "easy",
            "placements": [{"cell": "R4C7", "digit": 3}],
            "eliminations": [],
            "reason": "R4C7 must be 3.",
        },
    }

    monkeypatch.setattr(techniques, "hint", lambda board: None)
    code, out, _ = run("hint", "--json", EASY)
    assert code == 0
    assert json.loads(out) == {"puzzle": EASY, "solved": False, "step": None}

    code, out, _ = run("hint", "--json", SOLVED)
    assert code == 0
    assert json.loads(out) == {"puzzle": SOLVED, "solved": True, "step": None}


def test_rate_json(run: Run) -> None:
    code, out, err = run("rate", "--json", EASY)
    assert (code, err) == (0, "")
    assert json.loads(out) == {"puzzle": EASY, "difficulty": "medium"}


def test_generate_json_reports_reproducible_seed(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    seeds: list[int | None] = []

    def fake_generate(**options: Any) -> Board:
        seeds.append(options["seed"])
        return Board.parse(EASY)

    monkeypatch.setattr(generator, "generate", fake_generate)
    code, out, err = run("generate", "--json")
    assert (code, err) == (0, "")
    data = json.loads(out)
    assert isinstance(data["seed"], int)
    assert seeds == [data["seed"]]
    assert data == {
        "puzzle": EASY,
        "solution": SOLVED,
        "difficulty": "medium",
        "clues": 30,
        "seed": data["seed"],
    }

    code, out2, _ = run("generate", "--json", "--seed", str(data["seed"]))
    assert code == 0
    assert json.loads(out2) == data


def test_generate_line_and_count(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    seeds: list[int | None] = []

    def fake_generate(**options: Any) -> Board:
        seeds.append(options["seed"])
        return Board.parse(EASY)

    monkeypatch.setattr(generator, "generate", fake_generate)
    code, out, err = run("generate", "--line")
    assert (code, out, err) == (0, f"{EASY}\n", "")

    seeds.clear()
    code, out, err = run("generate", "--line", "--count", "3", "--seed", "10")
    assert (code, err) == (0, "")
    assert out.splitlines() == [EASY, EASY, EASY]
    first_seeds = list(seeds)
    assert len(set(first_seeds)) == 3

    seeds.clear()
    code, out_repeat, _ = run("generate", "--line", "--count", "3", "--seed", "10")
    assert code == 0
    assert out_repeat == out
    assert seeds == first_seeds

    seeds.clear()
    code, out_json, _ = run("generate", "--json", "--count", "2", "--seed", "10")
    assert code == 0
    items = json.loads(out_json)
    assert isinstance(items, list) and len(items) == 2
    assert [item["seed"] for item in items] == first_seeds[:2]


def test_help_lists_json_on_supported_commands(run: Run) -> None:
    for command in ("solve", "explain", "hint", "rate", "generate"):
        code, out, _ = run(command, "--help")
        assert code == 0
        assert "--json" in out


def test_bench_gets_its_own_arguments(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def bench_main(argv: list[str]) -> int:
        seen.append(argv)
        return 1

    bench: Any = ModuleType("snapdoku.bench")
    bench.main = bench_main
    monkeypatch.setitem(sys.modules, "snapdoku.bench", bench)
    assert run("bench", "--check", "--nodes-only")[0] == 1
    assert run("bench", "--help")[0] == 1
    assert seen == [["--check", "--nodes-only"], ["--help"]]


def test_help_and_version(run: Run) -> None:
    code, out, _ = run("--help")
    assert code == 0
    for command in ("solve", "explain", "hint", "rate", "generate", "enter", "bench"):
        assert command in out
    assert "Exit codes" in out
    code, out, _ = run("solve", "--help")
    assert code == 0
    assert "fast-forwarded" in out
    assert run("--version")[1].startswith("snapdoku ")


def test_an_unexpected_error_has_no_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(board: Board, limit: int = 2) -> SolveResult:
        raise ZeroDivisionError("oops")

    monkeypatch.setattr(solver, "solve", fail)
    assert cli.main(["solve", EASY]) == 2
    assert capsys.readouterr().err == "Unexpected error: ZeroDivisionError: oops\n"


# enter


def type_keys(monkeypatch: pytest.MonkeyPatch, *bursts: str) -> None:
    left = iter(bursts)

    def read() -> str:
        try:
            return next(left)
        except StopIteration:
            raise EOFError from None

    @contextmanager
    def keyboard(stream: object) -> Iterator[Callable[[], str]]:
        yield read

    monkeypatch.setattr(render, "open_keyboard", keyboard)


def test_enter_solves_what_was_typed(
    run: Run, terminal: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NO_COLOR", "1")
    type_keys(monkeypatch, *EASY, "\r")
    code, out, _ = run("enter")
    assert code == 0
    answer = out.rpartition(SHOW_CURSOR)[2]
    assert Board.parse(answer.translate(dict.fromkeys(map(ord, "┌┬┐├┼┤└┴┘─│")))).to_line() == SOLVED


def test_enter_keeps_the_grid_when_the_puzzle_is_wrong(
    run: Run, terminal: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    type_keys(monkeypatch, "\r", INVALID, "\r", "\x1b")
    code, out, _ = run("enter")
    assert code == 0
    assert "more than one solution" in out
    assert "2 5s in box 9" in out
    assert out.endswith(SHOW_CURSOR)


def test_enter_ends_cleanly(run: Run, terminal: None, monkeypatch: pytest.MonkeyPatch) -> None:
    type_keys(monkeypatch, "\x03")
    assert run("enter")[0] == 130
    type_keys(monkeypatch)  # the terminal closes
    code, out, _ = run("enter")
    assert code == 0
    assert out.endswith(SHOW_CURSOR)


def test_enter_needs_a_terminal_with_room(
    run: Run, terminal: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LINES", "10")
    code, _, err = run("enter")
    assert code == 2
    assert "bigger window" in err
    give_stdin(monkeypatch, b"")
    code, _, err = run("enter")
    assert code == 2
    assert "needs a terminal" in err


# Real processes

PRELUDE = f"""
import sys
before = set(sys.modules)
from snapdoku import cli, solver
from snapdoku.board import Board
solver.solve = lambda board, limit=2: solver.SolveResult(
    solver.Status.UNIQUE, (Board.parse({SOLVED!r}),), 1
)
"""


def python(code: str, stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
    return subprocess.run([sys.executable, "-c", PRELUDE + code], input=stdin, capture_output=True)


def test_solving_text_imports_nothing_outside_the_standard_library() -> None:
    done = python(
        f"assert cli.main(['solve', {EASY!r}]) == 0\n"
        "names = {name.partition('.')[0] for name in set(sys.modules) - before}\n"
        "print(sorted(names - set(sys.stdlib_module_names)), file=sys.stderr)"
    )
    assert done.stderr.decode().strip() == "['snapdoku']"


def test_solving_through_real_pipes() -> None:
    done = python("sys.exit(cli.main(['solve', '-']))", EASY.encode())
    assert (done.returncode, done.stderr) == (0, b"")
    assert Board.parse(done.stdout.decode("ascii")).to_line() == SOLVED


def test_a_reader_that_stops_early_causes_no_noise() -> None:
    code = PRELUDE + f"sys.stdin.read()\nsys.exit(cli.main(['solve', {EASY!r}]))"
    with subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as process:
        assert process.stdin and process.stdout and process.stderr
        process.stdout.close()  # before anything is written
        process.stdin.close()
        assert process.stderr.read() == b""
        assert process.wait() == 0


def test_images_work_with_the_real_pillow(
    run: Run, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pillow = pytest.importorskip("PIL.Image")
    monkeypatch.setattr(vision, "scan_and_solve", lambda given: make_scan())
    monkeypatch.setattr(vision, "draw_solution", lambda given, outcome: given.convert("RGBA"))
    source, saved = tmp_path / "source", tmp_path / "saved.jpg"
    pillow.new("RGB", (20, 10)).save(source, "PNG")
    assert run("solve", str(source), "-o", str(saved))[0] == 0
    assert pillow.open(saved).size == (20, 10)
    assert run("solve", str(source), "-o", str(tmp_path / "saved.xyz"))[0] == 2
    source.write_bytes(source.read_bytes()[:40])
    assert run("solve", str(source))[0] == 2


@pytest.mark.parametrize("kind", ["PNG", "JPEG", "MPO", "GIF", "BMP", "TIFF", "WEBP", "AVIF"])
def test_supported_kinds_of_image_open(kind: str) -> None:
    pillow = pytest.importorskip("PIL.Image")
    features = pytest.importorskip("PIL.features")
    if kind in ("WEBP", "AVIF") and not features.check(kind.lower()):
        pytest.skip(f"this Pillow has no {kind}")
    picture, file = pillow.new("RGB", (64, 32), "white"), io.BytesIO()
    # An MPO is a JPEG with more than one picture in it.
    extra = {"save_all": True, "append_images": [picture]} if kind == "MPO" else {}
    picture.save(file, kind, **extra)
    given = cli._Input("picture", file.getvalue())
    assert given.is_image()
    image = cli._open_image(given)
    assert (image.format, image.size) == (kind, (64, 32))


@pytest.mark.parametrize("kind", ["PPM", "ICO", "TGA", "PCX", "DDS"])
def test_other_kinds_of_image_are_refused(kind: str) -> None:
    pillow = pytest.importorskip("PIL.Image")
    file = io.BytesIO()
    pillow.new("RGB", (64, 32)).save(file, kind)
    pillow.open(file).load()  # Pillow itself can open it
    with pytest.raises(cli.CliError, match="Cannot open picture as an image"):
        cli._open_image(cli._Input("picture", file.getvalue()))
