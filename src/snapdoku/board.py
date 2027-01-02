"""The Sudoku board: parsing, validation and plain-text formatting."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from operator import index
from typing import SupportsIndex

_BLANKS = "0._*"
_DECORATION = "|-+┌┬┐├┼┤└┴┘─│"
_WRITE_BLANKS = "Write 0 for each blank."
_DIGITS = frozenset(range(10))

_ROWS = tuple(tuple(r * 9 + c for c in range(9)) for r in range(9))
_COLUMNS = tuple(tuple(r * 9 + c for r in range(9)) for c in range(9))
_BOXES = tuple(
    tuple((b // 3 * 3 + i // 3) * 9 + b % 3 * 3 + i % 3 for i in range(9)) for b in range(9)
)


class BoardError(ValueError):
    """The input cannot be read as a 9x9 board."""


@dataclass(frozen=True, slots=True)
class Conflict:
    """The same digit given more than once in a row, column or box."""

    unit: str
    digit: int
    cells: tuple[int, ...]

    def __str__(self) -> str:
        where = ", ".join(cell_name(cell) for cell in self.cells)
        return f"{len(self.cells)} {self.digit}s in {self.unit} ({where})"


@dataclass(frozen=True, slots=True)
class Board:
    """81 digits, left to right and top to bottom, with 0 for a blank.

    Integers of other types, such as NumPy's, are turned into plain `int`.
    """

    cells: tuple[int, ...]

    def __post_init__(self) -> None:
        if len(self.cells) != 81:
            raise BoardError(f"A board needs 81 cells, but this has {len(self.cells)}.")
        try:
            cells = tuple(map(index, self.cells))
            valid = _DIGITS.issuperset(cells)
        except TypeError:
            valid = False
        if not valid:
            cell, digit = next(pair for pair in enumerate(self.cells) if not _is_digit(pair[1]))
            raise BoardError(f"{cell_name(cell)} must be an integer from 0 to 9, not {digit!r}.")
        object.__setattr__(self, "cells", cells)  # the class is frozen

    @classmethod
    def parse(cls, text: str) -> Board:
        """Read 81 characters, nine lines, or rows separated into cells by commas or tabs.

        `0`, `.`, `_`, `*` and empty fields are blank. Ignore other whitespace and the
        borders of both ASCII and box-drawing grids.

        Raises `BoardError` if an empty field could belong to more than one cell.
        """
        lines: list[tuple[int, str, list[int]]] = []
        for number, line in enumerate(text.splitlines(), start=1):
            if "," in line:
                found = _parse_fields(line, number, ",")
            elif "\t" in line:
                found = _parse_fields(line, number, "\t")
            else:
                found = _parse_plain(line, number)
            lines.append((number, line, found))
        filled = [line for line in lines if line[1].strip()]
        if sum(len(found) for _, _, found in filled) == 81:
            lines = filled  # the other lines are the space between boxes
        cells: list[int] = []
        for number, line, found in lines:
            # A short row moves every later digit, so a line with empty fields needs whole rows.
            if len(lines) > 1 and len(found) != sum(char in "123456789" + _BLANKS for char in line):
                if len(found) % 9:
                    raise _wrong_length(number, len(found))
                if len(cells) % 9:
                    raise BoardError(f"Line {number} does not start a new row. {_WRITE_BLANKS}")
            cells += found
        if len(cells) != 81:
            hint = f" {_WRITE_BLANKS}" if len(cells) < 81 else ""
            raise BoardError(f"Expected 81 cells, but found {len(cells)}.{hint}")
        return cls(tuple(cells))

    @classmethod
    def from_rows(cls, rows: Sequence[Sequence[int]]) -> Board:
        """Build a board from nine rows of nine digits."""
        if len(rows) != 9 or any(len(row) != 9 for row in rows):
            raise BoardError("Expected nine rows of nine digits.")
        return cls(tuple(digit for row in rows for digit in row))

    def conflicts(self) -> tuple[Conflict, ...]:
        """Find every digit repeated within a row, column or box."""
        found: list[Conflict] = []
        for kind, units in (("row", _ROWS), ("column", _COLUMNS), ("box", _BOXES)):
            for number, unit in enumerate(units, start=1):
                digits = [self.cells[cell] for cell in unit if self.cells[cell]]
                if len(set(digits)) == len(digits):
                    continue  # nearly always, and every solve comes through here
                for digit in range(1, 10):
                    cells = tuple(cell for cell in unit if self.cells[cell] == digit)
                    if len(cells) > 1:
                        found.append(Conflict(f"{kind} {number}", digit, cells))
        return tuple(found)

    def to_line(self) -> str:
        """Format as 81 digits, with `0` for a blank."""
        return "".join(map(str, self.cells))

    def to_grid(self) -> str:
        """Format as a grid people can read, with `.` for a blank."""
        lines: list[str] = []
        for r, row in enumerate(_ROWS):
            if r in (3, 6):
                lines.append("------+-------+------")
            digits = [str(self.cells[cell] or ".") for cell in row]
            lines.append(" | ".join(" ".join(digits[i : i + 3]) for i in (0, 3, 6)))
        return "\n".join(lines)


def cell_name(cell: int) -> str:
    """Name a cell by row and column, so 33 is `R4C7`."""
    return f"R{cell // 9 + 1}C{cell % 9 + 1}"


def _is_digit(value: SupportsIndex) -> bool:
    try:
        return index(value) in _DIGITS
    except TypeError:
        return False


def _parse_plain(text: str, line: int, start: int = 1) -> list[int]:
    return [
        _digit(char, line, column)
        for column, char in enumerate(text, start=start)
        if not char.isspace() and char not in _DECORATION
    ]


def _parse_fields(text: str, line: int, separator: str) -> list[int]:
    fields: list[list[int]] = []
    column = 1
    for field in text.split(separator):
        # In a spreadsheet, the lines between boxes can have columns of their own.
        if separator == "," or field.strip() in ("", "-") or field.strip(_DECORATION + " "):
            fields.append(_parse_plain(field, line, column))
        column += len(field) + 1
    if len(fields) in (10, 82) and not fields[-1]:
        fields.pop()  # a trailing separator, not a blank cell
    if separator == "\t" and len(fields) not in (9, 81):
        return _join_spaced(fields, line)
    return [digit for field in fields for digit in field or [0]]


def _join_spaced(fields: list[list[int]], line: int) -> list[int]:
    """Join fields where tabs are only spacing, such as an indent or a gap between boxes."""
    cells: list[int] = []
    gaps: set[int] = set()
    empty = 0
    for field in fields:
        if field and cells and empty:
            gaps.add(len(cells) % 9)
        empty = 0 if field else empty + 1
        cells += field
    # One gap on its own could be a blank cell, so there has to be one on each side of box 2.
    if gaps and (len(cells) % 9 or gaps - {0} not in (set(), {3, 6})):
        raise _wrong_length(line, sum(len(field) or 1 for field in fields))
    return cells


def _wrong_length(line: int, found: int) -> BoardError:
    return BoardError(f"Expected 9 cells at line {line}, not {found}. {_WRITE_BLANKS}")


def _digit(char: str, line: int, column: int) -> int:
    if char in _BLANKS:
        return 0
    if char in "123456789":
        return int(char)
    raise BoardError(f"Unexpected {char!r} at line {line}, column {column}.")
