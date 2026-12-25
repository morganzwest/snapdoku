"""The solving engine."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from snapdoku.board import Board, Conflict


class Status(StrEnum):
    """What the solver found."""

    UNIQUE = "unique"
    MULTIPLE = "multiple"
    UNSOLVABLE = "unsolvable"
    INVALID = "invalid"
    SOLVED = "solved"  # a solution was found, but uniqueness was not checked


@dataclass(frozen=True, slots=True)
class SolveResult:
    """The outcome of a solve. `nodes` counts search steps, including the first."""

    status: Status
    solutions: tuple[Board, ...]
    nodes: int
    conflicts: tuple[Conflict, ...] = ()


@dataclass(frozen=True, slots=True)
class TraceEvent:
    """One step of a solve, with the full board as it stands afterwards."""

    kind: Literal["given", "single", "guess", "backtrack", "solved"]
    cells: tuple[int, ...]
    cell: int | None
    digit: int | None


def solve(board: Board, limit: int = 2) -> SolveResult:
    """Solve a board, stopping once `limit` solutions are found."""
    raise NotImplementedError


def solve_trace(board: Board) -> Iterator[TraceEvent]:
    """Yield each step of a solve, for animation."""
    raise NotImplementedError
