"""Reproducible benchmarks for the solver, run by `snapdoku bench`.

Every timing covers the call to the solver only, in one process, after a warm-up.
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any

from snapdoku.board import Board, BoardError
from snapdoku.generator import generate
from snapdoku.solver import Status, solve

PUZZLES = {
    "easy": "530070000600195000098000060800060003400803001700020006060000280000419005000080079",
    "hardest": "800000000003600000070090200050007000000045700000100030001000068008500010090000400",
    "clue17": "000000000000003085001020000000507000004000100090000000500000073002010000000040009",
    "duplicate": "0" * 79 + "55",
}
MODES = {1: "first solution", 2: "proving uniqueness"}

# The most search nodes allowed for each puzzle and limit. These are the same on any machine.
NODE_TARGETS = {
    ("easy", 1): 1,
    ("easy", 2): 1,
    ("hardest", 1): 141,
    ("hardest", 2): 265,
    ("clue17", 1): 1,
    ("clue17", 2): 1,
    ("duplicate", 1): 0,
    ("duplicate", 2): 0,
}

# The slowest median allowed in milliseconds, on the development machine only.
CEILINGS_MS = {
    ("easy", 1): 0.7,
    ("hardest", 1): 35.0,
    ("hardest", 2): 65.0,
    ("clue17", 1): 1.2,
    ("duplicate", 2): 0.1,
}
CORPUS_CEILINGS_MS = {"p50": 0.8, "p95": 2.6}
GENERATE_CEILING_MS = 70.0

NAMED_RUNS = 50
CORPUS_RUNS = 5
GENERATE_RUNS = 50

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "benchmarks" / "corpus.txt"
RESULTS = ROOT / "benchmarks" / "results.json"


class BenchError(Exception):
    """The benchmark cannot run here."""


@dataclass(slots=True)
class Report:
    """What was measured, and which targets were missed."""

    results: dict[str, Any] = field(default_factory=dict)
    misses: list[str] = field(default_factory=list)

    def check(self, name: str, value: float, most: float, unit: str) -> None:
        """Record a miss if a value is over its limit."""
        if value > most:
            self.misses.append(f"{name}: {value:.4g} {unit}, but the limit is {most:g} {unit}")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the benchmark. Returns 0, 1 for a missed target when checking, or 2 if it cannot run."""
    parser = argparse.ArgumentParser(
        prog="snapdoku bench",
        description="Measure the solver. Timed runs are saved to benchmarks/results.json.",
    )
    parser.add_argument(
        "--check", action="store_true", help="fail if a node target or timing ceiling is missed"
    )
    parser.add_argument(
        "--nodes-only",
        action="store_true",
        help="check search nodes only, without timing anything or saving results",
    )
    args = parser.parse_args(argv)

    try:
        corpus = load_corpus()
        report = Report()
        if args.nodes_only:
            check_nodes(corpus, report)
        else:
            measure(corpus, report)
            save(report.results)
    except BenchError as error:
        print(f"snapdoku bench: {error}", file=sys.stderr)
        return 2

    if not (args.check or args.nodes_only):
        return 0
    if report.misses:
        print("\nMissed targets:", file=sys.stderr)
        for miss in report.misses:
            print(f"  {miss}", file=sys.stderr)
        return 1
    print("\nEvery target that was checked is met.")
    return 0


def load_corpus() -> list[Board]:
    """Read the 200 puzzles. They are in the repository but not in the installed package."""
    try:
        lines = CORPUS.read_text(encoding="utf-8").splitlines()
    except OSError:
        raise BenchError(
            f"the puzzles were not found at {CORPUS}. The benchmark needs a copy of the "
            "repository, installed with: pip install -e ."
        ) from None
    try:
        boards = [Board.parse(line) for line in lines]
    except (BoardError, UnicodeError) as error:
        raise BenchError(f"{CORPUS} is damaged: {error}") from None
    if not boards:
        raise BenchError(f"{CORPUS} is empty.")
    return boards


def check_nodes(corpus: list[Board], report: Report) -> None:
    """Count search nodes, and check that every corpus puzzle has one solution."""
    for (name, limit), most in NODE_TARGETS.items():
        nodes = solve(Board.parse(PUZZLES[name]), limit).nodes
        print(f"{name:10} {MODES[limit]:19} {nodes:4} nodes (at most {most})")
        report.check(f"{name}, {MODES[limit]}", nodes, most, "nodes")
    corpus_nodes = [solve_corpus_puzzle(board, report) for board in corpus]
    print(f"{len(corpus)} corpus puzzles, nodes: {_describe(_spread(corpus_nodes))}")


def solve_corpus_puzzle(board: Board, report: Report) -> int:
    """Return the node count, recording a miss if the puzzle does not have one solution."""
    result = solve(board)
    if result.status is not Status.UNIQUE:
        report.misses.append(f"{board.to_line()}: {result.status}, but it has one solution")
    return result.nodes


def measure(corpus: list[Board], report: Report) -> None:
    """Time the solver and the generator."""
    print(f"{'puzzle':10} {'mode':19} {'median':>10} {'min':>10} {'max':>10} {'nodes':>6}")
    named: list[dict[str, Any]] = []
    for (name, limit), most in NODE_TARGETS.items():
        board = Board.parse(PUZZLES[name])
        nodes = solve(board, limit).nodes
        times = _time(partial(solve, board, limit), NAMED_RUNS)
        timing = _times(times)
        row = {"puzzle": name, "limit": limit, "nodes": nodes, "runs": NAMED_RUNS, **timing}
        named.append(row)
        print(
            f"{name:10} {MODES[limit]:19} {timing['median_ms']:7.3f} ms {timing['min_ms']:7.3f} ms "
            f"{timing['max_ms']:7.3f} ms {nodes:6}"
        )
        report.check(f"{name}, {MODES[limit]}", nodes, most, "nodes")
        if ceiling := CEILINGS_MS.get((name, limit)):
            report.check(f"{name}, {MODES[limit]}", timing["median_ms"], ceiling, "ms")

    corpus_nodes = [solve_corpus_puzzle(board, report) for board in corpus]
    # Whole rounds, so that a brief slowdown cannot affect every run of the same puzzle.
    rounds = [[_time_once(partial(solve, board)) for board in corpus] for _ in range(CORPUS_RUNS)]
    spread = _spread([median(times) for times in zip(*rounds, strict=True)])
    print(f"\n{len(corpus)} corpus puzzles, proving uniqueness, median of {CORPUS_RUNS} runs each")
    print(f"  ms:    {_describe(spread)}\n  nodes: {_describe(_spread(corpus_nodes))}")
    for name, ceiling in CORPUS_CEILINGS_MS.items():
        report.check(f"corpus {name}", spread[name], ceiling, "ms")

    report.results["engine"] = {
        **_environment(),
        "named": named,
        "corpus": {
            "puzzles": len(corpus),
            "limit": 2,
            "runs_per_puzzle": CORPUS_RUNS,
            "ms": spread,
            "nodes": _spread(corpus_nodes),
        },
        "generate": measure_generator(report),
    }


def measure_generator(report: Report) -> dict[str, Any] | None:
    """Time generating one minimal puzzle, over many seeds."""
    try:
        generate(seed=0)
    except NotImplementedError:
        print("\nGenerating: not measured, because the generator is not written yet")
        return None
    times = [_time_once(partial(generate, seed=seed)) for seed in range(GENERATE_RUNS)]
    spread = _spread(times)
    print(f"\nGenerating one minimal puzzle, seeds 0 to {GENERATE_RUNS - 1}")
    print(f"  ms:    {_describe(spread)}")
    report.check("generate p50", spread["p50"], GENERATE_CEILING_MS, "ms")
    return {"seeds": GENERATE_RUNS, "ms": spread}


def save(results: dict[str, Any]) -> None:
    """Write the results over the previous ones."""
    try:
        RESULTS.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8", newline="\n")
    except OSError as error:
        raise BenchError(f"the results could not be saved: {error}") from None
    print(f"\nSaved to {RESULTS}")


def _time_once(action: Callable[[], object]) -> float:
    start = perf_counter()
    action()
    return (perf_counter() - start) * 1000


def _time(action: Callable[[], object], runs: int) -> list[float]:
    for _ in range(3):
        action()  # warm up
    return [_time_once(action) for _ in range(runs)]


def _times(times: list[float]) -> dict[str, float]:
    return {
        "median_ms": round(median(times), 4),
        "min_ms": round(min(times), 4),
        "max_ms": round(max(times), 4),
    }


def _spread(values: Sequence[float]) -> dict[str, float]:
    ordered = sorted(values)
    p95 = ordered[-(-95 * len(ordered) // 100) - 1]  # nearest rank
    return {
        "min": round(ordered[0], 4),
        "p50": round(median(ordered), 4),
        "p95": round(p95, 4),
        "max": round(ordered[-1], 4),
    }


def _describe(spread: dict[str, float]) -> str:
    return ", ".join(f"{name} {value:.4g}" for name, value in spread.items())


def _environment() -> dict[str, str | None]:
    commit = _git("rev-parse", "--short=12", "HEAD")
    if commit and _git("status", "--porcelain", "--", "src"):
        commit += " with uncommitted changes"
    return {
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "python": f"{platform.python_implementation()} {platform.python_version()}",
        "cpu": _cpu(),
        "system": f"{platform.system()} {platform.release()}",
        "commit": commit,
    }


def _cpu() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def _git(*args: str) -> str | None:
    """Return the output of a git command, or None if it fails or git is not installed."""
    try:
        done = subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8"
        )
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


if __name__ == "__main__":
    raise SystemExit(main())
