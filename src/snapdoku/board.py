"""The Sudoku board: parsing, validation and plain-text formatting."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

_BLANKS = "0._*"
_DECORATION = "|-+┌┬┐├┼┤└┴┘─│"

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
    """81 digits, left to right and top to bottom, with 0 for a blank."""

    cells: tuple[int, ...]

    def __post_init__(self) -> None:
        if len(self.cells) != 81:
            raise BoardError(f"A board needs 81 cells, but this has {len(self.cells)}.")
        for cell, digit in enumerate(self.cells):
            if digit not in range(10):
                raise BoardError(f"{cell_name(cell)} must be from 0 to 9, not {digit!r}.")

    @classmethod
    def parse(cls, text: str) -> Board:
        """Read 81 characters, nine lines, or rows separated into cells by commas or tabs.

        `0`, `.`, `_`, `*` and empty fields are blank. Ignore other whitespace and the
        borders of both ASCII and box-drawing grids.
        """
        cells: list[int] = []
        for number, line in enumerate(text.splitlines(), start=1):
            if "," in line:
                cells += _parse_fields(line, number, ",")
            elif "\t" in line:
                cells += _parse_fields(line, number, "\t")
            else:
                cells += _parse_plain(line, number)
        if len(cells) != 81:
            raise BoardError(f"Expected 81 cells, but found {len(cells)}.")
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


def _parse_plain(text: str, line: int, start: int = 1) -> list[int]:
    return [
        _digit(char, line, column)
        for column, char in enumerate(text, start=start)
        if not char.isspace() and char not in _DECORATION
    ]


def _parse_fields(text: str, line: int, separator: str) -> list[int]:
    fields = text.split(separator)
    if not fields[-1].strip() and len(fields) in (10, 82):
        fields.pop()  # a trailing separator, not a blank cell
    if separator == "\t" and len(fields) not in (9, 81):
        # Tabs can also indent a plain grid or separate groups of digits.
        if not text.strip() or any(len(field.strip()) > 1 for field in fields):
            return _parse_plain(text, line)
        raise BoardError(f"Expected 9 tab-separated cells at line {line}, but found {len(fields)}.")
    cells: list[int] = []
    column = 1
    for field in fields:
        cells += _parse_plain(field, line, column) or [0]
        column += len(field) + 1
    return cells


def _digit(char: str, line: int, column: int) -> int:
    if char in _BLANKS:
        return 0
    if char in "123456789":
        return int(char)
    raise BoardError(f"Unexpected {char!r} at line {line}, column {column}.")
