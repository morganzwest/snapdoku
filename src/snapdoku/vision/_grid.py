"""Finding the grid in an image and flattening it."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import cv2
import numpy as np
from PIL import ExifTags, Image

Array = np.ndarray[Any, np.dtype[Any]]

MAX_SIDE = 1600
CELL = 64
SIDE = 9 * CELL

_STRIP_PIXELS = 1 << 20  # a large picture is worked on in strips of at most this many pixels,
_STRIP_ROWS = 256  # and this many rows
_DOTS = 1.2  # how much to blur a picture made of black and white dots,
_DOTS_REACH = 8  # and more rows than that blur can reach
_WHITES = (1.0, 255.0, 65535.0)  # what white can be in a deep picture, where black is 0
_LEAST_RANGE = 1 / 8  # a deep picture that uses less of its range than this is stretched
_WORK_SIDE = 1000  # contours are searched at about this size, whatever the image size
_MIN_AREA = 0.015  # smallest grid worth trying, as a fraction of the image
_GOOD_SCORE = 0.93  # stop looking
_MIN_SCORE = 0.65  # below this there is no grid
_LARGER = -1.0  # the score of a lattice that has more than nine cells to a side
_MIN_ROUGH = 0.45  # the same for a first look, before straightening
_TRIES = 3  # how many of the best outlines to straighten in each round
MARGIN = 24  # how far, in flat pixels, a line may stray from its place in the lattice
_LINE_CONTRAST = 2  # how much darker or lighter a line must be than both its sides
_STEP = 6  # how different two cells must be for their shared edge to count as a line
_STEEPEST = 14  # how far a line may move, in flat pixels, from one cell to the next
_LINE_WIDTH = 6  # how far to either side to look


# How to turn a picture upright, for each orientation tag that asks for it.
_TURNS = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


def find_orientation(image: Image.Image) -> int:
    """Return the orientation tag of an image: 1 if it is upright, or up to 8."""
    image.load()  # some kinds of file have the tag after the pixels
    orientation = image.getexif().get(ExifTags.Base.Orientation, 1)
    return orientation if orientation in _TURNS else 1


def turn(image: Image.Image, orientation: int) -> Image.Image:
    """Turn an image upright."""
    return image.transpose(_TURNS[orientation]) if orientation in _TURNS else image


def strips(image: Image.Image) -> Iterator[tuple[int, int]]:
    """Divide the rows of an image into ranges that are small enough to copy one at a time."""
    rows = min(_STRIP_ROWS, max(1, _STRIP_PIXELS // max(1, image.width)))
    for top in range(0, image.height, rows):
        yield top, min(top + rows, image.height)


def cut_rows(image: Image.Image, top: int, bottom: int) -> Image.Image:
    return image.crop((0, top, image.width, bottom))


def is_deep(image: Image.Image) -> bool:
    """Say whether this is greyscale with more than 8 bits to a pixel: `I;16`, `I` or `F`."""
    return image.mode.startswith("I") or image.mode == "F"


def find_levels(image: Image.Image) -> tuple[float, float]:
    """Return the values that stand for black and white in a deep image.

    An image that uses very little of its range, such as 12-bit values in a 16-bit file, is
    stretched instead, or 8 bits would not hold its detail. Only finite values count.
    """
    low, high = np.inf, -np.inf
    for top, bottom in strips(image):
        values: Array = np.asarray(cut_rows(image, top, bottom), dtype=np.float32)
        finite = np.isfinite(values)
        low = min(low, float(values.min(where=finite, initial=np.inf)))
        high = max(high, float(values.max(where=finite, initial=-np.inf)))
    white = next((white for white in _WHITES if high <= white), _WHITES[-1])
    if low >= high or (low >= 0 and white >= high >= low + white * _LEAST_RANGE):
        return 0.0, white
    return low, high


def to_8bit(image: Image.Image, levels: tuple[float, float] | None = None) -> Image.Image:
    """Return a deep image as `L`, or as `LA` if it has a transparent colour.

    Pillow's own conversion cuts every value off at 255. For a part of an image, or a smaller copy,
    pass the `levels` of the whole image, so that each value gets the same brightness everywhere.
    """
    low, high = levels or find_levels(image)
    values: Array = np.array(image, dtype=np.float32)
    clear = values == image.info["transparency"] if "transparency" in image.info else None
    # A pixel with no value (NaN) becomes white, like blank paper.
    np.nan_to_num(values, copy=False, nan=high, posinf=high, neginf=low)
    np.clip(values, low, high, out=values)
    values -= low
    values *= 255 / (high - low)
    grey = Image.fromarray(np.rint(values, out=values).astype(np.uint8))
    if clear is not None:
        grey.putalpha(Image.fromarray(np.where(clear, 0, 255).astype(np.uint8)))
    return grey


def load_grey(image: Image.Image) -> tuple[Array, float]:
    """Return the upright greyscale image and how much it was scaled by."""
    orientation = find_orientation(image)
    levels = find_levels(image) if is_deep(image) else None
    scale = min(1.0, MAX_SIDE / max(image.size))
    grey = _to_grey(image, levels) if scale == 1 else _shrink(image, scale, levels)
    if orientation != 1:
        grey = np.asarray(turn(Image.fromarray(grey), orientation))
    return grey, scale


def _shrink(image: Image.Image, scale: float, levels: tuple[float, float] | None) -> Array:
    """Return a smaller greyscale copy, without a full-size one on the way.

    Each pixel is the average of the area that it covers, as with `cv2.INTER_AREA`. Every strip is
    made grey before it is averaged, so that transparent colours and palettes come out right.
    """
    width, height = (max(1, round(side * scale)) for side in image.size)
    ratio = image.height / height
    edges = np.arange(height + 1) * ratio  # where each row of the copy starts in the image
    total = np.zeros((height, width), np.float32)
    around = _DOTS_REACH if image.mode == "1" else 0
    for top, bottom in strips(image):
        above, below = max(0, top - around), min(image.height, bottom + around)
        grey = _to_grey(cut_rows(image, above, below), levels)[top - above : bottom - above]
        narrow = cv2.resize(
            grey.astype(np.float32), (width, bottom - top), interpolation=cv2.INTER_AREA
        )
        first, last = int(top / ratio), min(height, int(np.ceil(bottom / ratio)))
        rows = np.arange(top, bottom)
        ends = np.minimum(edges[first + 1 : last + 1, None], rows + 1)
        share = np.maximum(ends - np.maximum(edges[first:last, None], rows), 0) / ratio
        total[first:last] += share.astype(np.float32) @ narrow.reshape(bottom - top, width)
    # Like OpenCV, round halves up in an image of exactly half the size, and to even in any other.
    if image.size == (2 * width, 2 * height):
        np.floor(total + 0.5, out=total)
    return np.asarray(np.rint(total, out=total).astype(np.uint8))


def _to_grey(image: Image.Image, levels: tuple[float, float] | None) -> Array:
    """Return an image, or some rows of it, in greyscale. `levels` are for a deep image."""
    if is_deep(image):
        # Only one value is transparent, and it still shows what was there, so read it as it is.
        image = to_8bit(image, levels).getchannel("L")
    elif image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        image = image.convert("RGBA")
        paper = Image.new("RGBA", image.size, "white")
        image = Image.alpha_composite(paper, image)
    grey: Array = np.asarray(image.convert("L"), dtype=np.uint8)
    if image.mode == "1":  # shades are made of dots, which must be averaged to see them
        grey = np.asarray(cv2.GaussianBlur(grey, (0, 0), _DOTS))
    return grey


def locate(grey: Array) -> tuple[Array, Array] | None:
    """Find the grid.

    Returns its corners, clockwise from the top left, and the grid flattened to a square.
    """
    height, width = grey.shape
    if min(height, width) < 45:
        return None
    larger: list[Array] = []
    for quads in _candidates(grey):
        # A curved or slightly misplaced grid passes this loose check and is then straightened.
        rated = [(_rough_score(grey, quad), quad) for quad in _distinct(quads)]
        rated = sorted((pair for pair in rated if pair[0] > _MIN_ROUGH), key=lambda pair: -pair[0])
        best, best_score = None, _MIN_SCORE
        for _, quad in rated[:_TRIES]:
            x, y = (float(value) for value in quad.mean(axis=0))
            if any(cv2.pointPolygonTest(other, (x, y), False) > 0 for other in larger):
                continue  # a part of it can look right
            corners, flat, score = flatten(grey, quad)
            if score == _LARGER:
                larger.append(corners)
            if score > best_score:
                best, best_score = (corners, flat), score
            if best_score >= _GOOD_SCORE:
                break
        if best is not None:
            return best
    return None


def _distinct(quads: list[Array]) -> list[Array]:
    """Drop quads close to an earlier one. Straightening would make them the same anyway."""
    kept: list[Array] = []
    for quad in quads:
        slack = 0.02 * float(np.sqrt(cv2.contourArea(quad.astype(np.float32))))
        if all(np.abs(quad - other).max() > slack for other in kept):
            kept.append(quad)
    return kept


def warp(grey: Array, quad: Array, shrink: int = 1) -> Array:
    """Flatten the quadrilateral onto a `SIDE` by `SIDE` square, with a margin of `MARGIN`.

    `shrink` divides all of these sizes.
    """
    full = SIDE // shrink
    # Average down first when the grid is much larger than the target, or thin strokes alias.
    side = float(np.sqrt(cv2.contourArea(quad.astype(np.float32))))
    if side > 1.5 * full:
        scale = full * 1.2 / side
        grey = cv2.resize(grey, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        quad = quad * scale
    matrix = cv2.getPerspectiveTransform(
        quad.astype(np.float32), (_flat_corners() + MARGIN) / shrink
    )
    size = (full + 2 * MARGIN // shrink, full + 2 * MARGIN // shrink)
    return np.asarray(
        cv2.warpPerspective(
            grey, matrix, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        )
    )


def flatten(grey: Array, quad: Array) -> tuple[Array, Array, float]:
    """Flatten a grid that is roughly inside `quad`, following its lines if the page is curved.

    Returns the corrected corners, the flat image and how well a lattice fits it.
    """
    quad, bend, flat, score = trace(grey, quad)
    x, y = _flat_corners().T
    return unflatten(x, y, quad, bend), flat, score


def trace(grey: Array, quad: Array) -> tuple[Array, Array, Array, float]:
    """Fit the grid roughly inside `quad`.

    Returns the outline and the bend that `unflatten` needs, the flat image and its score.
    """
    # A corner that is far off is put right bit by bit, as more of the lines fall into place.
    for reach in (MARGIN, MARGIN, MARGIN, MARGIN, 12):
        offsets = _offsets(warp(grey, quad), reach)
        moved = None if offsets is None else _move_corners(quad, *offsets)
        if moved is None:
            break
        change, quad = float(np.abs(moved - quad).max()), moved
        if change < 0.0015 * np.linalg.norm(quad[1] - quad[0]):
            break
    flat = roomy = warp(grey, quad)
    score = lattice_score(flat)
    bend = np.zeros((2, len(_POWERS)))
    # On a strongly curved page the first pass only gets part of the way.
    for reach in (MARGIN, MARGIN, 16, 10):
        extra = _measure_bend(flat, reach)
        if extra is None:
            break
        bend = bend + extra
        flat = _straighten(roomy, bend)
        if np.abs(extra).max() < 2:
            break
    straight_score = lattice_score(flat)
    # Lines already in place need no large correction. One found anyway comes from something else,
    # such as digits cut off by the edge of the image.
    u, v = np.meshgrid(np.linspace(0, 1, 10), np.linspace(0, 1, 10))
    largest = max(float(np.abs(_surface(u, v, shifts)).max()) for shifts in bend)
    if straight_score < score + (0.02 if largest > 6 else 0):
        flat, bend = roomy, np.zeros_like(bend)
    score = max(score, straight_score)
    if score > _MIN_SCORE and _is_larger(flat, quad, bend, (grey.shape[1], grey.shape[0])):
        score = _LARGER
    inside = slice(MARGIN, -MARGIN)
    return quad, bend, flat[inside, inside], score


def _is_larger(roomy: Array, quad: Array, bend: Array, size: tuple[int, int]) -> bool:
    """Tell whether this is a larger lattice, squeezed to fit or with its edge cut off."""
    # The margin holds nothing real where it falls outside the image, so leave that out.
    places = np.arange(10, dtype=np.float32) * CELL
    near, far = np.full(10, -MARGIN, np.float32), np.full(10, SIDE + MARGIN, np.float32)
    ends = [(places, near), (places, far), (near, places), (far, places)]
    seen = []
    for x, y in ends:
        points = unflatten(x, y, quad, bend)
        seen.append(((points >= 0) & (points <= np.array(size) - 1)).all(axis=1))
    lines = np.arange(10) * CELL + MARGIN
    inner = slice(MARGIN, -MARGIN)
    image = roomy.astype(np.float32)
    dark, light = (
        np.median(_ridges(sign * image[inner])[lines] + _ridges(sign * image[:, inner].T)[lines])
        for sign in (1, -1)
    )
    masks = _line_masks(roomy)
    across, down = next(masks)
    if light > dark:
        image, (across, down) = -image, next(masks)
    if _count_lines(across.T) > 10 and _count_lines(down) > 10:
        return True
    # The lines of a lattice that was cut off carry on past the border. Turn each to the top.
    views = (image, image[::-1], image.T, image.T[::-1])
    strokes = (down, down[::-1], across.T, across.T[::-1])
    for view, stroke, visible in zip(views, strokes, seen, strict=True):
        # A row of buttons can line up with the cells, but there is a gap before it.
        outside = np.min([_ridges(view[row : row + 4]) for row in range(0, 20, 4)], axis=0)
        inside = _ridges(view[MARGIN + 2 * _LINE_WIDTH : MARGIN + CELL])
        # Grain in the paper makes strokes too, but fainter than the lines of the grid.
        strong = outside[lines] > 0.5 * np.median(inside[lines])
        on = [_coverage(stroke[: MARGIN // 2].T, int(line), 6) > 0.8 for line in lines]
        if np.count_nonzero(strong & visible & np.array(on)) >= 5:
            return True
    return False


def _count_lines(mask: Array) -> float:
    """Count the lines running down a mask, as the median over the nine rows of cells."""
    counts = []
    for row in range(9):
        top = MARGIN + row * CELL
        # Taller than a cell, so that the strokes of digits do not count.
        strip = mask[top - 12 : top + CELL + 12, MARGIN - 6 : 6 - MARGIN]
        # Joining what is close together allows for a slope, and makes a double line one line.
        joined = cv2.dilate(strip, np.ones((1, 13), np.uint8))
        full = np.concatenate([[False], joined.mean(axis=0) > 0.95 * 255])
        counts.append(np.count_nonzero(full[1:] & ~full[:-1]))
    return float(np.median(counts))


def _ridges(strip: Array) -> Array:
    """Measure how much darker each column is than both its sides, at its best within reach."""
    profile = strip.mean(axis=0)
    sides = np.minimum(np.roll(profile, _LINE_WIDTH), np.roll(profile, -_LINE_WIDTH))
    ridge = (sides - profile).reshape(1, -1).astype(np.float32)
    return np.asarray(cv2.dilate(ridge, np.ones((1, 2 * _LINE_WIDTH + 1), np.uint8))[0])


def unflatten(x: Array, y: Array, quad: Array, bend: Array) -> Array:
    """Find where points of the flat grid came from in the image."""
    u, v = np.clip(x / SIDE, 0, 1), np.clip(y / SIDE, 0, 1)
    points = np.stack([x + _surface(u, v, bend[0]), y + _surface(u, v, bend[1])], axis=1)
    back = cv2.getPerspectiveTransform(_flat_corners(), quad.astype(np.float32))
    return np.asarray(cv2.perspectiveTransform(points[None].astype(np.float32), back)[0])


def _rough_score(grey: Array, quad: Array) -> float:
    """Score an outline at half size, allowing the lines to be further from their places."""
    return lattice_score(warp(grey, quad, 2), reach=14, shrink=2)


def lattice_score(roomy: Array, reach: int = 6, shrink: int = 1) -> float:
    """Score from 0 to 1 how well a 9x9 lattice of lines fits a flattened image.

    Each line is worth the fraction of its length that has a line near it. The outer ones count
    for less, because some grids have no border. Lines through the middle of the cells count
    against the score, so stripes and noise do badly.
    """
    best = 0.0
    margin, cell, reach = MARGIN // shrink, CELL // shrink, reach // shrink
    inside = slice(margin, -margin)
    for across, down in _line_masks(roomy, shrink):
        fits = []
        for mask in (across[:, inside], down[inside].T):
            on = [_coverage(mask, margin + k * cell, reach) for k in range(10)]
            off = [_coverage(mask, margin + k * cell + cell // 2, 6 // shrink) for k in range(9)]
            inner = np.sort(on[1:9])
            fit = 0.5 * inner.mean() + 0.35 * inner[:3].mean() + 0.075 * (on[0] + on[9])
            # Strokes of digits cover up to about a third of the middles.
            fits.append(float(fit) - max(0.0, float(np.mean(off)) - 0.35) / 0.65)
        best = max(best, min(fits))
        if best >= _GOOD_SCORE:
            break
    return best


def _flat_corners() -> Array:
    return np.array([[0, 0], [SIDE, 0], [SIDE, SIDE], [0, SIDE]], dtype=np.float32)


def _line_masks(roomy: Array, shrink: int = 1) -> Iterator[tuple[Array, Array]]:
    """Find long thin strokes, as (across, down) masks.

    Yields dark lines, then light lines, then each again with the edges of shaded cells added.
    """
    image = roomy.astype(np.int16)
    # Smoothing along the line first brings out lines that are faint, blurred or noisy.
    short, long = 15 // shrink, 33 // shrink
    smooth = (cv2.blur(image, (short, 1)), cv2.blur(image, (1, short)))
    kernels = (np.ones((1, long), np.uint8), np.ones((long, 1), np.uint8))

    def opened(strokes: list[Array]) -> tuple[Array, Array]:
        across, down = (
            np.asarray(cv2.morphologyEx(stroke, cv2.MORPH_OPEN, kernel))
            for stroke, kernel in zip(strokes, kernels, strict=True)
        )
        return across, down

    rises = []
    for axis in (0, 1):
        one, two = (
            _shifted(smooth[axis], by // shrink, axis) for by in (_LINE_WIDTH, -_LINE_WIDTH)
        )
        rises.append((cv2.subtract(one, smooth[axis]), cv2.subtract(two, smooth[axis])))
    # A line is darker than both of its sides, or lighter than both.
    dark = [cv2.inRange(cv2.min(a, b), _LINE_CONTRAST, 255) for a, b in rises]
    yield opened(dark)
    light = [cv2.inRange(cv2.max(a, b), -255, -_LINE_CONTRAST) for a, b in rises]
    yield opened(light)
    steps = []
    for axis in (0, 1):
        change = cv2.absdiff(
            _shifted(smooth[axis], 2 // shrink, axis), _shifted(smooth[axis], -2 // shrink, axis)
        )
        steps.append(cv2.inRange(change, _STEP, 255))
    for strokes in (dark, light):
        yield opened([cv2.bitwise_or(a, b) for a, b in zip(strokes, steps, strict=True)])


def _shifted(image: Array, by: int, axis: int) -> Array:
    """Move an image down or right, or the other way if `by` is negative, repeating its edge."""
    before, after = max(by, 0), max(-by, 0)
    if axis == 0:
        image = image[after : image.shape[0] - before]
        padding = (before, after, 0, 0)
    else:
        image = image[:, after : image.shape[1] - before]
        padding = (0, 0, before, after)
    return np.asarray(cv2.copyMakeBorder(image, *padding, cv2.BORDER_REPLICATE))


def _coverage(mask: Array, row: int, reach: int) -> float:
    return float(mask[max(0, row - reach) : row + reach + 1].max(axis=0).mean()) / 255


def _candidates(grey: Array) -> Iterator[list[Array]]:
    """Yield likely grid outlines in rounds. The last round is the whole image."""
    height, width = grey.shape
    scale = min(2.0, _WORK_SIDE / max(height, width))
    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    work = cv2.resize(grey, None, fx=scale, fy=scale, interpolation=interpolation)
    work = cv2.GaussianBlur(work, (3, 3), 0)
    area = work.shape[0] * work.shape[1]

    # Most grids are found by the first pass, so the later ones are only made if they are needed.
    for block, offset in ((15, 5), (41, 7), (31, 2)):
        for image in (work, 255 - work):
            ink = cv2.adaptiveThreshold(
                image, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, block, offset
            )
            found: list[Array] = []
            for joined in (ink, cv2.dilate(ink, np.ones((3, 3), np.uint8))):
                contours, _ = cv2.findContours(joined, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
                boxes = np.array([cv2.boundingRect(c) for c in contours]).reshape(-1, 4)
                large = np.flatnonzero(boxes[:, 2] * boxes[:, 3] >= _MIN_AREA * area)
                ranked = [pair for n in large for pair in _quads(contours[int(n)])]
                ranked.sort(key=lambda pair: -pair[0])
                found += [quad for _, quad in ranked[:10]]
                found += _tile_quads(contours, boxes, area)
            yield [quad / scale for quad in found]
    whole = []
    for inset in (0.0, 0.01, 0.02, 0.035, 0.05):
        x, y = inset * width, inset * height
        corners = [[x, y], [width - x, y], [width - x, height - y], [x, height - y]]
        whole.append(np.array(corners, dtype=np.float32))
    yield whole


def _quads(contour: Array) -> Iterator[tuple[float, Array]]:
    """Describe a contour by four corners, in up to two ways, each with its area."""
    hull = cv2.convexHull(contour)
    hull_area = cv2.contourArea(hull)
    length = cv2.arcLength(hull, True)
    for tolerance in (0.02, 0.04, 0.07):
        corners = cv2.approxPolyDP(hull, tolerance * length, True)
        if len(corners) == 4:
            quad = _in_order(corners.reshape(4, 2))
            if _plausible(quad) and cv2.contourArea(quad) > 0.8 * hull_area:
                yield float(cv2.contourArea(quad)), quad
            break
    box = _in_order(cv2.boxPoints(cv2.minAreaRect(hull)))
    if _plausible(box) and hull_area > 0.75 * cv2.contourArea(box):
        yield float(cv2.contourArea(box)) * 0.98, box


def _tile_quads(contours: Any, boxes: Array, area: int) -> list[Array]:
    """Outline a set of cell-sized squares, for grids whose border is broken or missing."""
    size = boxes[:, 2] * boxes[:, 3]
    shape = boxes[:, 2] / np.maximum(boxes[:, 3], 1)
    maybe = np.flatnonzero((size > 60) & (size < area / 60) & (shape > 0.6) & (shape < 1.67))
    square = [n for n in maybe if cv2.contourArea(contours[n]) > 0.6 * size[n]]
    if len(square) < 45:
        return []
    all_boxes = boxes[square].astype(np.float32)
    sizes: Array = np.sqrt(all_boxes[:, 2] * all_boxes[:, 3])
    found = []
    for cell_size in np.unique(np.round(np.geomspace(sizes.min(), sizes.max(), 12), 1)):
        group = all_boxes[(sizes > cell_size * 0.8) & (sizes < cell_size * 1.25)]
        if len(group) < 45:
            continue
        x, y, w, h = group.T
        points = np.concatenate(
            [np.stack(p, axis=1) for p in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))]
        )
        hull = cv2.convexHull(points)
        for _, quad in _quads(hull):
            centre = quad.mean(axis=0)
            side = float(np.sqrt(cv2.contourArea(quad)))
            gap = max(0.0, side / 9 - float(cell_size)) / 2
            found.append((centre + (quad - centre) * (1 + 2 * gap / side)).astype(np.float32))
    return found


def _in_order(points: Array) -> Array:
    """Sort corners clockwise from the one nearest the top left."""
    points = points.astype(np.float32)
    centre = points.mean(axis=0)
    angle = np.arctan2(points[:, 1] - centre[1], points[:, 0] - centre[0])
    points = points[np.argsort(angle)]
    return np.asarray(np.roll(points, -int(np.argmin(points.sum(axis=1))), axis=0))


def _plausible(quad: Array) -> bool:
    sides = np.linalg.norm(quad - np.roll(quad, -1, axis=0), axis=1)
    if sides.min() < 30 or sides.max() > 2.5 * sides.min():
        return False
    return bool(cv2.isContourConvex(quad.reshape(-1, 1, 2)))


def _offsets(roomy: Array, reach: int) -> tuple[Array, Array] | None:
    """Measure how far each line strays from its place, cell by cell.

    `roomy` is a flattened grid with a margin of `MARGIN`. Returns rows of (u, v, shift) for the
    lines running down and for those running across.
    """
    size = 2 * reach + 1
    falloff = 1 - 0.3 * np.abs(np.arange(size) - reach) / reach
    columns = np.arange(10)[:, None] * CELL + MARGIN - reach + np.arange(size)
    best: tuple[int, list[Array]] | None = None
    for across, down in _line_masks(roomy):
        sets = []
        for mask in (down, across.T):  # in both, the line to measure runs down the array
            values = np.pad(mask[MARGIN:-MARGIN], ((0, 0), (0, 1)))
            by_cell = values.reshape(9, CELL, -1)[:, 6:-6].mean(axis=1) / 255
            parts = by_cell[:, columns] * falloff  # cell along the line, line, shift
            peak = parts.max(axis=2, keepdims=True)
            weight = np.where(parts > 0.7 * peak, parts, 0)
            shift = (weight * np.arange(size)).sum(axis=2) / np.maximum(weight.sum(axis=2), 1e-9)
            shift, seen = _follow(shift - reach, peak[:, :, 0] > 0.45)
            cell, line = np.nonzero(seen)
            sets.append(np.stack([line / 9, (cell + 0.5) / 9, shift[cell, line]], axis=1))
        count = min(len(s) for s in sets)
        if best is None or count > best[0]:
            best = (count, sets)
        if count >= 70:
            break
    if best is None or best[0] < 45:
        return None
    return best[1][0], best[1][1]


def _follow(shift: Array, seen: Array) -> tuple[Array, Array]:
    """Follow each line outwards from its middle, so a steep one is not taken for its neighbour.

    Both arrays have a row for each cell along the lines and a column for each line. A line that
    has strayed by most of a cell is seen where the next one should be, and is moved back here.
    """
    shift, seen = shift.copy(), seen.copy()
    here = np.where(seen[4], shift[4], 0.0)
    for order in ((5, 6, 7, 8), (3, 2, 1, 0)):
        last, gap = here.copy(), np.where(seen[4], 1, 9)
        for cell in order:
            moved = shift[cell] - CELL * np.round((shift[cell] - last) / CELL)
            fits = seen[cell] & (np.abs(moved - last) < _STEEPEST * gap)
            fresh = gap >= 9  # nothing to follow yet
            shift[cell] = np.where(fresh, shift[cell], moved)
            seen[cell] &= fits | fresh
            last = np.where(seen[cell], shift[cell], last)
            gap = np.where(seen[cell], 1, np.where(fresh, gap, gap + 1))
    return shift, seen


def _surface(u: Array, v: Array, coefficients: Array) -> Array:
    total = np.zeros_like(u)
    for (i, j), c in zip(_POWERS, coefficients, strict=True):
        total = total + c * u**i * v**j
    return total


_POWERS = [(i, j) for i in range(4) for j in range(4) if i + j <= 3]


def _fit(u: Array, v: Array, shift: Array) -> Array | None:
    """Fit a cubic surface to the shifts, dropping the points that disagree with it."""
    terms = np.stack([u**i * v**j for i, j in _POWERS], axis=1)
    keep = np.ones(len(shift), dtype=bool)
    for limit in (6.0, 3.0, 2.5):
        if keep.sum() < 30:
            return None
        # A little damping stops the surface running away where there are no lines.
        a, b = terms[keep], shift[keep]
        fit = np.linalg.solve(a.T @ a + 1e-3 * np.eye(len(_POWERS)), a.T @ b)
        keep = np.abs(terms @ fit - shift) < limit
    return np.asarray(fit)


def _measure_bend(roomy: Array, reach: int) -> Array | None:
    """Fit how the lines stray, as coefficients for x and y, or None if they cannot be seen."""
    offsets = _offsets(roomy, reach)
    if offsets is None:
        return None
    down, across = offsets
    dx = _fit(down[:, 0], down[:, 1], down[:, 2])
    dy = _fit(across[:, 1], across[:, 0], across[:, 2])
    return None if dx is None or dy is None else np.stack([dx, dy])


def _straighten(roomy: Array, bend: Array) -> Array:
    step = np.arange(SIDE + 2 * MARGIN, dtype=np.float32)
    # A polynomial on a grid is a product of matrices, which is far quicker than term by term.
    powers = np.stack([np.clip((step - MARGIN) / SIDE, 0, 1) ** n for n in range(4)])
    shifts = []
    for coefficients in bend:
        table = np.zeros((4, 4), dtype=np.float32)
        for (i, j), c in zip(_POWERS, coefficients, strict=True):
            table[j, i] = c
        shifts.append(powers.T @ table @ powers)
    return np.asarray(
        cv2.remap(
            roomy,
            (step + shifts[0]).astype(np.float32),
            (step[:, None] + shifts[1]).astype(np.float32),
            cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
    )


def _move_corners(quad: Array, down: Array, across: Array) -> Array | None:
    """Move the corners so that a flat page would put the lines where they were measured."""
    # Each measurement gives one equation in the eight unknowns of a perspective transform.
    u, v, x = down[:, 0], down[:, 1], down[:, 0] + down[:, 2] / SIDE
    zero, one = np.zeros_like(u), np.ones_like(u)
    for_x = np.stack([u, v, one, zero, zero, zero, -u * x, -v * x], axis=1)
    v, u, y = across[:, 0], across[:, 1], across[:, 0] + across[:, 2] / SIDE
    zero, one = np.zeros_like(u), np.ones_like(u)
    for_y = np.stack([zero, zero, zero, u, v, one, -u * y, -v * y], axis=1)
    terms, target = np.concatenate([for_x, for_y]), np.concatenate([x, y])
    keep = np.ones(len(target), dtype=bool)
    for limit in (0.02, 0.01, 0.006):  # as fractions of the grid
        if keep[: len(x)].sum() < 25 or keep[len(x) :].sum() < 25:
            break
        fit = np.linalg.lstsq(terms[keep], target[keep], rcond=None)[0]
        keep = np.abs(terms @ fit - target) < limit
    matrix = np.append(fit, 1.0).reshape(3, 3)
    corners = _flat_corners() / SIDE
    moved = cv2.perspectiveTransform(corners[None], matrix) * SIDE
    back = cv2.getPerspectiveTransform(_flat_corners(), quad.astype(np.float32))
    result = np.asarray(cv2.perspectiveTransform(moved.astype(np.float32), back)).reshape(4, 2)
    return result if _plausible(result) else None
