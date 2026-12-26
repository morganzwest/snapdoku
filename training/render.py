"""Draw random Sudoku boards that look like screenshots and photos.

Everything is driven by one `random.Random`, so the same seed gives the same image. The training
boards are only arrangements of digits without conflicts, because the reader never looks at the
rules. The boards for measuring whole answers are proper puzzles, from `random_puzzle`.

    python training/render.py --count 24 --split train --out training/out/preview.png
"""

from __future__ import annotations

import argparse
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from snapdoku.generator import generate
from snapdoku.solver import solve

Array = np.ndarray[Any, np.dtype[Any]]
Colour = tuple[int, int, int]
Font = ImageFont.FreeTypeFont

SCREENSHOTS = ("light", "dark", "coloured", "pencil", "cropped", "small")
DAMAGED = ("jpeg", "blur", "noise")
PHOTOS = ("perspective", "lighting", "curved")
CATEGORIES = SCREENSHOTS + DAMAGED + PHOTOS


@dataclass(frozen=True)
class Sample:
    """A rendered image with its label."""

    image: Image.Image
    cells: tuple[int, ...]
    corners: Array  # clockwise from the top left, in image pixels
    category: str
    notes: dict[int, tuple[int, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class Theme:
    page: Colour
    cell: Colour
    given: Colour
    entered: Colour
    note: Colour
    thin: Colour
    thick: Colour


def render(
    rng: random.Random,
    category: str,
    fonts: Sequence[Path] | None,
    cells: tuple[int, ...] | None = None,
) -> Sample:
    """Render one board, or a random one that may have many solutions if `cells` is not given.

    Without `fonts`, use the one built into Pillow.
    """
    if category not in CATEGORIES:
        raise ValueError(f"Unknown category: {category}")
    screenshot = category not in PHOTOS
    theme = _theme(rng, dark=category == "dark" or (category == "pencil" and rng.random() < 0.3))
    if category in PHOTOS:
        theme = _paper(rng)
    cells = cells or random_cells(rng)
    notes = _notes(rng, cells, category)
    canvas, corners = _board(rng, theme, cells, notes, category, fonts)
    if category != "cropped":
        canvas, corners = _surround(rng, theme, canvas, corners, fonts, screenshot)
    pixels = np.asarray(canvas)
    if category in PHOTOS:
        pixels, corners = _photograph(rng, pixels, corners, category)
    elif category == "small":
        pixels, corners = _resize(pixels, corners, rng.uniform(200, 330) / _span(corners))
    elif category == "jpeg":
        pixels, corners = _resize(pixels, corners, rng.uniform(280, 700) / _span(corners))
        pixels = _jpeg(pixels, rng.randint(12, 40))
    elif category == "blur":
        cell = _span(corners) / 9
        pixels = cv2.GaussianBlur(pixels, (0, 0), cell * rng.uniform(0.025, 0.065))
    elif category == "noise":
        pixels = _noise(rng, pixels, rng.uniform(8, 28))
    elif rng.random() < 0.4:
        pixels = _jpeg(pixels, rng.randint(70, 95))
    return Sample(Image.fromarray(pixels), cells, corners, category, notes)


def random_cells(rng: random.Random, clues: int | None = None) -> tuple[int, ...]:
    """Shuffle a solved grid and blank some of it."""
    digits = rng.sample(range(1, 10), 9)
    rows, columns = (
        [band * 3 + line for band in rng.sample(range(3), 3) for line in rng.sample(range(3), 3)]
        for _ in range(2)
    )
    grid = [digits[(r * 3 + r // 3 + c) % 9] for r in rows for c in columns]
    if clues is None:
        clues = rng.randint(17, 40) if rng.random() < 0.7 else rng.randint(40, 81)
    kept = set(rng.sample(range(81), clues))
    return tuple(digit if cell in kept else 0 for cell, digit in enumerate(grid))


def random_puzzle(rng: random.Random) -> tuple[int, ...]:
    """Make a puzzle with one solution, and with some clues that are not needed, as most have."""
    puzzle = generate(rng.getrandbits(32))
    answer = solve(puzzle).solutions[0].cells
    blank = [cell for cell in range(81) if not puzzle.cells[cell]]
    extra = rng.randint(0, 14) if rng.random() < 0.7 else rng.randint(14, len(blank))
    shown = set(rng.sample(blank, extra))
    return tuple(
        digit if cell in shown else puzzle.cells[cell] for cell, digit in enumerate(answer)
    )


# Colours


def _shade(rng: random.Random, low: int, high: int, tint: int = 0) -> Colour:
    base = rng.randint(low, high)
    r, g, b = (max(0, min(255, base + rng.randint(-tint, tint))) for _ in range(3))
    return r, g, b


def _theme(rng: random.Random, dark: bool) -> Theme:
    if dark:
        cell = _shade(rng, 8, 60, 10)
        return Theme(
            page=_shade(rng, 0, 50, 8),
            cell=cell,
            given=_shade(rng, 190, 255, 15),
            entered=(rng.randint(90, 150), rng.randint(160, 210), rng.randint(215, 255)),
            note=_shade(rng, 120, 190, 15),
            thin=_shade(rng, 75, 130, 10),
            thick=_shade(rng, 120, 230, 10),
        )
    return Theme(
        page=_shade(rng, 225, 255, 8),
        cell=(255, 255, 255) if rng.random() < 0.6 else _shade(rng, 232, 255, 8),
        given=_shade(rng, 0, 70, 20),
        entered=rng.choice(
            [(30, 90, 200), (50, 110, 220), (20, 120, 90), (70, 70, 160), (190, 50, 50)]
        ),
        note=_shade(rng, 80, 150, 15),
        thin=_shade(rng, 100, 205, 10),
        thick=_shade(rng, 0, 90, 15),
    )


def _paper(rng: random.Random) -> Theme:
    paper = _shade(rng, 205, 250, 10)
    ink = _shade(rng, 10, 75, 8)
    return Theme(paper, paper, ink, ink, ink, _shade(rng, 20, 130, 6), ink)


# Drawing


@lru_cache(maxsize=512)
def _load_font(path: Path | None, size: int, weight: float) -> Font:
    if path is None:
        font = ImageFont.load_default(size)
        assert isinstance(font, ImageFont.FreeTypeFont)
        return font
    font = ImageFont.truetype(str(path), size)
    if "[" in path.name:
        axes = font.get_variation_axes()
        values = []
        for axis in axes:
            low, high = float(axis["minimum"] or 0), float(axis["maximum"] or 0)
            name = axis["name"]
            name = name.decode() if isinstance(name, bytes) else str(name)
            if name.lower() == "weight":
                # Hairline weights are not used for puzzles.
                low = min(max(low, 300.0), high)
                values.append(low + weight * (min(high, 800.0) - low))
            else:
                values.append(float(axis["default"] or 0))
        font.set_variation_by_axes(values)
    return font


def _fit_font(path: Path | None, digit_height: float, weight: float) -> Font:
    """Pick the size at which an 8 has the wanted height."""
    probe = _load_font(path, 100, weight)
    box = probe.getbbox("8")
    return _load_font(path, max(5, round(100 * digit_height / (box[3] - box[1]))), weight)


def _notes(rng: random.Random, cells: Sequence[int], category: str) -> dict[int, tuple[int, ...]]:
    share = {"pencil": rng.uniform(0.4, 1), "dark": 0.1, "coloured": 0.1}.get(category, 0.0)
    if category in ("dark", "coloured") and rng.random() < 0.6:
        share = 0.0
    return {
        cell: tuple(sorted(rng.sample(range(1, 10), rng.randint(1, 6))))
        for cell, digit in enumerate(cells)
        if not digit and rng.random() < share
    }


def _board(
    rng: random.Random,
    theme: Theme,
    cells: Sequence[int],
    notes: dict[int, tuple[int, ...]],
    category: str,
    fonts: Sequence[Path] | None,
) -> tuple[Image.Image, Array]:
    cell = rng.randint(38, 110)
    if category in ("small", "jpeg"):
        cell = rng.randint(50, 80)
    thin = max(1, round(cell * rng.choice([0.012, 0.02, 0.03, 0.045])))
    thick = max(thin + 1, round(cell * rng.uniform(0.04, 0.09)))
    border = thick if rng.random() < 0.85 else thin
    gaps = rng.random() < 0.08 and category not in PHOTOS  # separate tiles, no lines
    if rng.random() < 0.08:
        thick = thin  # boxes told apart by shading only, or not at all
    size = cell * 9
    margin = border + (0 if category == "cropped" else 2)
    canvas = Image.new("RGB", (size + 2 * margin, size + 2 * margin), theme.page)
    draw = ImageDraw.Draw(canvas)
    fills = _fills(rng, theme, category)

    def left(index: int) -> int:
        return margin + index * cell

    draw.rectangle((margin, margin, margin + size - 1, margin + size - 1), fill=theme.cell)
    for index, fill in enumerate(fills):
        x, y = left(index % 9), left(index // 9)
        if gaps:
            pad = max(1, round(cell * 0.04))
            box = (x + pad, y + pad, x + cell - pad, y + cell - pad)
            draw.rounded_rectangle(box, cell * 0.08, fill=fill)
        else:
            draw.rectangle((x, y, x + cell - 1, y + cell - 1), fill=fill)
    if gaps:
        _between_tiles(draw, theme, margin, cell)
    else:
        _lines(rng, draw, theme, margin, cell, thin, thick, border, category)

    path = rng.choice(list(fonts)) if fonts else None
    weight = rng.random()
    height = cell * rng.uniform(0.36, 0.72)
    font = _fit_font(path, height, weight)
    widest = max(font.getlength(str(d)) for d in range(1, 10))
    if widest > 0.8 * cell:
        font = _fit_font(path, height * 0.8 * cell / widest, weight)
    solving = category in ("light", "dark", "coloured", "pencil") and rng.random() < 0.4
    entered_font = _fit_font(path, height, weight * 0.5) if solving else font
    dx, dy = (rng.uniform(-0.05, 0.05) * cell for _ in range(2))
    note_font = _fit_font(path, cell * rng.uniform(0.16, 0.22), weight * 0.6)
    packed = rng.random() < 0.2
    for index, digit in enumerate(cells):
        x, y = left(index % 9) + cell / 2, left(index // 9) + cell / 2
        if digit:
            mine = solving and rng.random() < 0.4
            colour = theme.entered if mine else theme.given
            _text(draw, x + dx, y + dy, str(digit), entered_font if mine else font, colour)
        for place, note in enumerate(notes.get(index, ())):
            spot = place if packed else note - 1
            step = cell * 0.29
            _text(
                draw,
                x + (spot % 3 - 1) * step,
                y + (spot // 3 - 1) * step,
                str(note),
                note_font,
                theme.note,
            )
    end = margin + size
    corners = np.array([[margin, margin], [end, margin], [end, end], [margin, end]], np.float32)
    return canvas, corners


def _text(
    draw: ImageDraw.ImageDraw, x: float, y: float, text: str, font: Font, colour: Colour
) -> None:
    # Line digits up on the box of an 8, as a layout engine would, so old-style digits hang.
    box = font.getbbox("8")
    draw.text(
        (x - font.getlength(text) / 2, y - (box[1] + box[3]) / 2), text, font=font, fill=colour
    )


def _fills(rng: random.Random, theme: Theme, category: str) -> list[Colour]:
    fills = [theme.cell] * 81

    def nudge(colour: Colour, amount: int) -> Colour:
        sign = -1 if sum(theme.cell) > 380 else 1
        r, g, b = (
            max(0, min(255, c + sign * round(amount * rng.uniform(0.3, 1.2)))) for c in colour
        )
        return r, g, b

    shaded = category == "coloured" or rng.random() < 0.12
    if shaded:
        fill = nudge(theme.cell, rng.randint(12, 60 if category == "coloured" else 30))
        for cell in range(81):
            if (cell // 27 + cell % 9 // 3) % 2:
                fills[cell] = fill
    if category == "coloured":
        style = rng.choice(["selection", "scatter", "both"])
        if style != "scatter":
            chosen = rng.randrange(81)
            tint = nudge(theme.cell, 45)
            for cell in range(81):
                same_box = cell // 27 == chosen // 27 and cell % 9 // 3 == chosen % 9 // 3
                if cell // 9 == chosen // 9 or cell % 9 == chosen % 9 or same_box:
                    fills[cell] = tint
            fills[chosen] = nudge(theme.cell, 90)
        if style != "selection":
            tints = [nudge(theme.cell, 80) for _ in range(rng.randint(1, 5))]
            for cell in rng.sample(range(81), rng.randint(5, 50)):
                fills[cell] = rng.choice(tints)
    return fills


def _between_tiles(draw: ImageDraw.ImageDraw, theme: Theme, margin: int, cell: int) -> None:
    for k in range(10):
        at = margin + k * cell
        width = max(3, round(cell * (0.14 if k % 3 == 0 else 0.07)))
        end = margin + 9 * cell
        draw.line((at, margin, at, end), fill=theme.thin, width=width)
        draw.line((margin, at, end, at), fill=theme.thin, width=width)


def _lines(
    rng: random.Random,
    draw: ImageDraw.ImageDraw,
    theme: Theme,
    margin: int,
    cell: int,
    thin: int,
    thick: int,
    border: int,
    category: str,
) -> None:
    end = margin + 9 * cell
    dotted = category in PHOTOS and rng.random() < 0.1
    order = [k for k in range(10) if k % 3] + [3, 6, 0, 9]
    for k in order:
        at = margin + k * cell
        width = border if k in (0, 9) else thin if k % 3 else thick
        colour = theme.thin if k % 3 else theme.thick
        low, high = at - width // 2, at - width // 2 + width - 1
        if k in (0, 9):
            low, high = (at - width, at - 1) if k == 0 else (at, at + width - 1)
        if dotted and k % 3:
            step = max(3, cell // 9)
            for start in range(margin, end, step):
                draw.rectangle((low, start, high, start + step // 2), fill=colour)
                draw.rectangle((start, low, start + step // 2, high), fill=colour)
            continue
        reach = border - 1
        draw.rectangle((low, margin - reach, high, end + reach), fill=colour)
        draw.rectangle((margin - reach, low, end + reach, high), fill=colour)


def _surround(
    rng: random.Random,
    theme: Theme,
    board: Image.Image,
    corners: Array,
    fonts: Sequence[Path] | None,
    screenshot: bool,
) -> tuple[Image.Image, Array]:
    """Put the board on a page with a title, buttons or text around it."""
    width, height = board.size
    side = round(width * rng.uniform(0.01, 0.12 if rng.random() < 0.7 else 0.6))
    above, below = (round(height * rng.uniform(0.02, 0.45)) for _ in range(2))
    page = Image.new("RGB", (width + 2 * side, height + above + below), theme.page)
    page.paste(board, (side, above))
    draw = ImageDraw.Draw(page)
    path = rng.choice(list(fonts)) if fonts else None
    unit = width / 9
    font = _fit_font(path, unit * rng.uniform(0.2, 0.4), rng.random())
    words = ["Sudoku", "Easy", "Hard", "12:47", "No. 218", "Mistakes 0/3", "Puzzle 56", "Level 4"]
    if above > unit * 0.9:
        for x in (side, side + width * 0.4, side + width * 0.75):
            if rng.random() < 0.7:
                draw.text((x, above - unit * 0.8), rng.choice(words), font=font, fill=theme.given)
    if below > unit * 1.4 and rng.random() < 0.7:
        top = above + height + unit * 0.25
        if screenshot:
            for digit in range(1, 10):
                x = side + (digit - 0.5) * unit
                box = (x - unit * 0.42, top, x + unit * 0.42, top + unit * 0.9)
                draw.rounded_rectangle(box, unit * 0.1, outline=theme.thin, width=2)
                _text(draw, x, top + unit * 0.45, str(digit), font, theme.entered)
        else:
            line = "Fill the grid so that every row, column and box holds 1 to 9."
            for k in range(int((below - unit * 0.3) // (unit * 0.55))):
                draw.text((side, top + k * unit * 0.55), line, font=font, fill=theme.given)
    return page, corners + np.array([side, above], np.float32)


# Damage


def _span(corners: Array) -> float:
    return float(np.linalg.norm(corners[1] - corners[0]))


def _resize(pixels: Array, corners: Array, scale: float) -> tuple[Array, Array]:
    flag = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    return cv2.resize(pixels, None, fx=scale, fy=scale, interpolation=flag), corners * scale


def _jpeg(pixels: Array, quality: int) -> Array:
    ok, data = cv2.imencode(".jpg", pixels[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, quality])
    assert ok
    return np.asarray(cv2.imdecode(data, cv2.IMREAD_COLOR)[:, :, ::-1])


def _noise(rng: random.Random, pixels: Array, sigma: float) -> Array:
    source = np.random.default_rng(rng.getrandbits(32))
    noisy = pixels + source.normal(0, sigma, pixels.shape)
    return np.asarray(np.clip(noisy, 0, 255).astype(np.uint8))


def _photograph(
    rng: random.Random, pixels: Array, corners: Array, category: str
) -> tuple[Array, Array]:
    """Photograph the page: perspective, lighting, focus, sensor noise and compression."""
    if category == "curved":
        pixels, corners = _curl(rng, pixels, corners)
    scale = rng.uniform(420, 1000) / _span(corners)
    pixels, corners = _resize(pixels, corners, scale)
    height, width = pixels.shape[:2]
    strength = 0.16 if category == "perspective" else 0.05
    pad = 0.12 * max(height, width)
    source = np.array([[0, 0], [width, 0], [width, height], [0, height]], np.float32)
    jitter = [[rng.uniform(0, strength) for _ in range(2)] for _ in range(4)]
    inward = np.array([[1, 1], [-1, 1], [-1, -1], [1, -1]], np.float32)
    target = source + np.array(jitter, np.float32) * inward * min(height, width)
    angle = np.radians(rng.uniform(-12, 12) if category == "perspective" else rng.uniform(-4, 4))
    turn = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    middle = np.array([width / 2, height / 2])
    target = ((target - middle) @ turn.T + middle + pad).astype(np.float32)
    matrix = cv2.getPerspectiveTransform(source, target)
    size = (int(width + 2 * pad), int(height + 2 * pad))
    table = _shade(rng, 30, 200, 30)
    pixels = cv2.warpPerspective(
        pixels,
        matrix,
        size,
        flags=cv2.INTER_AREA,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=table,
    )
    corners = cv2.perspectiveTransform(corners[None].astype(np.float32), matrix)[0]
    pixels = _light(rng, pixels, 0.65 if category == "lighting" else 0.3)
    cell = _span(corners) / 9
    pixels = cv2.GaussianBlur(pixels, (0, 0), max(0.3, cell * rng.uniform(0.005, 0.035)))
    pixels = _noise(rng, pixels, rng.uniform(1, 9))
    return _jpeg(pixels, rng.randint(45, 92)), corners


def _curl(rng: random.Random, pixels: Array, corners: Array) -> tuple[Array, Array]:
    """Bend the page along one axis, like a page near the spine of a book."""
    height, width = pixels.shape[:2]
    depth = rng.uniform(0.15, 0.55) * _span(corners) / 9
    phase, wave = rng.uniform(0, np.pi), rng.uniform(0.6, 1.3) * np.pi
    sideways = rng.random() < 0.3
    length = height if sideways else width

    def shift(at: Array) -> Array:
        return np.asarray(depth * np.sin(phase + wave * at / length))

    pad = int(depth) + 2
    pixels = cv2.copyMakeBorder(pixels, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    corners = corners + pad
    x, y = np.meshgrid(
        np.arange(width + 2 * pad, dtype=np.float32), np.arange(height + 2 * pad, dtype=np.float32)
    )
    edge = cv2.BORDER_REPLICATE
    if sideways:
        pixels = cv2.remap(
            pixels, (x + shift(y)).astype(np.float32), y, cv2.INTER_LINEAR, None, edge
        )
        corners = corners - np.stack([shift(corners[:, 1]), np.zeros(4)], axis=1)
    else:
        pixels = cv2.remap(
            pixels, x, (y + shift(x)).astype(np.float32), cv2.INTER_LINEAR, None, edge
        )
        corners = corners - np.stack([np.zeros(4), shift(corners[:, 0])], axis=1)
    return pixels, corners.astype(np.float32)


def _light(rng: random.Random, pixels: Array, strength: float) -> Array:
    """Shade the image with a slope and, sometimes, a soft-edged shadow."""
    height, width = pixels.shape[:2]
    x, y = np.meshgrid(np.linspace(-1, 1, width), np.linspace(-1, 1, height))
    angle = rng.uniform(0, 2 * np.pi)
    slope = np.cos(angle) * x + np.sin(angle) * y
    gain = 1 - strength * rng.uniform(0.3, 1) * (slope + 1.4) / 2.8
    if rng.random() < strength:
        angle = rng.uniform(0, 2 * np.pi)
        edge = np.cos(angle) * x + np.sin(angle) * y - rng.uniform(-0.5, 0.5)
        gain = gain * (1 - rng.uniform(0.2, 0.5) / (1 + np.exp(-edge * rng.uniform(8, 60))))
    warm = np.array([1.0, rng.uniform(0.92, 1), rng.uniform(0.78, 1)])
    return np.asarray(np.clip(pixels * gain[:, :, None] * warm, 0, 255).astype(np.uint8))


def contact_sheet(samples: Sequence[Sample], columns: int = 6, size: int = 260) -> Image.Image:
    """Tile samples into one picture, to look at them."""
    rows = -(-len(samples) // columns)
    sheet = Image.new("RGB", (columns * size, rows * size), "grey")
    for index, sample in enumerate(samples):
        small = sample.image.copy()
        small.thumbnail((size - 6, size - 6))
        sheet.paste(small, (index % columns * size, index // columns * size))
    return sheet


def main(load: Callable[[str], list[Path]]) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--count", type=int, default=24)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--split", choices=["train", "val", "test"], default="train")
    parser.add_argument("--out", type=Path, default=Path("training/out/preview.png"))
    args = parser.parse_args()
    fonts = load(args.split)
    samples = [
        render(random.Random(f"{args.seed}-{n}"), CATEGORIES[n % len(CATEGORIES)], fonts)
        for n in range(args.count)
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    contact_sheet(samples).save(args.out)
    print(args.out)


if __name__ == "__main__":
    from fonts import font_files

    main(font_files)
