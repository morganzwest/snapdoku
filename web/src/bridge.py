"""The glue between the page and the snapdoku package. It runs inside Pyodide.

The page calls `call(name, arguments)` with JSON and gets JSON back. Boards cross as 81-digit
strings. Everything about Sudoku comes from the package; this only gathers and names it.
"""

import json
import statistics
import time
from collections import Counter
from dataclasses import asdict, replace
from itertools import islice

from snapdoku import Board, Status, explain, generate, hint, solve, solve_trace

_LONGEST_TRACE = 20_000
_CURVE_PARTS = 150  # how finely to draw a long search
_picture = None  # the last image scanned, and what was read from it
_scanned = None


def call(name, arguments):
    try:
        return json.dumps({"value": _COMMANDS[name](*json.loads(arguments))})
    except ValueError as error:  # BoardError and GridNotFound are both kinds of ValueError
        return json.dumps({"refused": type(error).__name__, "message": str(error)})


def _parse(text):
    return Board.parse(text).to_line()


def _conflicts(line):
    return [asdict(conflict) for conflict in Board.parse(line).conflicts()]


def _solve(line):
    board = Board.parse(line)
    start = time.perf_counter()
    result = solve(board)
    return {**_describe(board, result), "ms": (time.perf_counter() - start) * 1000}


def _describe(board, result):
    found = {
        "status": str(result.status),
        "solutions": [solution.to_line() for solution in result.solutions],
        "conflicts": [asdict(conflict) for conflict in result.conflicts],
        "difficulty": None,
        "problem": None,
    }
    if result.status is Status.UNIQUE:
        found["difficulty"] = explain(board).difficulty
    elif result.status is Status.UNSOLVABLE:
        found["problem"] = _why_unsolvable(board)
    return found


def _why_unsolvable(board):
    """Find something a person can check: a dead end on the board, or a clue that breaks it."""
    lines = [[r * 9 + c for c in range(9)] for r in range(9)]
    lines += [[r * 9 + c for r in range(9)] for c in range(9)]
    boxes = [[(b // 3 * 3 + i // 3) * 9 + b % 3 * 3 + i % 3 for i in range(9)] for b in range(9)]
    units = lines + boxes
    names = [f"{kind} {n}" for kind in ("row", "column", "box") for n in range(1, 10)]
    left = {}
    for cell, digit in enumerate(board.cells):
        if not digit:
            seen = {board.cells[peer] for unit in units if cell in unit for peer in unit}
            left[cell] = set(range(1, 10)) - seen
            if not left[cell]:
                return {"kind": "cell", "cells": [cell]}
    for name, unit in zip(names, units, strict=True):
        blanks = [cell for cell in unit if cell in left]
        for digit in range(1, 10):
            if digit not in {board.cells[cell] for cell in unit} and not any(
                digit in left[cell] for cell in blanks
            ):
                return {"kind": "digit", "digit": digit, "unit": name, "cells": blanks}

    suspects = []
    deadline = time.perf_counter() + 2
    for cell, digit in enumerate(board.cells):
        if digit and time.perf_counter() < deadline:
            without = Board((*board.cells[:cell], 0, *board.cells[cell + 1 :]))
            if solve(without, limit=1).solutions:
                suspects.append(cell)
    return {"kind": "clues", "cells": suspects}


def _hint(line):
    step = hint(Board.parse(line))
    return asdict(step) if step else None


def _explain(line):
    return asdict(explain(Board.parse(line)))


def _trace(line):
    events = islice(solve_trace(Board.parse(line)), _LONGEST_TRACE)
    return [
        [event.kind, "".join(map(str, event.cells)), event.cell, event.digit] for event in events
    ]


def _performance(line):
    """Time a solve properly, and count what the solver did. The board must have one answer."""
    board = Board.parse(line)
    first = solve(board, limit=1)
    both = solve(board)
    explanation = explain(board)
    [rate] = _time(lambda: explain(board))
    # The browser speeds code up as it runs, so let that happen before timing the solver.
    _time(lambda: solve(board))
    whole, search = _time(lambda: solve(board), lambda: solve(board, limit=1))
    return {
        "solve": whole,
        "first": search["typical"],
        "rate": rate["typical"],
        "nodes": both.nodes,
        "first_nodes": first.nodes,
        "techniques": Counter(step.technique for step in explanation.steps).most_common(),
        "finished": explanation.finished,
        **_follow(board),
    }


def _time(*works, budget=0.3, fewest=3):
    """Time some work in milliseconds, over as many runs as fit in the budget.

    A browser's clock only ticks every 0.1 ms, so quick work is timed several runs at a time.
    Works to be compared take turns, so that anything slowing the browser down affects them all.
    """
    clock = time.perf_counter
    start = clock()
    for work in works:
        work()
    once = max(clock() - start, 0.0001)
    group = int(0.01 / once) + 1
    times = [[] for _ in works]
    start = clock()
    while not times[0] or clock() - start < budget or (len(times[0]) < fewest and once < 1):
        for work, taken in zip(works, times, strict=True):
            lap = clock()
            for _ in range(group):
                work()
            taken.append((clock() - lap) * 1000 / group)
    return [
        {
            "runs": len(taken) * group,
            "typical": statistics.median(taken),
            "fastest": min(taken),
            "slowest": max(taken),
        }
        for taken in times
    ]


def _follow(board):
    """Go through the search for the answer, counting what happens."""
    given = 81 - board.cells.count(0)
    filled = [given]
    kinds = Counter()
    before = 81 - given
    held = most = 0
    for event in solve_trace(board):
        if event.kind in ("given", "solved"):
            continue
        if event.kind == "guess":
            if not kinds["guess"]:
                before = filled[-1] - given
            held += 1
            most = max(most, held)
        elif event.kind == "backtrack":
            held -= 1
        kinds[event.kind] += 1
        filled.append(81 - event.cells.count(0))
    return {
        "given": given,
        "before": before,
        "guesses": kinds["guess"],
        "undone": kinds["backtrack"],
        "most": most,
        "written": kinds["single"] + kinds["guess"],
        "curve": _thin(list(enumerate(filled))),
    }


def _thin(points):
    """Keep the highest and lowest of each part of a long line, so that it looks the same."""
    if len(points) <= 2 * _CURVE_PARTS:
        return points
    kept = {points[0], points[-1]}
    for part in range(_CURVE_PARTS):
        start, end = (len(points) * n // _CURVE_PARTS for n in (part, part + 1))
        kept.add(min(points[start:end], key=lambda point: point[1]))
        kept.add(max(points[start:end], key=lambda point: point[1]))
    return sorted(kept)


def _attempt(seed):
    """Make one puzzle and rate it.

    The page repeats this until it gets the difficulty it wants. `generate(difficulty=...)` does
    the same, but this leaves gaps in which the search can be cancelled.
    """
    puzzle = generate(seed=seed)
    return {"line": puzzle.to_line(), "difficulty": explain(puzzle).difficulty}


def scan_pixels(pixels, width, height):
    """Read and solve a picture given as RGBA pixels."""
    global _picture, _scanned
    from PIL import Image

    from snapdoku import vision
    from snapdoku.vision._repair import check
    from snapdoku.vision._scan import scan

    _picture = _scanned = None
    image = Image.frombytes("RGBA", (width, height), pixels.to_bytes()).convert("RGB")
    stages = {}
    last = time.perf_counter()

    def lap(stage):
        nonlocal last
        now = time.perf_counter()
        stages[stage] = (now - last) * 1000
        last = now

    try:
        found = check(scan(image, lap))
    except vision.GridNotFound as error:
        return json.dumps({"refused": "GridNotFound", "message": str(error)})
    lap("check")
    _picture, _scanned = image, found
    cells = list(found.scan.board.cells)
    for cell, _, corrected in found.corrections:
        cells[cell] = corrected
    board = Board(tuple(cells))
    value = {
        **_describe(board, found.result),
        "line": board.to_line(),
        "read": found.scan.board.to_line(),
        "confidence": [read.confidence for read in found.scan.reads],
        "ink": [read.ink for read in found.scan.reads],
        "corners": found.scan.corners,
        "turned": found.scan.turned,
        "corrections": found.corrections,
        "doubtful": found.doubtful,
        "stages": stages,
    }
    return json.dumps({"value": value})


def draw_answer(line):
    """Draw the answer on the last picture, using the clues as the user left them."""
    from snapdoku import vision

    board = Board.parse(line)
    # A cell that the user fixed was read wrongly, so what was read there no longer counts.
    reads = tuple(
        read if read.digit == digit else vision.CellRead(digit, 1.0, (), read.ink)
        for read, digit in zip(_scanned.scan.reads, board.cells, strict=True)
    )
    scan = replace(_scanned.scan, board=board, reads=reads)
    # Corrections that the user kept are still outlined.
    kept = tuple(change for change in _scanned.corrections if board.cells[change[0]] == change[2])
    fixed = replace(_scanned, scan=scan, result=solve(board), corrections=kept, doubtful=())
    return vision.draw_solution(_picture, fixed).convert("RGBA").tobytes()


_COMMANDS = {
    "parse": _parse,
    "conflicts": _conflicts,
    "solve": _solve,
    "hint": _hint,
    "explain": _explain,
    "trace": _trace,
    "performance": _performance,
    "attempt": _attempt,
}
