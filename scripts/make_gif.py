"""Draw docs/solve.gif, an animation of the solver working through a hard puzzle.

Run with the vision extra installed: python scripts/make_gif.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from snapdoku import Board, TraceEvent, cell_name, solve, solve_trace

PUZZLE = "800000000003600000070090200050007000000045700000100030001000068008500010090000400"
OUTPUT = Path(__file__).parents[1] / "docs" / "solve.gif"

SCALE = 2  # draw large and shrink, for smooth edges
CELL = 44
MARGIN = 22
CAPTION = 52
SIZE = (CELL * 9 + MARGIN * 2, CELL * 9 + MARGIN * 2 + CAPTION)

PAPER = "#fbf7ee"
INK = "#1f2430"
RULE = "#c9c1b0"
DEDUCED = "#1c6e8c"
GUESS = "#a34700"
GUESS_FILL = "#ffe3bd"
FAILED = "#b3261e"
FAILED_FILL = "#fbd5d0"
DONE = "#2e7d4f"

FRAME_MS = 90
# Show the start step by step, so people can follow it, then speed up.
SLOW_STEPS = 26
FAST_FRAMES = 60


def main() -> None:
    board = Board.parse(PUZZLE)
    events = [event for event in solve_trace(board) if event.kind != "given"]
    last = len(events) - 1
    fast = range(FAST_FRAMES)
    chosen = sorted(
        {*range(SLOW_STEPS), last}
        | {SLOW_STEPS + (last - SLOW_STEPS) * i // FAST_FRAMES for i in fast}
    )

    frames = [draw(board, board.cells, set(), None, "A hard puzzle, with 21 clues", INK)]
    durations = [1500]
    guesses: dict[int, int] = {}
    for number, event in enumerate(events):
        guesses = {cell: digit for cell, digit in guesses.items() if event.cells[cell] == digit}
        if event.kind == "guess" and event.cell is not None and event.digit is not None:
            guesses[event.cell] = event.digit
        if number not in chosen:
            continue
        failed = event.cell if event.kind == "backtrack" else None
        if number == last:
            text, colour = f"Solved in {len(events):,} steps", DONE
        else:
            text, colour = describe(event)
        frames.append(draw(board, event.cells, set(guesses), failed, text, colour))
        durations.append(FRAME_MS * 2 if number < SLOW_STEPS else FRAME_MS)
    durations[-1] = 3500
    assert events[last].cells == solve(board).solutions[0].cells

    # One palette for every frame keeps the file small and the colours steady.
    palette = frames[len(frames) // 2].quantize(48)
    indexed = [frame.quantize(palette=palette, dither=Image.Dither.NONE) for frame in frames]
    OUTPUT.parent.mkdir(exist_ok=True)
    indexed[0].save(
        OUTPUT, save_all=True, append_images=indexed[1:], duration=durations, loop=0, optimize=True
    )
    print(f"{OUTPUT}: {len(frames)} frames, {OUTPUT.stat().st_size / 1024:.0f} KB")


def describe(event: TraceEvent) -> tuple[str, str]:
    where = "" if event.cell is None else cell_name(event.cell)
    if event.kind == "guess":
        return f"Try {event.digit} in {where}", GUESS
    if event.kind == "backtrack":
        return f"Dead end, take {event.digit} back from {where}", FAILED
    return f"So {where} is {event.digit}", DEDUCED


def draw(
    board: Board,
    cells: tuple[int, ...],
    guesses: set[int],
    failed: int | None,
    caption: str,
    caption_colour: str,
) -> Image.Image:
    width, height = SIZE
    image = Image.new("RGB", (width * SCALE, height * SCALE), PAPER)
    pen = ImageDraw.Draw(image)
    digits = ImageFont.load_default(26 * SCALE)

    def corner(row: int, column: int) -> tuple[int, int]:
        return (MARGIN + column * CELL) * SCALE, (MARGIN + row * CELL) * SCALE

    for cell, digit in enumerate(cells):
        x, y = corner(*divmod(cell, 9))
        fill = FAILED_FILL if cell == failed else GUESS_FILL if cell in guesses else None
        if fill:
            pen.rectangle((x, y, x + CELL * SCALE, y + CELL * SCALE), fill=fill)
        if digit:
            colour = INK if board.cells[cell] else GUESS if cell in guesses else DEDUCED
            middle = (x + CELL * SCALE // 2, y + CELL * SCALE // 2)
            bold = SCALE // 2 if board.cells[cell] else 0
            pen.text(middle, str(digit), colour, digits, "mm", stroke_width=bold)

    for thick in (False, True):
        for i in range(10):
            if (i % 3 == 0) == thick:
                line = {"fill": INK if thick else RULE, "width": (3 if thick else 1) * SCALE}
                pen.line((*corner(i, 0), *corner(i, 9)), **line)
                pen.line((*corner(0, i), *corner(9, i)), **line)

    where = (width * SCALE // 2, (MARGIN * 2 + CELL * 9 + CAPTION // 2 - 8) * SCALE)
    pen.text(where, caption, caption_colour, ImageFont.load_default(18 * SCALE), "mm")
    return image.resize(SIZE, Image.Resampling.LANCZOS)


if __name__ == "__main__":
    main()
