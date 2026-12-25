"""Turn rendered boards into labelled glyphs, cut out by the same code that reads real images."""

from __future__ import annotations

import os
import random
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from fonts import font_files
from render import CATEGORIES, render

from snapdoku.vision import _cells, _grid
from snapdoku.vision._model import NOT_A_DIGIT

Array = np.ndarray[Any, np.dtype[Any]]
WORKERS = min(8, os.cpu_count() or 1)


def glyphs(split: str, boards: int, seed: int) -> tuple[Array, Array]:
    """Return glyphs as `uint8` images and their classes, in a fixed order."""
    fonts = font_files(split)
    work = partial(_board_glyphs, fonts=fonts, seed=f"{split}-{seed}")
    with ProcessPoolExecutor(WORKERS, initializer=_one_thread) as pool:
        parts = list(pool.map(work, range(boards), chunksize=16))
    return np.concatenate([p[0] for p in parts]), np.concatenate([p[1] for p in parts])


def _one_thread() -> None:
    cv2.setNumThreads(1)


def _board_glyphs(index: int, fonts: Sequence[Path], seed: str) -> tuple[Array, Array]:
    rng = random.Random(f"{seed}-{index}")
    sample = render(rng, CATEGORIES[index % len(CATEGORIES)], fonts)
    grey, scale = _grid.load_grey(sample.image)
    # The true corners, slightly off, stand in for what the grid finder would return.
    corners = sample.corners.astype(np.float32) * scale
    side = float(np.linalg.norm(corners[1] - corners[0]))
    corners = corners + np.array(
        [[rng.gauss(0, 0.004 * side) for _ in range(2)] for _ in range(4)], np.float32
    )
    labels: Sequence[int] = sample.cells
    if rng.random() < 0.06:
        # Off by half a cell: pieces of digits and crossed lines, none of them a digit.
        along, down = (corners[1] - corners[0]) / 18, (corners[3] - corners[0]) / 18
        corners = corners + along + down
        labels = [NOT_A_DIGIT] * 81
        inside = _grid.SIDE
        flat = _grid.warp(grey, corners)[_grid.MARGIN :, _grid.MARGIN :][:inside, :inside]
    else:
        flat = _grid.flatten(grey, corners)[1]
    if rng.random() < 0.25:
        flat = cv2.GaussianBlur(flat, (0, 0), rng.uniform(1, 4.5))
    images, classes = [], []
    for cell, label in zip(_cells.cut_cells(flat), labels, strict=True):
        if cell.glyph is not None:
            images.append(np.round(cell.glyph * 255).astype(np.uint8))
            classes.append(label)
    if not images:
        return np.zeros((0, 28, 28), np.uint8), np.zeros(0, np.int64)
    return np.stack(images), np.array(classes, np.int64)
