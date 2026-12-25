"""Puzzle generation."""

from __future__ import annotations

from snapdoku.board import Board


def generate(
    seed: int | None = None, clues: int | None = None, difficulty: str | None = None
) -> Board:
    """Generate a puzzle with exactly one solution."""
    raise NotImplementedError
