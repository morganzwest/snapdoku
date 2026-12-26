"""Render the labelled boards in `tests/data/vision/boards`, one for each category.

    python training/fixtures.py

They use the `test` fonts and are kept small. The tests read them, so they work without the fonts.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

import numpy as np
from fonts import font_files
from PIL import Image
from render import CATEGORIES, PHOTOS, random_puzzle, render

FOLDER = Path(__file__).parent.parent / "tests/data/vision/boards"


def main() -> None:
    fonts = font_files("test")
    FOLDER.mkdir(parents=True, exist_ok=True)
    labels = {}
    for category in CATEGORIES:
        rng = random.Random(f"fixture-{category}")
        sample = render(rng, category, fonts, random_puzzle(rng))
        scale = min(1.0, 700 / max(sample.image.size))
        size = (round(sample.image.width * scale), round(sample.image.height * scale))
        image = sample.image.resize(size, Image.Resampling.LANCZOS)
        name = f"{category}.jpg" if category in (*PHOTOS, "jpeg", "noise") else f"{category}.png"
        image.save(FOLDER / name, quality=85, optimize=True)
        labels[name] = {
            "cells": "".join(map(str, sample.cells)),
            "corners": np.round(sample.corners * scale, 1).tolist(),
        }
    text = json.dumps(labels, indent=1)
    (FOLDER / "labels.json").write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
