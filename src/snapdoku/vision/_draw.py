"""Writing the answer onto the image."""

from __future__ import annotations

from functools import cache
from typing import Any

import cv2
import numpy as np
from PIL import ExifTags, Image, ImageDraw, ImageFont

from snapdoku.solver import Status
from snapdoku.vision import ScanResult
from snapdoku.vision._grid import (
    CELL,
    SIDE,
    cut_rows,
    find_levels,
    find_orientation,
    is_deep,
    load_grey,
    strips,
    to_8bit,
    trace,
    turn,
    unflatten,
)

Array = np.ndarray[Any, np.dtype[Any]]

_ON_LIGHT = (0, 84, 214)
_ON_DARK = (120, 210, 255)
_CORRECTED = (232, 119, 0)
_DIGIT = 0.62  # height of a digit, as a fraction of its cell
_COLOUR = ("RGB", "RGBA", "RGBX", "P", "PA", "YCbCr")  # modes that an RGB profile can describe
_PROFILE_HEADER = 128  # the length of the header of a colour profile, in bytes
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
    canvas = _copy(image)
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
    return canvas


def _copy(image: Image.Image) -> Image.Image:
    """Return an upright copy in RGB, or in RGBA if any of it can be transparent.

    The copy is filled in strip by strip, so there is never another one of the same size. Of what
    the file says about the picture, it keeps only the colour profile and the resolution.
    """
    orientation = find_orientation(image)
    levels = find_levels(image) if is_deep(image) else None
    clear = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
    sideways = orientation >= 5
    canvas = Image.new("RGBA" if clear else "RGB", image.size[::-1] if sideways else image.size)
    for top, bottom in strips(image):
        strip = cut_rows(image, top, bottom)
        if levels:
            strip = to_8bit(strip, levels)
        # With these tags, the first row belongs at the bottom or on the right.
        place = image.height - bottom if orientation in (3, 4, 6, 7) else top
        strip = turn(strip.convert(canvas.mode), orientation)
        canvas.paste(strip, (place, 0) if sideways else (0, place))
    if profile := _find_profile(image):
        canvas.info["icc_profile"] = profile
    if resolution := _find_resolution(image, sideways):
        canvas.info["dpi"] = resolution
    return canvas


def _find_profile(image: Image.Image) -> bytes | None:
    """Return the colour profile of an image, if it also describes a copy in RGB."""
    profile = image.info.get("icc_profile")
    if image.mode not in _COLOUR or not isinstance(profile, bytes):
        return None
    # The header starts with the length, and has the kind of colour and a signature further on.
    length = int.from_bytes(profile[:4], "big")
    if not _PROFILE_HEADER < length <= len(profile):
        return None
    if profile[16:20] != b"RGB " or profile[36:40] != b"acsp":
        return None
    return profile[:length]


def _find_resolution(image: Image.Image, sideways: bool) -> tuple[float, float] | None:
    """Return the dots per inch of the upright image, across and down, if they make sense."""
    try:
        across, down = (float(value) for value in image.info["dpi"])
    except (KeyError, TypeError, ValueError):
        return None
    # Pillow gives 1 for a TIFF that does not say, and JPEG cannot hold more than 65535.
    if not (1 < across <= 65535 and 1 < down <= 65535):
        return None
    # Pillow turns a TIFF upright itself, but leaves its resolution and its width tag as they were.
    width = getattr(image, "tag_v2", {}).get(ExifTags.Base.ImageWidth, image.width)
    return (down, across) if sideways or width != image.width else (across, down)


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


def _find_box(canvas: Image.Image, points: Array, around: int = 0) -> tuple[int, int, int, int]:
    """Return the left, top, right and bottom of the part of the canvas that holds the points."""
    x0, y0 = np.maximum(np.floor(points.min(axis=0)).astype(int) - around, 0)
    x1, y1 = np.minimum(np.ceil(points.max(axis=0)).astype(int) + 1 + around, canvas.size)
    return int(x0), int(y0), int(x1), int(y1)


def _outline(canvas: Image.Image, corners: Array) -> None:
    """Draw a border just inside the four-cornered cell of the canvas."""
    inside = corners + (corners.mean(axis=0) - corners) * 0.12
    width = max(1, round(float(np.sqrt(cv2.contourArea(corners))) / 18))
    x0, y0, x1, y1 = box = _find_box(canvas, inside, width + 2)
    if x1 <= x0 or y1 <= y0:
        return
    patch = np.array(canvas.crop(box))
    points = np.round(inside).astype(np.int32) - (x0, y0)
    colour = (*_CORRECTED, 255)[: patch.shape[2]]
    cv2.polylines(patch, [points.astype(np.int32)], True, colour, width, cv2.LINE_AA)
    canvas.paste(Image.fromarray(patch), box)


def _stamp(canvas: Image.Image, digit: int, corners: Array, colour: tuple[int, int, int]) -> None:
    """Blend a digit into the four-cornered cell of the canvas."""
    x0, y0, x1, y1 = box = _find_box(canvas, corners)
    if x1 <= x0 or y1 <= y0:
        return
    tile = _digit(digit)
    # Shrink first when the cell is small, or thin strokes break up.
    size = min(_TILE, max(8, 2 * round(float(np.sqrt(cv2.contourArea(corners))))))
    tile = cv2.resize(tile, (size, size), interpolation=cv2.INTER_AREA)
    square = np.array([[0, 0], [size, 0], [size, size], [0, size]], dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(square, (corners - (x0, y0)).astype(np.float32))
    mask = cv2.warpPerspective(tile, matrix, (x1 - x0, y1 - y0), flags=cv2.INTER_AREA)
    share = mask[:, :, None].astype(np.float32) / 255
    patch: Array = np.asarray(canvas.crop(box))
    paint = np.array((*colour, 255)[: patch.shape[2]], dtype=np.float32)
    blend = np.round(patch * (1 - share) + paint * share).astype(np.uint8)
    canvas.paste(Image.fromarray(blend), box)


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
