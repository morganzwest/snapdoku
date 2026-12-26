"""Solve Sudoku from text, screenshots and photos."""

from importlib.metadata import version

from snapdoku.board import Board, BoardError, Conflict, cell_name
from snapdoku.generator import generate
from snapdoku.solver import SolveResult, Status, TraceEvent, solve, solve_trace
from snapdoku.techniques import Explanation, Step, explain, hint

__version__ = version("snapdoku")

__all__ = [
    "Board",
    "BoardError",
    "Conflict",
    "Explanation",
    "SolveResult",
    "Status",
    "Step",
    "TraceEvent",
    "cell_name",
    "explain",
    "generate",
    "hint",
    "solve",
    "solve_trace",
]
