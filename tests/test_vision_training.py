"""Tests for the code in `training/`. They do not need the downloaded fonts."""

from __future__ import annotations

import hashlib
import json
import random
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")
pytest.importorskip("PIL")

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "training"))

import render  # noqa: E402

from snapdoku.board import Board  # noqa: E402
from snapdoku.vision import _model  # noqa: E402

LOCK = json.loads((ROOT / "training/fonts.json").read_text(encoding="utf-8"))
RUN = json.loads((ROOT / "training/run.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("category", render.CATEGORIES)
def test_the_same_seed_draws_the_same_board(category: str) -> None:
    first, second = (render.render(random.Random(5), category, None) for _ in range(2))
    assert first.image.tobytes() == second.image.tobytes()
    assert first.cells == second.cells


def test_another_seed_draws_another_board() -> None:
    first, second = (render.render(random.Random(seed), "light", None) for seed in (5, 6))
    assert first.cells != second.cells


@pytest.mark.parametrize("category", render.CATEGORIES)
def test_corners_are_inside_the_image_and_clockwise(category: str) -> None:
    sample = render.render(random.Random(7), category, None)
    x, y = sample.corners.T
    assert x.min() >= 0 and x.max() <= sample.image.width
    assert y.min() >= 0 and y.max() <= sample.image.height
    assert x[0] < x[1] and x[3] < x[2]
    assert y[0] < y[3] and y[1] < y[2]


def test_boards_have_no_conflicts() -> None:
    rng = random.Random(1)
    for _ in range(200):
        assert Board(render.random_cells(rng)).conflicts() == ()
    assert 0 not in render.random_cells(rng, clues=81)


def test_every_font_has_an_open_licence_and_one_split() -> None:
    families = LOCK["families"]
    names = [family["family"] for family in families]
    assert len(names) == len(set(names))
    assert {family["licence"] for family in families} <= {"OFL-1.1", "Apache-2.0"}
    assert {family["split"] for family in families} == {"train", "val", "test"}
    files = [file["sha256"] for family in families for file in family["files"]]
    assert len(files) == len(set(files))


def test_the_shipped_weights_are_the_recorded_ones() -> None:
    weights = Path(_model.__file__).with_name("digits.npz").read_bytes()
    assert hashlib.sha256(weights).hexdigest() == RUN["weights"]["sha256"]
    assert RUN["fonts_commit"] == LOCK["commit"]


def test_numpy_and_pytorch_agree() -> None:
    torch = pytest.importorskip("torch")
    from train import DigitNet

    weights = _model.load_weights()
    net = DigitNet()
    net.load_state_dict({name: torch.from_numpy(value) for name, value in weights.items()})
    glyphs = [np.zeros((28, 28), np.float32), np.ones((28, 28), np.float32)]
    glyphs += list(np.random.default_rng(0).random((200, 28, 28), np.float32))
    batch = np.stack(glyphs)
    with torch.no_grad():
        scores = net(torch.from_numpy(batch)[:, None])
    assert np.abs(_model.logits(batch) - scores.numpy()).max() < 1e-4
    chances = scores.softmax(1).numpy()
    assert np.abs(_model.classify(batch) - chances).max() < 1e-4


@pytest.mark.slow
def test_reads_boards_in_unseen_fonts() -> None:
    from fonts import FOLDER

    if not FOLDER.exists():
        pytest.skip("the fonts are not downloaded")
    from evaluate import rendered
    from fonts import font_files

    fonts = font_files("test")
    outcomes = [rendered(n, "slow-test", fonts, render.SCREENSHOTS) for n in range(120)]
    right = sum(outcome.wrong == 0 for outcome in outcomes)
    assert right / len(outcomes) >= 0.99
