"""Train the digit model and export it for NumPy.

    python training/train.py

Writes `src/snapdoku/vision/digits.npz` and `training/run.json`, which records the seed,
settings, package versions and results. The fonts in the `test` split are never touched here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from pathlib import Path

import cv2
import numpy as np
import PIL
import torch
from data import glyphs
from fonts import LOCK
from torch import Tensor, nn
from torch.nn import functional

from snapdoku.vision import _model

HERE = Path(__file__).parent
WEIGHTS = HERE.parent / "src/snapdoku/vision/digits.npz"


class DigitNet(nn.Module):
    """The network in section 4.5 of the plan: about 27,600 weights."""

    def __init__(self) -> None:
        super().__init__()
        self.conv1 = nn.Conv2d(1, 8, 3)
        self.conv2 = nn.Conv2d(8, 16, 3)
        self.dense1 = nn.Linear(16 * 5 * 5, 64)
        self.dense2 = nn.Linear(64, _model.CLASSES)

    def forward(self, x: Tensor) -> Tensor:
        x = functional.max_pool2d(functional.relu(self.conv1(x)), 2)
        x = functional.max_pool2d(functional.relu(self.conv2(x)), 2)
        out: Tensor = self.dense2(functional.relu(self.dense1(x.flatten(1))))
        return out


def augment(x: Tensor, random: torch.Generator) -> Tensor:
    """Shift, stretch, slant and fade each glyph a little."""
    n = len(x)

    def spread(amount: float) -> Tensor:
        return (torch.rand(n, generator=random) * 2 - 1) * amount

    theta = torch.zeros(n, 2, 3)
    theta[:, 0, 0] = 1 + spread(0.1)
    theta[:, 1, 1] = 1 + spread(0.1)
    theta[:, 0, 1] = spread(0.15)
    theta[:, 1, 0] = spread(0.08)
    theta[:, :, 2] = torch.stack([spread(0.1), spread(0.1)], dim=1)
    grid = functional.affine_grid(theta, [n, 1, 28, 28], align_corners=False)
    x = functional.grid_sample(x, grid, align_corners=False)
    gamma = torch.exp(spread(0.5))[:, None, None, None]
    return x.clamp(1e-4, 1) ** gamma


def temperature(scores: Tensor, classes: Tensor) -> float:
    """Find the scale that makes the probabilities match how often the model is right."""
    scales = torch.logspace(-0.7, 0.7, 141)
    losses = torch.stack([functional.cross_entropy(scores / s, classes) for s in scales])
    return float(scales[losses.argmin()])


def main() -> None:
    parser = argparse.ArgumentParser(description="Train the digit model.")
    parser.add_argument("--boards", type=int, default=7200)
    parser.add_argument("--val-boards", type=int, default=720)
    parser.add_argument("--epochs", type=int, default=14)
    parser.add_argument("--batch", type=int, default=256)
    parser.add_argument("--rate", type=float, default=2e-3)
    parser.add_argument("--decay", type=float, default=1e-3)
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()

    started = time.time()
    torch.set_num_threads(8)
    torch.manual_seed(args.seed)
    random = torch.Generator().manual_seed(args.seed)
    train_images, train_classes = glyphs("train", args.boards, args.seed)
    val_images, val_classes = glyphs("val", args.val_boards, args.seed)
    print(f"{len(train_images)} training glyphs in {time.time() - started:.0f} s", flush=True)
    x, y = torch.from_numpy(train_images), torch.from_numpy(train_classes)
    val_x = torch.from_numpy(val_images)[:, None].float() / 255
    val_y = torch.from_numpy(val_classes)

    net = DigitNet()
    optimiser = torch.optim.AdamW(net.parameters(), lr=args.rate, weight_decay=args.decay)
    steps = args.epochs * -(-len(x) // args.batch)
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimiser, args.rate * 2, total_steps=steps)
    scores = torch.empty(0)
    for epoch in range(args.epochs):
        net.train()
        total = 0.0
        for batch in torch.randperm(len(x), generator=random).split(args.batch):
            loss = functional.cross_entropy(
                net(augment(x[batch][:, None].float() / 255, random)), y[batch]
            )
            optimiser.zero_grad()
            loss.backward()
            optimiser.step()
            schedule.step()
            total += float(loss.detach()) * len(batch)
        net.eval()
        with torch.no_grad():
            scores = net(val_x)
        wrong = int((scores.argmax(1) != val_y).sum())
        print(
            f"epoch {epoch + 1}: loss {total / len(x):.4f}, {wrong} wrong of {len(val_y)}",
            flush=True,
        )

    # Dividing the last layer by the temperature calibrates the model at no cost.
    scale = temperature(scores, val_y)
    with torch.no_grad():
        net.dense2.weight /= scale
        net.dense2.bias /= scale
        scores = net(val_x)
    weights = {name: value.detach().numpy() for name, value in net.state_dict().items()}
    np.savez(WEIGHTS, **weights)  # type: ignore[arg-type]
    difference = float(
        np.abs(_model.logits(val_images[:4096] / 255, weights) - scores[:4096].numpy()).max()
    )
    sure = scores.softmax(1).max(1).values > 0.9
    record = {
        "settings": vars(args),
        "fonts_commit": LOCK["commit"],
        "versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "opencv": cv2.__version__,
            "pillow": PIL.__version__,
            "torch": torch.__version__,
        },
        "weights": {
            "count": sum(value.size for value in weights.values()),
            "bytes": WEIGHTS.stat().st_size,
            "sha256": hashlib.sha256(WEIGHTS.read_bytes()).hexdigest(),
        },
        "training_glyphs": len(x),
        "temperature": round(scale, 3),
        "validation": {
            "glyphs": len(val_y),
            "wrong": int((scores.argmax(1) != val_y).sum()),
            "above_0.90": int(sure.sum()),
            "wrong_above_0.90": int(((scores.argmax(1) != val_y) & sure).sum()),
        },
        "largest_numpy_torch_difference": difference,
        "seconds": round(time.time() - started),
    }
    (HERE / "run.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    main()
