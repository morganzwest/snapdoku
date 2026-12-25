"""Cutting the digits out of a flattened grid (steps 4 and 5)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from snapdoku.vision._grid import CELL

Array = np.ndarray[Any, np.dtype[Any]]

GLYPH = 28  # side of the image given to the model
_BODY = 20  # the longer side of the digit within it
_TRIM = 5  # border dropped from each side of a cell, to lose the grid lines
_FAINT = 0.25  # ink fainter than this, next to the darkest digits, is not ink
_MIN_CONTRAST = 9.0
_SMALL = 17  # digits are taller than this; pencil marks are not


@dataclass(frozen=True, slots=True)
class Cell:
    """One cell, cut out. `glyph` is None when the cell is blank."""

    glyph: Array | None
    ink: float
    confidence: float  # that the cell is blank, when it is


def cut_cells(flat: Array) -> list[Cell]:
    """Split a flattened grid into 81 cells and isolate the digit in each."""
    patches = []
    for index in range(81):
        top, left = index // 9 * CELL, index % 9 * CELL
        patch = flat[top + _TRIM : top + CELL - _TRIM, left + _TRIM : left + CELL - _TRIM]
        patches.append(_light_on_dark(patch.astype(np.float32)))
    contrasts = np.array([contrast for _, contrast in patches])
    # The tenth strongest cell is a digit on any real puzzle, and is not a stray mark.
    floor = max(_MIN_CONTRAST, _FAINT * float(np.sort(contrasts)[-10]))
    return [_cut(patch, contrast, floor) for patch, contrast in patches]


def _light_on_dark(patch: Array) -> tuple[Array, float]:
    """Subtract the background, so ink is positive whether it was darker or lighter."""
    lifted = patch - float(np.median(patch))
    core = cv2.blur(lifted, (3, 3))[4:-4, 4:-4]
    low, high = np.percentile(core, (1.2, 98.8))
    if -low >= high:
        return -lifted, float(-low)
    return lifted, float(high)


def _cut(patch: Array, contrast: float, floor: float) -> Cell:
    if contrast < floor:
        return Cell(None, 0.0, 1 - 0.5 * (max(0.0, contrast) / floor) ** 4)
    binary = (patch > 0.45 * contrast).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    side = patch.shape[0]
    parts = [
        label
        for label in range(1, len(stats))
        if stats[label][4] >= 8 and not _is_line(stats[label], side)
    ]
    ink = float(sum(stats[label][4] for label in parts)) / CELL**2
    if not parts:
        return Cell(None, ink, 0.97)

    def pull(label: int) -> float:
        x, y, w, h, area = (float(value) for value in stats[label])
        away = float(np.hypot(x + w / 2 - side / 2, y + h / 2 - side / 2)) / side
        return float(area * h * np.exp(-((away / 0.3) ** 2)))

    main = max(parts, key=pull)
    group, box = _gather(main, parts, stats)
    x0, y0, x1, y1 = box
    height = y1 - y0
    others = [n for n in parts if n not in group and stats[n][3] > 0.6 * height]
    if height < _SMALL:
        # Several marks are plainly notes. One alone could be a very small digit.
        doubt = 0.03 if others else 0.5 * (height / _SMALL) ** 4
        return Cell(None, ink, 1 - doubt)

    mask = cv2.dilate(np.isin(labels, group).astype(np.uint8), np.ones((5, 5), np.uint8))
    strength = float(np.percentile(patch[np.isin(labels, group)], 75))
    clean = np.clip(patch / max(strength, 1.0), 0, 1) * mask
    return Cell(_centre(clean[y0:y1, x0:x1]), ink, 0.5)


def _is_line(stat: Array, side: int) -> bool:
    """Tell a piece of grid line, which hugs an edge or crosses the cell, from a digit."""
    x, y, w, h = (int(value) for value in stat[:4])
    if w >= side - 1 or h >= side - 1:
        return True
    beside = x + w <= 7 or x >= side - 7
    above = y + h <= 7 or y >= side - 7
    return beside or above


def _gather(main: int, parts: list[int], stats: Array) -> tuple[list[int], tuple[int, ...]]:
    """Join the pieces of a digit that broke apart, such as the bar of a 5."""
    x, y, w, h = (int(value) for value in stats[main][:4])
    x0, y0, x1, y1 = x, y, x + w, y + h
    group = [main]
    grew = True
    while grew:
        grew = False
        for part in parts:
            if part in group:
                continue
            x, y, w, h = (int(value) for value in stats[part][:4])
            near = x < x1 + 3 and x + w > x0 - 3 and y < y1 + 4 and y + h > y0 - 4
            if near:
                group.append(part)
                x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x + w), max(y1, y + h)
                grew = True
    return group, (x0, y0, x1, y1)


def _centre(digit: Array) -> Array:
    """Scale the digit to a fixed size and place it in the middle of the model's input."""
    height, width = digit.shape
    scale = _BODY / max(height, width)
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    digit = cv2.resize(digit.astype(np.float32), size, interpolation=interpolation)
    glyph = np.zeros((GLYPH, GLYPH), dtype=np.float32)
    top, left = (GLYPH - size[1]) // 2, (GLYPH - size[0]) // 2
    glyph[top : top + size[1], left : left + size[0]] = digit
    return glyph
