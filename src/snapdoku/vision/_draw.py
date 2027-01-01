"""Writing the answer onto the image."""

from __future__ import annotations

from functools import cache
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from snapdoku.solver import Status
from snapdoku.vision import ScanResult
from snapdoku.vision._grid import CELL, SIDE, is_deep, load_grey, to_8bit, trace, unflatten

Array = np.ndarray[Any, np.dtype[Any]]

_ON_LIGHT = (0, 84, 214)
_ON_DARK = (120, 210, 255)
_CORRECTED = (232, 119, 0)
_DIGIT = 0.62  # height of a digit, as a fraction of its cell
_TILE = 128  # digits are drawn at this size, then shrunk or stretched into place


def draw(image: Image.Image, result: ScanResult) -> Image.Image:
    if result.result.status not in (Status.UNIQUE, Status.SOLVED):
        raise ValueError("There is no single answer to draw.")
    answer = result.result.solutions[0].cells
    given = list(result.scan.board.cells)
    corrected = {cell: digit for cell, _, digit in result.corrections}
    for cell, digit in corrected.items():
        given[cell] = digit

    grey, scale = load_grey(image)
    quad, bend, flat = _place(grey, np.array(result.scan.corners, dtype=np.float32) * scale)
    image = ImageOps.exif_transpose(image)
    if is_deep(image):
        image = to_8bit(image)
    clear = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
    canvas = np.array(image.convert("RGBA" if clear else "RGB"))
    for cell, digit in enumerate(answer):
        if given[cell] and cell not in corrected:
            continue
        top, left = cell // 9 * CELL, cell % 9 * CELL
        x = np.array([left, left + CELL, left + CELL, left], dtype=np.float32)
        y = np.array([top, top, top + CELL, top + CELL], dtype=np.float32)
        if cell in corrected:
            _outline(canvas, unflatten(x, y, quad, bend) / scale)
        if given[cell]:
            continue
        inside = flat[top + 8 : top + CELL - 8, left + 8 : left + CELL - 8]
        colour = _ON_LIGHT if np.median(inside) > 127 else _ON_DARK
        _stamp(canvas, digit, unflatten(x, y, quad, bend) / scale, colour)
    return Image.fromarray(canvas)


def _place(grey: Array, corners: Array) -> tuple[Array, Array, Array]:
    """Follow the lines of the grid again, so that the digits sit in the cells of a curved page."""
    quad, bend, flat, _ = trace(grey, corners)
    x = np.array([0, SIDE, SIDE, 0], dtype=np.float32)
    y = np.array([0, 0, SIDE, SIDE], dtype=np.float32)
    side = float(np.linalg.norm(corners - np.roll(corners, 1, axis=0), axis=1).min())
    if np.abs(unflatten(x, y, quad, bend) - corners).max() > 0.2 * side / 9:
        # The corners are what the caller was shown, so they win if the two disagree.
        return corners, np.zeros_like(bend), flat
    return quad, bend, flat


def _outline(canvas: Array, corners: Array) -> None:
    """Draw a border just inside the four-cornered cell of the canvas."""
    inside = corners + (corners.mean(axis=0) - corners) * 0.12
    width = max(1, round(float(np.sqrt(cv2.contourArea(corners))) / 18))
    colour = (*_CORRECTED, 255)[: canvas.shape[2]]
    cv2.polylines(canvas, [np.round(inside).astype(np.int32)], True, colour, width, cv2.LINE_AA)


def _stamp(canvas: Array, digit: int, corners: Array, colour: tuple[int, int, int]) -> None:
    """Blend a digit into the four-cornered cell of the canvas."""
    height, width = canvas.shape[:2]
    x0, y0 = np.maximum(np.floor(corners.min(axis=0)).astype(int), 0)
    x1, y1 = np.minimum(np.ceil(corners.max(axis=0)).astype(int) + 1, (width, height))
    if x1 <= x0 or y1 <= y0:
        return
    tile = _digit(digit)
    # Shrink first when the cell is small, or thin strokes break up.
    size = min(_TILE, max(8, 2 * round(float(np.sqrt(cv2.contourArea(corners))))))
    tile = cv2.resize(tile, (size, size), interpolation=cv2.INTER_AREA)
    square = np.array([[0, 0], [size, 0], [size, size], [0, size]], dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(square, (corners - (x0, y0)).astype(np.float32))
    mask = cv2.warpPerspective(tile, matrix, (int(x1 - x0), int(y1 - y0)), flags=cv2.INTER_AREA)
    share = mask[:, :, None].astype(np.float32) / 255
    paint = np.array((*colour, 255)[: canvas.shape[2]], dtype=np.float32)
    patch = canvas[y0:y1, x0:x1]
    patch[:] = np.round(patch * (1 - share) + paint * share).astype(np.uint8)


@cache
def _digit(digit: int) -> Array:
    """Draw a digit in white on black, in the font that comes with Pillow."""
    tile = Image.new("L", (_TILE, _TILE), 0)
    height = _TILE * _DIGIT
    font = ImageFont.load_default(height / 0.72)  # its digits are about this share of its size
    left, top, right, bottom = font.getbbox(str(digit))
    ImageDraw.Draw(tile).text(
        ((_TILE - left - right) / 2, (_TILE - top - bottom) / 2),
        str(digit),
        fill=255,
        font=font,
        stroke_width=2,
        stroke_fill=255,
    )
    return np.asarray(tile)
