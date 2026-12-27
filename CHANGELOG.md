# Changelog

## 1.1.0 (2026-12-27)

### Added

- **Show performance**, in the browser version. After a solve, it opens a panel with:
  - how long each part took, from finding the grid in a picture to proving that the answer is the
    only one
  - typical, fastest and slowest solving times, measured over many solves
  - what the search did: its steps, its guesses and how many were undone, with a chart of the
    squares filled move by move
  - how the puzzle compares with the benchmark puzzles
  - the techniques a person would need, and how often
  - how sure the reader was of the digits in a picture

  It is hidden until you ask for it, and nothing is measured before then.

## 1.0.0 (2026-12-26)

The first release. It reads a Sudoku from a picture or from text, solves it, checks that the answer
is the only one, explains each step and makes new puzzles. It works in the browser, on the command
line and as a Python library.
