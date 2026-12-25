"""Reproducible benchmarks for the solver, run by `snapdoku bench`.

Every timing covers the call to the solver only, in one process, after a warm-up.
"""

from __future__ import annotations

import argparse
import ast
import json
import platform
import subprocess
import sys
import tempfile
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

LEGACY_REVISION = "2020-original"
LEGACY_CASES = [
    (puzzle, cell_method, choice_method)
    for puzzle in ("easy", "hardest", "clue17")
    for cell_method, choice_method in (("A", "0"), ("E", "3"))
]
LEGACY_RUNS = 5
LEGACY_LIMIT_S = 30.0

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "benchmarks" / "corpus.txt"
RESULTS = ROOT / "benchmarks" / "results.json"

# Runs in its own process, beside the extracted class. The clock starts after the import, and the
# old engine's printing is discarded.
_LEGACY_RUNNER = """
import json, os, sys, time
from legacy import Sudoku
rows, cell_method, choice_method = json.loads(sys.argv[1])
output, sys.stdout = sys.stdout, open(os.devnull, "w", encoding="utf-8")
sudoku = Sudoku(rows)
start = time.perf_counter()
solved = sudoku.solve(cell_method, choice_method, 0)
seconds = time.perf_counter() - start
grid = [int(digit) for row in sudoku.grid for digit in row] if solved else None
json.dump({"seconds": seconds, "grid": grid}, output)
"""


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
    parser.add_argument(
        "--legacy",
        action="store_true",
        help="also time the 2020 solver, which takes a few minutes",
    )
    args = parser.parse_args(argv)
    if args.nodes_only and args.legacy:
        parser.error("--nodes-only and --legacy cannot be used together")

    try:
        corpus = load_corpus()
        report = Report()
        if args.nodes_only:
            check_nodes(corpus, report)
        else:
            measure(corpus, report)
            if args.legacy:
                measure_legacy(report)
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


def measure_legacy(report: Report) -> None:
    """Time the 2020 solver, stopping at the first solution as it always does."""
    print("\n2020 solver, first solution")
    source = legacy_source()
    if source is None:
        print(
            f"  skipped: git has no {LEGACY_REVISION}:index.py here. In a shallow clone, run: "
            "git fetch --tags --unshallow"
        )
        return
    rows = []
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "legacy.py").write_text(source, encoding="utf-8")
        for puzzle, cell_method, choice_method in LEGACY_CASES:
            times = _time_legacy(folder, puzzle, cell_method, choice_method)
            row = {
                "puzzle": puzzle,
                "strategy": f"{cell_method}+{choice_method}",
                "solved": times is not None,
                "limit_s": LEGACY_LIMIT_S,
                **({"runs": len(times), **_times(times)} if times else {"runs": 1}),
            }
            rows.append(row)
            outcome = (
                f"{row['median_ms']:9.3f} ms (min {row['min_ms']:.3f}, max {row['max_ms']:.3f})"
                if times
                else f"not solved in {LEGACY_LIMIT_S:g} s"
            )
            print(f"  {puzzle:10} {row['strategy']} {outcome}", flush=True)
    report.results["legacy"] = {**_environment(), "revision": LEGACY_REVISION, "cases": rows}


def legacy_source() -> str | None:
    """Return the class from the 2020 file and the imports it needs, or None without the tag.

    It is third-party code under CC BY-SA 3.0, so it is never stored in this repository's files.
    """
    source = _git("show", f"{LEGACY_REVISION}:index.py")
    if source is None:
        return None
    kept: list[ast.stmt] = [
        node
        for node in ast.parse(source).body
        if isinstance(node, ast.ClassDef)
        or (isinstance(node, ast.Import) and all(name.name != "colorama" for name in node.names))
        or (isinstance(node, ast.ImportFrom) and node.module != "colorama")
    ]
    return ast.unparse(ast.Module(body=kept, type_ignores=[]))


def save(results: dict[str, Any]) -> None:
    """Replace the sections that were measured, and keep the others with their own details."""
    try:
        saved = json.loads(RESULTS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    text = json.dumps({**saved, **results}, indent=2) + "\n"
    try:
        RESULTS.write_text(text, encoding="utf-8", newline="\n")
    except OSError as error:
        raise BenchError(f"the results could not be saved: {error}") from None
    print(f"\nSaved to {RESULTS}")


def _time_legacy(
    folder: str, puzzle: str, cell_method: str, choice_method: str
) -> list[float] | None:
    """Return the times in milliseconds, or None if any run passes the limit."""
    board = Board.parse(PUZZLES[puzzle])
    rows = [board.cells[i : i + 9] for i in range(0, 81, 9)]
    command = [sys.executable, "-c", _LEGACY_RUNNER]
    command.append(json.dumps([rows, cell_method, choice_method]))
    times = []
    for _ in range(LEGACY_RUNS):
        try:
            # The extra seconds let Python start, so that the solver gets its full time.
            done = subprocess.run(
                command, cwd=folder, capture_output=True, text=True, timeout=LEGACY_LIMIT_S + 2
            )
        except subprocess.TimeoutExpired:
            return None
        if done.returncode:
            reason = (done.stderr.strip().splitlines() or ["no message"])[-1]
            raise BenchError(f"the 2020 solver failed on {puzzle}: {reason}")
        run = json.loads(done.stdout)
        if run["seconds"] > LEGACY_LIMIT_S:
            return None
        if run["grid"] != list(solve(board).solutions[0].cells):
            raise BenchError(f"the 2020 solver gave a wrong answer for {puzzle}")
        times.append(run["seconds"] * 1000)
    return times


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
