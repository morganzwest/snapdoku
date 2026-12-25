"""The digit classifier in plain NumPy (step 6). Trained by `training/train.py`."""

from __future__ import annotations

from functools import cache
from importlib.resources import files
from typing import Any

import numpy as np

Array = np.ndarray[Any, np.dtype[Any]]

NOT_A_DIGIT = 0
CLASSES = 10  # class 0 is "not a digit" and class n is the digit n


@cache
def load_weights() -> dict[str, Array]:
    """Load the weights that ship with the package."""
    with (
        files("snapdoku.vision").joinpath("digits.npz").open("rb") as file,
        np.load(file, allow_pickle=False) as data,
    ):
        return {name: data[name] for name in data.files}


def classify(glyphs: Array, weights: dict[str, Array] | None = None) -> Array:
    """Return the probability of each class for a batch of 28x28 glyphs."""
    scores = logits(glyphs, weights)
    scores = np.exp(scores - scores.max(axis=1, keepdims=True))
    return np.asarray(scores / scores.sum(axis=1, keepdims=True))


def logits(glyphs: Array, weights: dict[str, Array] | None = None) -> Array:
    """Run the network and return its raw scores."""
    w = load_weights() if weights is None else weights
    x = glyphs.astype(np.float32)[:, None]
    x = _pool(_relu(_convolve(x, w["conv1.weight"], w["conv1.bias"])))
    x = _pool(_relu(_convolve(x, w["conv2.weight"], w["conv2.bias"])))
    x = x.reshape(len(x), -1)
    x = _relu(x @ w["dense1.weight"].T + w["dense1.bias"])
    return np.asarray(x @ w["dense2.weight"].T + w["dense2.bias"])


def _convolve(x: Array, weight: Array, bias: Array) -> Array:
    size = weight.shape[2]
    windows = np.lib.stride_tricks.sliding_window_view(x, (size, size), axis=(2, 3))
    out = np.tensordot(windows, weight, axes=((1, 4, 5), (1, 2, 3)))
    return np.asarray(out + bias).transpose(0, 3, 1, 2)


def _pool(x: Array) -> Array:
    """Take the largest value in each 2x2 block, dropping an odd last row or column."""
    n, channels, height, width = x.shape
    x = x[:, :, : height // 2 * 2, : width // 2 * 2]
    return np.asarray(x.reshape(n, channels, height // 2, 2, width // 2, 2).max(axis=(3, 5)))


def _relu(x: Array) -> Array:
    return np.asarray(np.maximum(x, 0))
