"""The `snapdoku` command.

Answers go to stdout and messages to stderr. Exit codes: 0 for success, 1 for a puzzle without
exactly one solution, 2 for bad input, 3 for an image that could not be read or trusted.
"""

from __future__ import annotations

import argparse
import errno
import importlib
import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import warnings
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import snapdoku
from snapdoku import generator, render, solver, techniques
from snapdoku.board import Board, BoardError, cell_name
from snapdoku.render import Console, Style
from snapdoku.solver import SolveResult, Status
from snapdoku.techniques import Explanation, Step

if TYPE_CHECKING:
    from PIL import Image

    from snapdoku.vision import ScanResult

OK = 0
NOT_SOLVED = 1
BAD_INPUT = 2
BAD_IMAGE = 3
INTERRUPTED = 130  # what a shell reports for a program stopped by Ctrl+C

VISION_INSTALL = 'pip install "snapdoku[vision] @ git+https://github.com/morganzwest/snapdoku"'


class CliError(Exception):
    """A problem to report to the user, and the exit code it leads to."""

    def __init__(self, message: str, code: int = BAD_INPUT) -> None:
        super().__init__(message)
        self.code = code


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return its exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        # A file name or message the console cannot show must not stop the program.
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")
    try:
        code = _run(args)
        sys.stdout.flush()
        return code
    except SystemExit as stop:  # argparse has printed its help or its error
        return stop.code if isinstance(stop.code, int) else OK if stop.code is None else BAD_INPUT
    except KeyboardInterrupt:
        return INTERRUPTED
    except CliError as error:
        _say(str(error))
        return error.code
    except Exception as error:
        if _reader_has_gone(error):
            # Stop Python complaining when it flushes at exit.
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
            return OK
        _say(f"Unexpected error: {type(error).__name__}: {error}")
        return BAD_INPUT


def _reader_has_gone(error: Exception) -> bool:
    """Recognise writing to a pipe that was closed early, as `head` does."""
    if isinstance(error, BrokenPipeError):
        return True
    # Windows calls it an invalid argument. A bad path has the same code, but names the file.
    invalid = isinstance(error, OSError) and error.errno == errno.EINVAL and not error.filename
    return invalid and sys.platform == "win32"


def _run(args: list[str]) -> int:
    if args[:1] == ["bench"]:  # it has its own options, so the parser below must not see them
        return _bench(args[1:])
    options = _parser().parse_args(args)
    command: Callable[[argparse.Namespace], int] = options.command
    return command(options)


def _say(message: str) -> None:
    print(message, file=sys.stderr)


# Options --------------------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="snapdoku",
        description="Solve Sudoku from text, screenshots and photos.",
        epilog="solve, explain, hint, rate and generate accept --json. "
        "Exit codes: 0 success; 1 the puzzle is invalid, unsolvable or has several "
        "solutions; 2 bad arguments or unreadable input; 3 no grid was found in the image, or "
        "the read could not be trusted.",
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"snapdoku {snapdoku.__version__}")
    commands = parser.add_subparsers(title="commands", required=True, metavar="COMMAND")

    def add(name: str, command: Callable[[argparse.Namespace], int], text: str) -> Any:
        sub = commands.add_parser(name, help=text, description=text, allow_abbrev=False)
        sub.set_defaults(command=command)
        return sub

    solve = add("solve", _solve, "Solve a puzzle, and check that it has only one solution.")
    solve.add_argument(
        "source",
        nargs="?",
        metavar="FILE | IMAGE | PUZZLE | -",
        help="a text file, an image, 81 characters with 0 or . for blanks, or - for stdin",
    )
    solve.add_argument("--clipboard", action="store_true", help="read an image from the clipboard")
    solve.add_argument(
        "--watch",
        action="store_true",
        help="animate the search. One that would take more than "
        f"{render.LONGEST_SECONDS} seconds is fast-forwarded through the middle",
    )
    solve.add_argument(
        "--speed",
        type=_speed,
        metavar="N",
        help=f"steps per second for --watch, from 1 to 1000 (default {render.DEFAULT_SPEED:g})",
    )
    solve.add_argument(
        "--first",
        action="store_true",
        help="stop at the first solution, without checking that it is the only one. Images are "
        "always checked, because that is how misread digits are caught",
    )
    solve.add_argument("--json", action="store_true", help="machine-readable output")
    solve.add_argument(
        "-o", "--output", metavar="IMAGE", help="save the image with the answer drawn on it"
    )

    for name, command, text in (
        ("explain", _explain, "Explain every step, in words."),
        ("hint", _hint, "Give the next step only."),
        ("rate", _rate, "Rate the difficulty: easy, medium, hard or expert."),
    ):
        sub = add(name, command, text)
        sub.add_argument(
            "source", metavar="PUZZLE", help="81 characters, a text file, or - for stdin"
        )
        sub.add_argument("--json", action="store_true", help="machine-readable output")

    generate = add("generate", _generate, "Make a new puzzle with exactly one solution.")
    generate.add_argument("--difficulty", choices=("easy", "medium", "hard", "expert"))
    generate.add_argument("--clues", type=_clues, metavar="N", help="how many digits to give")
    generate.add_argument(
        "--seed", type=int, metavar="N", help="make the same puzzle again from the same number"
    )
    generate.add_argument(
        "--line", action="store_true", help="print each puzzle as 81 digits on one line"
    )
    generate.add_argument(
        "--count", type=_count, default=1, metavar="N", help="how many puzzles to make"
    )
    generate.add_argument("--json", action="store_true", help="machine-readable output")

    add("enter", _enter, "Type a puzzle into a coloured grid.")
    commands.add_parser("bench", help="Time the solver. See `snapdoku bench --help`.")
    return parser


def _speed(text: str) -> float:
    with suppress(ValueError):
        if 1 <= (speed := float(text)) <= 1000:
            return speed
    raise argparse.ArgumentTypeError("must be a number from 1 to 1000")


def _clues(text: str) -> int:
    with suppress(ValueError):
        if 17 <= (clues := int(text)) <= 81:
            return clues
    raise argparse.ArgumentTypeError(
        "must be a whole number from 17 to 81, because no puzzle with fewer has one solution"
    )


def _count(text: str) -> int:
    with suppress(ValueError):
        if (count := int(text)) >= 1:
            return count
    raise argparse.ArgumentTypeError("must be a whole number of 1 or more")


# Input ----------------------------------------------------------------------------------------

_IMAGE_STARTS = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",  # JPEG
    b"GIF87a",
    b"GIF89a",
    b"BM",
    b"II*\0",  # TIFF
    b"MM\0*",
)


@dataclass(frozen=True, slots=True)
class _Input:
    """What the user gave us. `name` is how to refer to it in messages."""

    name: str
    data: bytes

    def is_image(self) -> bool:
        head = self.data[:12]
        return (
            head.startswith(_IMAGE_STARTS)
            or (head[:4] == b"RIFF" and head[8:] == b"WEBP")
            or (head[:2] == b"\0\0" and head[4:8] == b"ftyp")  # HEIC and AVIF, after a length
        )

    def board(self) -> Board:
        # Windows PowerShell 5 writes UTF-16 when output is redirected to a file.
        utf16 = self.data.startswith((b"\xff\xfe", b"\xfe\xff"))
        try:
            text = self.data.decode("utf-16" if utf16 else "utf-8-sig")
        except UnicodeDecodeError:
            text = "\0"
        if "\0" in text:
            raise CliError(f"{self.name} is not text, or an image of a kind we recognise.")
        try:
            return Board.parse(text)
        except BoardError as error:
            raise CliError(f"Cannot read a puzzle from {self.name}. {error}") from None


def _read_input(source: str) -> _Input:
    if source == "-":
        if sys.stdin.isatty():
            end = "Ctrl+Z then Enter" if sys.platform == "win32" else "Ctrl+D"
            _say(f"Type or paste a puzzle, then press {end}.")
        return _Input("stdin", sys.stdin.buffer.read())
    if os.path.isfile(source):
        return _read_file(source)
    if os.path.isdir(source):
        raise CliError(f"{source} is a folder.")
    if any(char.isalpha() for char in source):
        raise CliError(f"There is no file called {source}, and it is not a puzzle.")
    return _Input("the text given", source.encode(errors="replace"))


def _read_file(path: str) -> _Input:
    try:
        return _Input(path, Path(path).read_bytes())
    except OSError as error:
        raise CliError(f"Cannot read {path}: {error.strerror}.") from None


def _read_board(source: str) -> Board:
    given = _read_input(source)
    if given.is_image():
        raise CliError("This command needs a puzzle as text. Use `snapdoku solve` for images.")
    return given.board()


@contextmanager
def _needs_vision() -> Iterator[None]:
    """Explain how to install the vision extra if something in it is missing."""
    try:
        yield
    except ModuleNotFoundError as error:
        if (error.name or "").partition(".")[0] not in ("PIL", "numpy", "cv2"):
            raise
        raise CliError(f"Reading images needs an extra. Run: {VISION_INSTALL}") from None
    except ImportError as error:
        raise CliError(
            f"The image libraries are installed but do not load: {error}\n"
            f"Try reinstalling them: {VISION_INSTALL} --force-reinstall"
        ) from None


def _open_image(given: _Input) -> Image.Image:
    with _needs_vision():
        from PIL import Image

        from snapdoku.vision import IMAGE_FORMATS
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(given.data), formats=IMAGE_FORMATS)
            image.load()
    except Image.DecompressionBombError:
        raise CliError(f"{given.name} is too large. Shrink or crop it and try again.") from None
    except Exception:  # Pillow raises many kinds of error for damaged files
        raise _cannot_open(given.name) from None
    if image.mode == "LAB":
        raise CliError(f"{given.name} uses LAB colour. Save it as a PNG or JPEG and try again.")
    return image


def _cannot_open(name: str) -> CliError:
    return CliError(
        f"Cannot open {name} as an image. It may be damaged, or of a kind that is not supported, "
        "such as HEIC."
    )


def _clipboard_command() -> list[str] | None:
    """The command that prints a copied image, or None to leave it to Pillow.

    On Linux, Pillow runs the same commands but opens every kind of image it knows.
    """
    if sys.platform in ("win32", "darwin"):
        return None
    wayland, x11 = bool(os.getenv("WAYLAND_DISPLAY")), bool(os.getenv("DISPLAY"))
    if (wayland or not x11) and shutil.which("wl-paste"):
        return ["wl-paste", "-t", "image"]
    if not wayland and shutil.which("xclip"):
        return ["xclip", "-selection", "clipboard", "-t", "image/png", "-o"]
    return None  # Pillow says what to install


def _clipboard_image() -> Image.Image:
    with _needs_vision():
        from PIL import ImageGrab

        from snapdoku.vision import IMAGE_FORMATS
    try:
        if command := _clipboard_command():
            done = subprocess.run(command, capture_output=True)
            if done.returncode:
                reason = done.stderr.decode(errors="replace").strip()
                raise CliError(f"There is no image on the clipboard. {reason}".rstrip())
            return _open_image(_Input("the clipboard", done.stdout))
        found = ImageGrab.grabclipboard()
    except (NotImplementedError, OSError) as error:
        raise CliError(
            f"Cannot read images from the clipboard here: {error}\n"
            "Save the image to a file and pass its name."
        ) from None
    if isinstance(found, list):  # files copied in a file manager
        for path in found:
            if os.path.isfile(path) and (given := _read_file(path)).is_image():
                _say(f"Reading {path}.")
                return _open_image(given)
        raise CliError("The files on the clipboard are not images.")
    if found is None:
        raise CliError("There is no image on the clipboard.")
    if found.format not in (*IMAGE_FORMATS, "DIB"):  # DIB is how Windows copies a bitmap
        raise _cannot_open("the clipboard")
    return found


# solve ----------------------------------------------------------------------------------------


def _solve(options: argparse.Namespace) -> int:
    if options.clipboard and options.source is not None:
        raise CliError("Give a puzzle or --clipboard, not both.")
    if options.watch and options.json:
        raise CliError("--watch and --json cannot be used together.")
    if options.speed is not None and not options.watch:
        raise CliError("--speed only works with --watch.")
    if options.clipboard:
        return _solve_image(options, _clipboard_image())
    if options.source is None and sys.stdin.isatty():
        raise CliError("Give a file, an image, a puzzle, - for stdin, or --clipboard.")
    given = _read_input("-" if options.source is None else options.source)
    if given.is_image():
        return _solve_image(options, _open_image(given))
    if options.output:
        raise CliError("--output draws on an image, so it needs one to start from.")
    return _solve_text(options, given.board())


def _solve_text(options: argparse.Namespace, board: Board) -> int:
    result = solver.solve(board, limit=1 if options.first else 2)
    if options.json:
        _print_json(_describe(board, result))
    shown = _watch(options, board) if options.watch and result.status != Status.INVALID else None
    if not _is_answer(result):
        _say(_problem(result))
        return NOT_SOLVED
    answer = result.solutions[0]
    if not options.json and shown != answer.cells:
        console = Console(sys.stdout)
        console.print(console.grid(answer.cells, _answer_styles(board)))
    return OK


def _solve_image(options: argparse.Namespace, image: Image.Image) -> int:
    with _needs_vision():
        from snapdoku import vision
    try:
        with _needs_vision():
            outcome = vision.scan_and_solve(image)
    except vision.GridNotFound as error:
        raise CliError(str(error) or "No Sudoku grid was found in the image.", BAD_IMAGE) from None

    read, result = outcome.scan.board, outcome.result
    board = _corrected(outcome)
    if options.json:
        _print_json(_describe(board, result) | _describe_scan(outcome))
    if options.first:
        _say("Images are always checked for a second solution, so --first has no effect.")
    if options.watch and result.status != Status.INVALID:
        _watch(options, board)

    marks = dict.fromkeys(outcome.doubtful, Style.DOUBTFUL)
    marks |= {cell: Style.CORRECTED for cell, _, _ in outcome.corrections}
    solved = _is_answer(result)
    if not options.json:
        # The digits read are part of the answer. They are the only way to see a misread.
        console = Console(sys.stdout if solved else sys.stderr)
        grid = console.grid(read.cells, marks)
        if solved:
            answer = result.solutions[0].cells
            styles = _answer_styles(board) | marks
            console.print(render.beside(grid, console.grid(answer, styles), ("Read", "Answer")))
        else:
            console.print(["Read", *grid])
    for line in _scan_notes(outcome):
        _say(line)
    if not solved:
        _say(_problem(result))
        if result.status == Status.MULTIPLE:
            _say("Compare the grid with the image, in case a digit was missed.")
        elif not outcome.doubtful:
            _say("Every digit was read clearly, so the puzzle itself may have a mistake.")
            _say("Compare the grid with the image to be sure.")
            return NOT_SOLVED
        else:
            _say("A digit was probably misread. Compare the grid with the image.")
        return BAD_IMAGE
    if options.output:
        _save_drawing(options.output, image, outcome)
    return OK


def _save_drawing(path: str, image: Image.Image, outcome: ScanResult) -> None:
    from snapdoku import vision

    with _needs_vision():
        drawn = vision.draw_solution(image, outcome)
    if Path(path).suffix.lower() in (".jpg", ".jpeg"):
        drawn = drawn.convert("RGB")  # JPEG has no transparency
    # Most kinds of file only get these if they are passed, whatever the image itself has.
    details = {key: drawn.info[key] for key in ("icc_profile", "dpi") if key in drawn.info}
    try:
        drawn.save(path, **details)
    except (OSError, ValueError) as error:
        raise CliError(f"Cannot save {path}: {error}") from None
    _say(f"Saved {path}.")


def _watch(options: argparse.Namespace, board: Board) -> tuple[int, ...] | None:
    """Animate the search and return the last board shown, or None if it cannot be shown."""
    console = Console(sys.stdout)
    if not console.live or not console.has_room():
        reason = "the window is too small" if console.live else "this is not a terminal"
        _say(f"Not animating, because {reason}.")
        return None
    return render.play(board, solver.solve_trace, console, options.speed or render.DEFAULT_SPEED)


def _is_answer(result: SolveResult) -> bool:
    return result.status in (Status.UNIQUE, Status.SOLVED)


def _answer_styles(board: Board) -> dict[int, Style]:
    return {cell: Style.DEDUCED for cell, digit in enumerate(board.cells) if not digit}


def _corrected(outcome: ScanResult) -> Board:
    cells = list(outcome.scan.board.cells)
    for cell, _, digit in outcome.corrections:
        cells[cell] = digit
    return Board(tuple(cells))


def _problem(result: SolveResult) -> str:
    """Say why there is no answer to give."""
    if result.status == Status.INVALID:
        return "\n".join(["This puzzle breaks the rules:", *map(str, result.conflicts)])
    if result.status == Status.MULTIPLE:
        message = "This puzzle has more than one solution."
        if len(result.solutions) > 1:
            one, other = result.solutions[0].cells, result.solutions[1].cells
            cell = next(cell for cell in range(81) if one[cell] != other[cell])
            message += f" For example, {cell_name(cell)} can be {one[cell]} or {other[cell]}."
        return message
    return "This puzzle has no solution."


def _scan_notes(outcome: ScanResult) -> list[str]:
    """Report a turned picture, corrected and doubtful cells, and marks that may be a clue."""

    def named(digit: int) -> str:
        return str(digit) if digit else "blank"

    notes = []
    if outcome.scan.turned:
        way = "upside down" if outcome.scan.turned == 180 else "on its side"
        notes.append(f"The picture is {way}, so it was turned to read the puzzle.")
    notes += [
        f"Read {cell_name(cell)} as {named(read)}, corrected to {named(corrected)}."
        for cell, read, corrected in outcome.corrections
    ]
    reads = outcome.scan.reads
    notes += [
        f"Not sure about {cell_name(cell)}: read as {named(reads[cell].digit)}, "
        f"{reads[cell].confidence:.0%} confident."
        for cell in outcome.doubtful
    ]
    if outcome.result.status == Status.MULTIPLE:
        inked = [cell for cell, read in enumerate(reads) if not read.digit and read.ink > 0]
        inked.sort(key=lambda cell: -reads[cell].ink)
        if inked:
            names = ", ".join(map(cell_name, inked[:5]))
            notes.append(f"Read as blank, but not empty: {names}.")
    return notes


# JSON -----------------------------------------------------------------------------------------


def _print_json(value: Any) -> None:
    print(json.dumps(value, indent=2))


def _describe_step(step: Step) -> dict[str, Any]:
    return {
        "technique": step.technique,
        "level": step.level,
        "placements": [
            {"cell": cell_name(cell), "digit": digit} for cell, digit in step.placements
        ],
        "eliminations": [
            {"cell": cell_name(cell), "digit": digit} for cell, digit in step.eliminations
        ],
        "reason": step.reason,
    }


def _describe_explanation(board: Board, explanation: Explanation) -> dict[str, Any]:
    return {
        "puzzle": board.to_line(),
        "difficulty": explanation.difficulty,
        "finished": explanation.finished,
        "steps": [_describe_step(step) for step in explanation.steps],
    }


def _describe_generated(board: Board, seed: int) -> dict[str, Any]:
    solution = solver.solve(board, limit=1).solutions[0].to_line()
    return {
        "puzzle": board.to_line(),
        "solution": solution,
        "difficulty": techniques.explain(board).difficulty,
        "clues": 81 - board.cells.count(0),
        "seed": seed,
    }


def _describe(board: Board, result: SolveResult) -> dict[str, Any]:
    return {
        "status": str(result.status),
        "puzzle": board.to_line(),
        "solution": result.solutions[0].to_line() if _is_answer(result) else None,
        "solutions": [solution.to_line() for solution in result.solutions],
        "nodes": result.nodes,
        "conflicts": [
            {
                "unit": conflict.unit,
                "digit": conflict.digit,
                "cells": [cell_name(cell) for cell in conflict.cells],
            }
            for conflict in result.conflicts
        ],
    }


def _describe_scan(outcome: ScanResult) -> dict[str, Any]:
    reads = outcome.scan.reads
    # NumPy numbers are not JSON, so convert whatever came from the reader.
    return {
        "read": outcome.scan.board.to_line(),
        "turned": outcome.scan.turned,
        "corrections": [
            {"cell": cell_name(cell), "read": int(read), "corrected": int(corrected)}
            for cell, read, corrected in outcome.corrections
        ],
        "doubtful": [
            {
                "cell": cell_name(cell),
                "read": int(reads[cell].digit),
                "confidence": round(float(reads[cell].confidence), 4),
            }
            for cell in outcome.doubtful
        ],
    }


# The other commands ---------------------------------------------------------------------------


def _proper_puzzle(source: str) -> Board:
    """Read a puzzle, and refuse one that does not have exactly one solution."""
    board = _read_board(source)
    result = solver.solve(board)
    if result.status != Status.UNIQUE:
        raise CliError(_problem(result), NOT_SOLVED)
    return board


def _explain(options: argparse.Namespace) -> int:
    board = _proper_puzzle(options.source)
    explanation = techniques.explain(board)
    if options.json:
        _print_json(_describe_explanation(board, explanation))
        return OK
    for number, step in enumerate(explanation.steps, start=1):
        print(f"{number}. {step.technique}: {step.reason}")
    if not explanation.finished:
        print("No technique we know goes further. The rest needs trial and error.")
    print(f"Difficulty: {explanation.difficulty}")
    return OK


def _hint(options: argparse.Namespace) -> int:
    board = _proper_puzzle(options.source)
    solved = all(board.cells)
    step = None if solved else techniques.hint(board)
    if options.json:
        _print_json(
            {
                "puzzle": board.to_line(),
                "solved": solved,
                "step": _describe_step(step) if step is not None else None,
            }
        )
        return OK
    if solved:
        print("This puzzle is already solved.")
    elif step:
        print(f"{step.technique}: {step.reason}")
    else:
        print("No technique we know helps here. The next step needs trial and error.")
    return OK


def _rate(options: argparse.Namespace) -> int:
    board = _proper_puzzle(options.source)
    difficulty = techniques.explain(board).difficulty
    if options.json:
        _print_json({"puzzle": board.to_line(), "difficulty": difficulty})
        return OK
    print(difficulty)
    return OK


def _generate(options: argparse.Namespace) -> int:
    if options.line and options.json:
        raise CliError("--line and --json cannot be used together.")
    count: int = options.count
    base_seed: int | None = options.seed
    if options.json and base_seed is None:
        base_seed = secrets.randbits(32)
    generated: list[tuple[Board, int | None]] = []
    try:
        for index in range(count):
            seed = None if base_seed is None else base_seed + index
            board = generator.generate(
                seed=seed, clues=options.clues, difficulty=options.difficulty
            )
            generated.append((board, seed))
    except (ValueError, RuntimeError) as error:
        raise CliError(f"Cannot make that puzzle. {error}") from None

    if options.json:
        items = [_describe_generated(board, seed) for board, seed in generated if seed is not None]
        _print_json(items[0] if count == 1 else items)
        return OK
    if options.line:
        for board, _ in generated:
            print(board.to_line())
        return OK
    console = Console(sys.stdout)
    for index, (board, _) in enumerate(generated):
        if index:
            print()
        console.print(console.grid(board.cells))
    return OK


def _enter(options: argparse.Namespace) -> int:
    console = Console(sys.stdout)
    if not sys.stdin.isatty() or not console.live:
        raise CliError("`enter` needs a terminal. To solve a file or a pipe, use `snapdoku solve`.")
    if not console.has_room():
        raise CliError("`enter` needs a bigger window.")
    answer: Board | None = None

    def check(board: Board) -> str | None:
        nonlocal answer
        result = solver.solve(board)
        if not _is_answer(result):
            return _problem(result).splitlines()[-1]
        answer = result.solutions[0]
        return None

    try:
        with render.open_keyboard(sys.stdout) as read:
            board = render.edit(read, console, check)
    except EOFError:  # the terminal was closed
        return OK
    if board is not None and answer is not None:
        console.print(console.grid(answer.cells, _answer_styles(board)))
    return OK


def _bench(args: list[str]) -> int:
    try:
        bench = importlib.import_module("snapdoku.bench")
    except ModuleNotFoundError as error:
        if error.name != "snapdoku.bench":
            raise
        raise CliError("This copy of snapdoku does not include the benchmarks.") from None
    return int(bench.main(args))
