"""Step-by-step solving the way a person would do it, without guessing."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import combinations, product
from typing import Literal

from snapdoku.board import Board, cell_name
from snapdoku.solver import _ALL, _BOXES, _COLUMNS, _PEERS, _ROWS, Status, solve

# Boxes come first because they are the easiest units to check by eye.
_ROW_NAMES = [(f"row {number}", unit) for number, unit in enumerate(_ROWS, start=1)]
_COLUMN_NAMES = [(f"column {number}", unit) for number, unit in enumerate(_COLUMNS, start=1)]
_BOX_NAMES = [(f"box {number}", unit) for number, unit in enumerate(_BOXES, start=1)]
_LINE_NAMES = _ROW_NAMES + _COLUMN_NAMES
_UNIT_NAMES = _BOX_NAMES + _LINE_NAMES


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
    """Explain how to solve a board, and rate its difficulty.

    A placement also rules its digit out of the rest of the row, column and box. That is not
    listed in the step's eliminations. Raises `ValueError` unless there is exactly one solution.
    """
    _require_unique(board)
    grid = _Grid(board)
    steps: list[Step] = []
    difficulty: Literal["easy", "medium", "hard"] = "easy"
    while step := _next_step(grid):
        grid.apply(step)
        steps.append(step)
        if step.level == "hard" or difficulty == "easy":
            difficulty = step.level
    finished = 0 not in grid.cells
    return Explanation(tuple(steps), difficulty if finished else "expert", finished)


def hint(board: Board) -> Step | None:
    """Return the next step, or None when no known technique helps or the board is complete.

    A board cannot store eliminations, so the hint always starts from the digits on it. Raises
    `ValueError` unless there is exactly one solution.
    """
    _require_unique(board)
    return _next_step(_Grid(board))


class _Grid:
    """The digits placed so far, and the candidates left in each blank cell.

    Candidates are 9-bit integers, as in the solver, but a filled cell has none. A digit already
    placed in a unit therefore has no places left there.
    """

    __slots__ = ("candidates", "cells")

    def __init__(self, board: Board) -> None:
        self.cells = [0] * 81
        self.candidates = [_ALL] * 81
        for cell, digit in enumerate(board.cells):
            if digit:
                self.place(cell, digit)

    def place(self, cell: int, digit: int) -> None:
        self.cells[cell] = digit
        self.candidates[cell] = 0
        for peer in _PEERS[cell]:
            self.candidates[peer] &= ~_bit(digit)

    def apply(self, step: Step) -> None:
        for cell, digit in step.placements:
            self.place(cell, digit)
        for cell, digit in step.eliminations:
            self.candidates[cell] &= ~_bit(digit)

    def places(self, unit: Iterable[int], digit: int) -> tuple[int, ...]:
        """Find the cells of a unit where a digit can still go."""
        bit = _bit(digit)
        return tuple(cell for cell in unit if self.candidates[cell] & bit)

    def present(self, cells: Iterable[int], digits: int) -> tuple[tuple[int, int], ...]:
        """List which of some digits are still candidates in some cells, as eliminations."""
        return tuple(
            (cell, digit) for cell in cells for digit in _digits(self.candidates[cell] & digits)
        )


def _next_step(grid: _Grid) -> Step | None:
    """Find the easiest step that makes progress."""
    for technique in _TECHNIQUES:
        if step := technique(grid):
            return step
    return None


def _naked_single(grid: _Grid) -> Step | None:
    """Find a cell with one candidate left."""
    for cell, left in enumerate(grid.candidates):
        if left and not left & (left - 1):
            digit = left.bit_length()
            seen = {grid.cells[peer] for peer in _PEERS[cell]} - {0}
            why = (
                "every other digit is already in its row, column or box"
                if len(seen) == 8
                else "every other digit has been ruled out there"
            )
            reason = f"{cell_name(cell)} must be {digit}: {why}."
            return Step("naked single", "easy", ((cell, digit),), (), reason)
    return None


def _hidden_single(grid: _Grid) -> Step | None:
    """Find a digit with one place left in a unit."""
    for name, unit in _UNIT_NAMES:
        for digit in range(1, 10):
            places = grid.places(unit, digit)
            if len(places) == 1:
                reason = (
                    f"{cell_name(places[0])} must be {digit}: "
                    f"it is the only place for {_a(digit)} in {name}."
                )
                return Step("hidden single", "easy", ((places[0], digit),), (), reason)
    return None


def _pointing(grid: _Grid) -> Step | None:
    """Find a digit whose places in a box share a line, which clears the rest of the line."""
    return _locked(grid, "pointing", _BOX_NAMES, _LINE_NAMES)


def _claiming(grid: _Grid) -> Step | None:
    """Find a digit whose places in a line share a box, which clears the rest of the box."""
    return _locked(grid, "claiming", _LINE_NAMES, _BOX_NAMES)


def _locked(
    grid: _Grid,
    technique: str,
    sources: Sequence[tuple[str, list[int]]],
    targets: Sequence[tuple[str, list[int]]],
) -> Step | None:
    for source_name, source in sources:
        for digit in range(1, 10):
            places = grid.places(source, digit)
            if not 2 <= len(places) <= 3:  # a box and a line share only three cells
                continue
            for target_name, target in targets:
                if not set(places) <= set(target):
                    continue
                eliminations = grid.present(_others(target, places), _bit(digit))
                if eliminations:
                    reason = (
                        f"In {source_name}, {_a(digit)} can only go in {_names(places, 'or')}. "
                        f"{'Both' if len(places) == 2 else 'All three'} are in {target_name}, so "
                        f"no other cell there can be {digit}: {_rule_out(eliminations)}."
                    )
                    return Step(technique, "medium", (), eliminations, reason)
    return None


def _naked_pair(grid: _Grid) -> Step | None:
    return _naked_subset(grid, 2, "naked pair", "medium")


def _naked_triple(grid: _Grid) -> Step | None:
    return _naked_subset(grid, 3, "naked triple", "hard")


def _naked_subset(
    grid: _Grid, size: int, technique: str, level: Literal["medium", "hard"]
) -> Step | None:
    """Find cells in a unit that share as many candidates as there are cells.

    They use up those digits, so no other cell in the unit can have them.
    """
    for name, unit in _UNIT_NAMES:
        few = [cell for cell in unit if 0 < grid.candidates[cell].bit_count() <= size]
        for cells in combinations(few, size):
            digits = 0
            for cell in cells:
                digits |= grid.candidates[cell]
            if digits.bit_count() != size:
                continue
            if eliminations := grid.present(_others(unit, cells), digits):
                reason = (
                    f"{_names(cells)} can only be {_join(_digits(digits), 'or')}, so in {name} "
                    f"they use up {'both' if size == 2 else 'all three'} digits: "
                    f"{_rule_out(eliminations)}."
                )
                return Step(technique, level, (), eliminations, reason)
    return None


def _hidden_pair(grid: _Grid) -> Step | None:
    return _hidden_subset(grid, 2, "hidden pair", "medium")


def _hidden_triple(grid: _Grid) -> Step | None:
    return _hidden_subset(grid, 3, "hidden triple", "hard")


def _hidden_subset(
    grid: _Grid, size: int, technique: str, level: Literal["medium", "hard"]
) -> Step | None:
    """Find digits in a unit that share as many places as there are digits.

    They need all of those cells, so no other digit can go there.
    """
    for name, unit in _UNIT_NAMES:
        places = {digit: grid.places(unit, digit) for digit in range(1, 10)}
        few = [digit for digit, cells in places.items() if 0 < len(cells) <= size]
        for digits in combinations(few, size):
            cells = sorted({cell for digit in digits for cell in places[digit]})
            if len(cells) != size:
                continue
            others = _ALL
            for digit in digits:
                others &= ~_bit(digit)
            if eliminations := grid.present(cells, others):
                reason = (
                    f"In {name}, {_join(digits)} can only go in {_names(cells)}, so "
                    f"no other digit fits in those cells: {_rule_out(eliminations)}."
                )
                return Step(technique, level, (), eliminations, reason)
    return None


def _x_wing(grid: _Grid) -> Step | None:
    """Find a digit limited to the same two columns in two rows, or the other way round.

    The two rows need one each, in different columns, so the columns can have no others.
    """
    for lines, crossings, line_kind, crossing_kind in (
        (_ROWS, _COLUMNS, "rows", "columns"),
        (_COLUMNS, _ROWS, "columns", "rows"),
    ):
        for digit in range(1, 10):
            pairs = [
                (number, positions)
                for number, line in enumerate(lines)
                if len(positions := _positions(grid, line, digit)) == 2
            ]
            for (first, positions), (second, others) in combinations(pairs, 2):
                if positions != others:
                    continue
                corners = [lines[line][at] for line in (first, second) for at in positions]
                crossed = [cell for at in positions for cell in crossings[at]]
                if eliminations := grid.present(_others(crossed, corners), _bit(digit)):
                    crossing_numbers = _join([at + 1 for at in positions])
                    reason = (
                        f"In {line_kind} {first + 1} and {second + 1}, {_a(digit)} can only go in "
                        f"{crossing_kind} {crossing_numbers}. Those two {line_kind} must use one "
                        f"{crossing_kind[:-1]} each, so no other cell in {crossing_kind} "
                        f"{crossing_numbers} can be {digit}: {_rule_out(eliminations)}."
                    )
                    return Step("x-wing", "hard", (), eliminations, reason)
    return None


def _xy_wing(grid: _Grid) -> Step | None:
    """Find a cell with two candidates, each of which forces the same digit into another cell.

    One of those two cells must have that digit, so no cell that sees both can.
    """
    pairs = [cell for cell, left in enumerate(grid.candidates) if left.bit_count() == 2]
    for pivot in pairs:
        wings = [cell for cell in pairs if cell in _PEERS[pivot]]
        for first, second in combinations(wings, 2):
            left = [grid.candidates[cell] for cell in (pivot, first, second)]
            if len(set(left)) != 3 or (left[0] | left[1] | left[2]).bit_count() != 3:
                continue  # not XY, XZ and YZ
            shared = left[1] & left[2]
            if eliminations := grid.present(_common_peers(first, second), shared):
                digit = shared.bit_length()
                one, other = ((left[0] & wing).bit_length() for wing in left[1:])
                reason = (
                    f"{cell_name(pivot)} can only be {one} or {other}. If it is {one}, "
                    f"{cell_name(first)} must be {digit}. If it is {other}, {cell_name(second)} "
                    f"must be {digit}. Either way, {_one_of(first, second, digit)}: "
                    f"{_rule_out(eliminations)}."
                )
                return Step("xy-wing", "hard", (), eliminations, reason)
    return None


def _turbot_fish(grid: _Grid) -> Step | None:
    """Find two units with two places each for a digit, where a place in one sees one in the other.

    Those two places cannot both have the digit, so at least one of the two far places does, and
    no cell that sees both can. The skyscraper and the two-string kite are both examples.
    """
    for digit in range(1, 10):
        links = [
            (name, places)
            for name, unit in _UNIT_NAMES
            if len(places := grid.places(unit, digit)) == 2
        ]
        for (first_name, first), (second_name, second) in combinations(links, 2):
            if set(first) & set(second):
                continue
            for (far, near), (other_near, other_far) in product(
                (first, first[::-1]), (second, second[::-1])
            ):
                if other_near not in _PEERS[near]:
                    continue
                eliminations = grid.present(_common_peers(far, other_far), _bit(digit))
                if eliminations:
                    meeting = next(
                        name for name, unit in _UNIT_NAMES if near in unit and other_near in unit
                    )
                    reason = (
                        f"In {first_name}, {_a(digit)} can only go in {_names(first, 'or')}. "
                        f"In {second_name}, it can only go in {_names(second, 'or')}. "
                        f"{_names((near, other_near))} are both in {meeting}, so at least one of "
                        f"them is not {digit}. That means {_one_of(far, other_far, digit)}: "
                        f"{_rule_out(eliminations)}."
                    )
                    return Step("turbot fish", "hard", (), eliminations, reason)
    return None


# Easiest first. The order decides both which step comes next and the difficulty.
_TECHNIQUES = (
    _naked_single,
    _hidden_single,
    _pointing,
    _claiming,
    _naked_pair,
    _hidden_pair,
    _naked_triple,
    _hidden_triple,
    _x_wing,
    _xy_wing,
    _turbot_fish,
)


def _require_unique(board: Board) -> None:
    result = solve(board)
    if result.status is Status.INVALID:
        raise ValueError(f"The puzzle is invalid: {'; '.join(map(str, result.conflicts))}.")
    if result.status is Status.UNSOLVABLE:
        raise ValueError("The puzzle is unsolvable: no solution fits the digits given.")
    if result.status is Status.MULTIPLE:
        raise ValueError("The puzzle is ambiguous: it has more than one solution.")


def _bit(digit: int) -> int:
    return 1 << (digit - 1)


def _digits(candidates: int) -> Iterator[int]:
    while candidates:
        bit = candidates & -candidates
        yield bit.bit_length()
        candidates ^= bit


def _positions(grid: _Grid, line: Sequence[int], digit: int) -> list[int]:
    return [at for at, cell in enumerate(line) if grid.candidates[cell] & _bit(digit)]


def _others(cells: Iterable[int], exclude: Iterable[int]) -> list[int]:
    excluded = set(exclude)
    return [cell for cell in cells if cell not in excluded]


def _common_peers(first: int, second: int) -> list[int]:
    return [cell for cell in _PEERS[first] if cell in _PEERS[second]]


def _one_of(first: int, second: int, digit: int) -> str:
    """Say what follows when at least one of two cells must have a digit."""
    return (
        f"{_names((first, second), 'or')} is {digit}, so no cell that shares a row, "
        f"column or box with each of them can be {digit}"
    )


def _rule_out(eliminations: Iterable[tuple[int, int]]) -> str:
    """Describe eliminations by digit, such as `rule out 3 at R1C5, and 7 at R1C5 and R1C8`."""
    cells: dict[int, list[int]] = {}
    for cell, digit in sorted(eliminations, key=lambda pair: (pair[1], pair[0])):
        cells.setdefault(digit, []).append(cell)
    parts = [f"{digit} at {_names(where)}" for digit, where in cells.items()]
    if len(parts) > 1:
        parts[-1] = f"and {parts[-1]}"
    return f"rule out {', '.join(parts)}"


def _names(cells: Iterable[int], word: str = "and") -> str:
    return _join([cell_name(cell) for cell in cells], word)


def _join(items: Iterable[object], word: str = "and") -> str:
    """Join two or more items as in `1, 2 and 3`, or return a single one alone."""
    *rest, last = map(str, items)
    return f"{', '.join(rest)} {word} {last}" if rest else last


def _a(digit: int) -> str:
    return f"an {digit}" if digit == 8 else f"a {digit}"
