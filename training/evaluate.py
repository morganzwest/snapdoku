"""Measure how well images are read and solved.

    python training/evaluate.py                    boards in the `test` fonts, then the real photos
    python training/evaluate.py --split val        the same in the `val` fonts, to choose settings
    python training/evaluate.py --photos           only the real photos

Reading is measured before any repair. Cell accuracy counts all 81 cells, blank ones included, and a
board whose grid was not found has every cell wrong. A board is right only if all 81 cells are.

Then each image is solved, which ends in one of these ways:

    right            the right answer, with nothing changed
    right, corrected the right answer, after a correction that is reported
    refused          no answer: no grid was found, or the digits have no single solution
    wrong, flagged   a wrong answer that came with a correction or a doubtful cell
    wrong, silent    a wrong answer with no warning, which is the worst result
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import time
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from data import WORKERS
from fonts import font_files
from PIL import Image
from render import CATEGORIES, DAMAGED, PHOTOS, SCREENSHOTS, random_puzzle, render

from snapdoku.board import Board, cell_name
from snapdoku.solver import Status, solve
from snapdoku.vision import IMAGE_FORMATS, GridNotFound, scan_and_solve

HERE = Path(__file__).parent
PHOTO_FOLDER = HERE.parent / "tests/data/vision/photos"
OBJECTS = {"jigsaw.jpg", "board-game.jpg"}  # the photos of something other than paper
SAVED = HERE / "evaluation.json"

ENDINGS = ("right", "right, corrected", "refused", "wrong, flagged", "wrong, silent")


@dataclass(frozen=True)
class Outcome:
    """How one image went. `reads` holds (truth, read, confidence) for each cell."""

    name: str
    category: str
    found: bool
    misplaced: float  # the furthest corner from its true place, in cells
    reads: tuple[tuple[int, int, float], ...]
    ending: str
    status: str
    corrections: tuple[tuple[int, int, int], ...]
    seconds: float

    @property
    def wrong(self) -> int:
        return sum(truth != read for truth, read, _ in self.reads) if self.found else 81


def read_board(
    name: str, category: str, image: Image.Image, cells: Sequence[int], corners: object = None
) -> Outcome:
    started = time.perf_counter()
    try:
        result = scan_and_solve(image)
    except GridNotFound:
        seconds = time.perf_counter() - started
        return Outcome(name, category, False, 9.0, (), "refused", "no grid", (), seconds)
    seconds = time.perf_counter() - started
    misplaced = 0.0
    if corners is not None:
        true = np.asarray(corners)
        side = np.linalg.norm(true[1] - true[0]) / 9
        misplaced = float(
            np.linalg.norm(true - np.asarray(result.scan.corners), axis=1).max() / side
        )
    reads = tuple(
        (truth, read.digit, read.confidence)
        for truth, read in zip(cells, result.scan.reads, strict=True)
    )
    truth = solve(Board(tuple(cells)))
    if result.result.status != Status.UNIQUE:
        ending = "refused"
    elif truth.status == Status.UNIQUE and result.result.solutions == truth.solutions:
        ending = "right, corrected" if result.corrections else "right"
    else:
        ending = "wrong, " + ("flagged" if result.corrections or result.doubtful else "silent")
    status = str(result.result.status)
    return Outcome(
        name, category, True, misplaced, reads, ending, status, result.corrections, seconds
    )


def rendered(index: int, seed: str, fonts: Sequence[Path], categories: Sequence[str]) -> Outcome:
    category = categories[index % len(categories)]
    rng = random.Random(f"{seed}-{index}")
    sample = render(rng, category, fonts, random_puzzle(rng))
    return read_board(f"{category}-{index}", category, sample.image, sample.cells, sample.corners)


def photographs(folder: Path = PHOTO_FOLDER) -> list[Outcome]:
    labels = json.loads((folder / "labels.json").read_text(encoding="utf-8"))
    outcomes = []
    for name, line in labels.items():
        category = "photos of objects" if name in OBJECTS else "photos of paper"
        with Image.open(folder / name, formats=IMAGE_FORMATS) as image:
            outcomes.append(read_board(name, category, image, [int(c) for c in line]))
    return outcomes


def grouped(outcomes: Sequence[Outcome]) -> dict[str, list[Outcome]]:
    names = (*CATEGORIES, "photos of paper", "photos of objects")
    groups = {name: [o for o in outcomes if o.category == name] for name in names}
    groups["= clean screenshots"] = [o for o in outcomes if o.category in SCREENSHOTS]
    groups["= damaged"] = [o for o in outcomes if o.category in DAMAGED]
    groups["= photo-like"] = [o for o in outcomes if o.category in PHOTOS]
    groups["= all"] = list(outcomes)
    return {name: group for name, group in groups.items() if group}


def report_reading(outcomes: Sequence[Outcome]) -> dict[str, dict[str, float]]:
    print(f"{'Reading':20}{'boards':>7}{'all right':>10}{'cells':>9}{'no grid':>8}")
    table = {}
    for name, group in grouped(outcomes).items():
        right = sum(o.wrong == 0 for o in group) / len(group)
        cells = 1 - sum(o.wrong for o in group) / (81 * len(group))
        lost = sum(not o.found for o in group)
        print(f"{name:20}{len(group):7}{right:10.2%}{cells:9.3%}{lost:8}")
        table[name.removeprefix("= ")] = {
            "boards": len(group),
            "boards_right": round(right, 5),
            "cells_right": round(cells, 6),
            "no_grid": lost,
        }
    return table


def report_endings(outcomes: Sequence[Outcome]) -> dict[str, dict[str, int]]:
    print(f"\n{'Answers':20}" + "".join(f"{name:>18}" for name in ENDINGS))
    table = {}
    for name, group in grouped(outcomes).items():
        counts = Counter(o.ending for o in group)
        print(f"{name:20}" + "".join(f"{counts[ending]:18}" for ending in ENDINGS))
        table[name.removeprefix("= ")] = {ending: counts[ending] for ending in ENDINGS}
    return table


def report_confidence(outcomes: Sequence[Outcome]) -> list[dict[str, float]]:
    """Compare the confidence of each read with how often it was right."""
    reads = [(t == r, c) for o in outcomes for t, r, c in o.reads]
    print(f"\n{'Confidence':14}{'reads':>8}{'wrong':>7}{'wrong %':>10}")
    table = []
    for low, high in ((0, 0.5), (0.5, 0.7), (0.7, 0.9), (0.9, 0.99), (0.99, 0.999), (0.999, 1.01)):
        inside = [right for right, c in reads if low <= c < high]
        wrong = inside.count(False)
        share = wrong / len(inside) if inside else 0.0
        print(f"{low:<5} to {min(high, 1):<5} {len(inside):8}{wrong:7}{share:10.3%}")
        table.append({"from": low, "reads": len(inside), "wrong": wrong})
    sure = [right for right, c in reads if c >= 0.9]
    print(f"At 0.90 or more: {sure.count(False)} wrong of {len(sure)}")
    return table


def describe(outcome: Outcome) -> str:
    """Say in one line what went wrong with an image."""
    if not outcome.found:
        return f"{outcome.name}: {outcome.ending}, no grid found"
    wrong = [(cell, *read) for cell, read in enumerate(outcome.reads) if read[0] != read[1]]
    parts = [f"{cell_name(cell)} {t} as {r} ({c:.2f})" for cell, t, r, c in wrong[:4]]
    if len(wrong) > 4:
        parts.append(f"{len(wrong) - 4} more")
    text = f"{outcome.name}: {outcome.ending}, {outcome.status}; read " + ", ".join(parts)
    if outcome.misplaced > 0.25:
        text += f"; corner off by {outcome.misplaced:.2f} cells"
    if outcome.corrections:
        changes = [f"{cell_name(cell)} {old} to {new}" for cell, old, new in outcome.corrections]
        text += "; corrected " + ", ".join(changes)
    return text


def report(outcomes: Sequence[Outcome]) -> dict[str, Any]:
    figures: dict[str, Any] = {
        "reading": report_reading(outcomes),
        "answers": report_endings(outcomes),
        "confidence": report_confidence(outcomes),
        "not_right": [describe(o) for o in outcomes if o.wrong or o.ending.startswith("wrong")],
    }
    print(f"\n{len(figures['not_right'])} images were not read perfectly")
    for line in figures["not_right"]:
        print(f"  {line}")
    return figures


def timing(work: Any, count: int) -> dict[str, float]:
    """Time some images one after another, without the work of rendering them."""
    work(0)  # loads the model
    times = [1000 * work(index).seconds for index in range(count)]
    median, slow = np.percentile(times, (50, 95))
    print(
        f"\nImage to answer, one at a time: median {median:.0f} ms, 95th percentile {slow:.0f} ms"
    )
    return {"images": count, "median_ms": round(median), "p95_ms": round(slow)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure how well images are read and solved.")
    parser.add_argument("--photos", action="store_true", help="use only the real photos")
    parser.add_argument("--split", choices=["train", "val", "test"], default="test")
    parser.add_argument("--boards", type=int, default=1200)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--category", choices=CATEGORIES, action="append")
    parser.add_argument("--workers", type=int, default=WORKERS)
    parser.add_argument("--save", action="store_true", help=f"write the figures to {SAVED.name}")
    args = parser.parse_args()
    if args.photos:
        report(photographs())
        return

    seed = f"{args.split}-eval-{args.seed}"
    work = partial(
        rendered,
        seed=seed,
        fonts=font_files(args.split),
        categories=args.category or CATEGORIES,
    )
    with ProcessPoolExecutor(args.workers, initializer=cv2.setNumThreads, initargs=(1,)) as pool:
        outcomes = list(pool.map(work, range(args.boards), chunksize=8))
    figures = {
        "fonts": args.split,
        "seed": args.seed,
        "versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "opencv": cv2.__version__,
        },
        "rendered": report(outcomes),
    }
    print("\n--- Real photos ---\n")
    figures["photos"] = report(photographs())
    figures["timing"] = timing(work, min(args.boards, 96))
    if args.save:
        SAVED.write_text(json.dumps(figures, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
