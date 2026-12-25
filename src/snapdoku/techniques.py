"""Step-by-step solving the way a person would do it, without guessing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from snapdoku.board import Board


@dataclass(frozen=True, slots=True)
class Step:
    """One deduction. Placements and eliminations are `(cell, digit)` pairs."""

    technique: str
    level: Literal["easy", "medium", "hard"]
    placements: tuple[tuple[int, int], ...]
    eliminations: tuple[tuple[int, int], ...]
    reason: str


@dataclass(frozen=True, slots=True)
class Explanation:
    """Every step found. `finished` is False when the rest needs search."""

    steps: tuple[Step, ...]
    difficulty: Literal["easy", "medium", "hard", "expert"]
    finished: bool


def explain(board: Board) -> Explanation:
    """Explain how to solve a board, and rate its difficulty."""
    raise NotImplementedError


def hint(board: Board) -> Step | None:
    """Return the next step, or None when no known technique helps."""
    raise NotImplementedError
