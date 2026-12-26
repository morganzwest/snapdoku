"""Measure `scan` on boards it has never seen, before any repair.

    python training/evaluate.py                    rendered boards, in the `test` fonts
    python training/evaluate.py --photos           the real photos

Cell accuracy counts all 81 cells, blank ones included, and a board whose grid was not found has
every cell wrong. A board is right only if all 81 cells are.
"""

from __future__ import annotations

import argparse
import json
import random
import time
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import cv2
import numpy as np
from data import WORKERS
from fonts import font_files
from PIL import Image
from render import CATEGORIES, DAMAGED, PHOTOS, SCREENSHOTS, render

from snapdoku.vision import GridNotFound, scan

HERE = Path(__file__).parent
PHOTO_FOLDER = HERE.parent / "tests/data/vision/photos"
OBJECTS = {"jigsaw.jpg", "board-game.jpg"}  # the photos of something other than paper


@dataclass(frozen=True)
class Outcome:
    """How one board went. `reads` holds (truth, read, confidence) for each cell."""

    name: str
    category: str
    found: bool
    misplaced: float  # the furthest corner from its true place, in cells
    reads: tuple[tuple[int, int, float], ...]
    seconds: float

    @property
    def wrong(self) -> int:
        return sum(truth != read for truth, read, _ in self.reads) if self.found else 81


def read_board(
    name: str, category: str, image: Image.Image, cells: Sequence[int], corners: object = None
) -> Outcome:
    started = time.perf_counter()
    try:
        result = scan(image)
    except GridNotFound:
        return Outcome(name, category, False, 9.0, (), time.perf_counter() - started)
    seconds = time.perf_counter() - started
    misplaced = 0.0
    if corners is not None:
        true = np.asarray(corners)
        side = np.linalg.norm(true[1] - true[0]) / 9
        misplaced = float(np.linalg.norm(true - np.asarray(result.corners), axis=1).max() / side)
    reads = tuple(
        (truth, read.digit, read.confidence)
        for truth, read in zip(cells, result.reads, strict=True)
    )
    return Outcome(name, category, True, misplaced, reads, seconds)


def rendered(index: int, seed: str, fonts: Sequence[Path], categories: Sequence[str]) -> Outcome:
    category = categories[index % len(categories)]
    sample = render(random.Random(f"{seed}-{index}"), category, fonts)
    return read_board(f"{category}-{index}", category, sample.image, sample.cells, sample.corners)


def photographs(folder: Path = PHOTO_FOLDER) -> list[Outcome]:
    labels = json.loads((folder / "labels.json").read_text(encoding="utf-8"))
    outcomes = []
    for name, line in labels.items():
        category = "photos of objects" if name in OBJECTS else "photos of paper"
        with Image.open(folder / name) as image:
            outcomes.append(read_board(name, category, image, [int(c) for c in line]))
    return outcomes


def report(outcomes: Sequence[Outcome]) -> dict[str, dict[str, float]]:
    groups = {name: [o for o in outcomes if o.category == name] for name in CATEGORIES}
    for name in ("photos of paper", "photos of objects"):
        groups[name] = [o for o in outcomes if o.category == name]
    groups["= clean screenshots"] = [o for o in outcomes if o.category in SCREENSHOTS]
    groups["= damaged"] = [o for o in outcomes if o.category in DAMAGED]
    groups["= photo-like"] = [o for o in outcomes if o.category in PHOTOS]
    groups["= all"] = list(outcomes)
    print(f"{'':20}{'boards':>7}{'all right':>10}{'cells':>9}{'no grid':>8}{'median':>8}{'p95':>7}")
    table = {}
    for name, group in groups.items():
        if not group:
            continue
        right = sum(o.wrong == 0 for o in group) / len(group)
        cells = 1 - sum(o.wrong for o in group) / (81 * len(group))
        lost = sum(not o.found for o in group)
        median, slow = np.percentile([1000 * o.seconds for o in group], (50, 95))
        print(
            f"{name:20}{len(group):7}{right:10.2%}{cells:9.3%}{lost:8}{median:6.0f}ms{slow:5.0f}ms"
        )
        table[name] = {"boards": len(group), "boards_right": round(right, 5)}
        table[name] |= {"cells_right": round(cells, 6), "no_grid": lost}
    return table


def confidence(outcomes: Sequence[Outcome]) -> list[dict[str, float]]:
    """Compare the confidence of each read with how often it was right."""
    reads = [(t == r, c) for o in outcomes for t, r, c in o.reads]
    print(f"\n{'confidence':14}{'reads':>8}{'wrong':>7}{'wrong %':>10}")
    table = []
    for low, high in ((0, 0.5), (0.5, 0.7), (0.7, 0.9), (0.9, 0.99), (0.99, 0.999), (0.999, 1.01)):
        inside = [right for right, c in reads if low <= c < high]
        wrong = inside.count(False)
        share = wrong / len(inside) if inside else 0.0
        print(f"{low:<5} to {min(high, 1):<5} {len(inside):8}{wrong:7}{share:10.3%}")
        table.append({"from": low, "reads": len(inside), "wrong": wrong})
    sure = [right for right, c in reads if c > 0.9]
    print(f"Above 0.90: {sure.count(False)} wrong of {len(sure)}")
    silent = sum(
        any(t != r for t, r, _ in o.reads) and all(c >= 0.9 for t, r, c in o.reads if t != r)
        for o in outcomes
    )
    print(f"Boards with errors, all of them above 0.90: {silent}")
    return table


def failures(outcomes: Sequence[Outcome], limit: int) -> None:
    bad = [o for o in outcomes if o.wrong]
    print(f"\n{len(bad)} boards with errors")
    for o in bad[:limit]:
        if not o.found:
            print(f"  {o.name}: no grid found")
            continue
        wrong = [(i, *read) for i, read in enumerate(o.reads) if read[0] != read[1]]
        text = ", ".join(
            f"R{i // 9 + 1}C{i % 9 + 1} {t} as {r} ({c:.2f})" for i, t, r, c in wrong[:4]
        )
        more = f" and {len(wrong) - 4} more" if len(wrong) > 4 else ""
        print(f"  {o.name}: corner off by {o.misplaced:.2f} cells; {text}{more}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure how well images are read.")
    parser.add_argument("--photos", action="store_true", help="use the real photos")
    parser.add_argument("--split", choices=["train", "val", "test"], default="test")
    parser.add_argument("--boards", type=int, default=1200)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--category", choices=CATEGORIES, action="append")
    parser.add_argument("--workers", type=int, default=WORKERS, help="use 1 to time it")
    parser.add_argument("--failures", type=int, default=20, help="how many to list")
    parser.add_argument("--json", type=Path, help="also save the figures here")
    args = parser.parse_args()
    if args.photos:
        outcomes = photographs()
    else:
        seed = f"{args.split}-eval-{args.seed}"
        categories = args.category or CATEGORIES
        fonts = font_files(args.split)
        work = partial(rendered, seed=seed, fonts=fonts, categories=categories)
        if args.workers == 1:
            outcomes = [work(index) for index in range(args.boards)]
        else:
            with ProcessPoolExecutor(
                args.workers, initializer=cv2.setNumThreads, initargs=(1,)
            ) as pool:
                outcomes = list(pool.map(work, range(args.boards), chunksize=8))
    table = report(outcomes)
    bins = confidence(outcomes)
    failures(outcomes, args.failures)
    if args.json:
        record = {"boards": table, "confidence": bins}
        args.json.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
