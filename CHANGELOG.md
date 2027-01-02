# Changelog

## Unreleased

### Fixed

- `Board` and `Board.from_rows` now take whole numbers of any integer type, such as the digits of a
  NumPy array, and turn them into plain `int`. Before, `solve` crashed on such a board. Values of
  other types, such as `5.0`, now raise `BoardError`, which names the cell. Before, they were
  accepted if they were equal to a digit.

## 1.2.0 (2027-01-02)

### Added

- Pictures that are sideways or upside down are now read, even without an orientation tag. If the
  digits have no single answer and some are doubtful, the grid is read the other ways up too, and one
  of those is used only if its digits are clearly surer. The command line and the browser version say
  when a picture was turned, and the answer is drawn the same way up as the puzzle. In Python,
  `Scan.turned` gives the angle and `Scan.corners` starts at the puzzle's own top left. `--json`
  gives the angle as `turned`.
- `--json` for `snapdoku explain`, `hint`, `rate` and `generate`, as `solve` has already.
- `snapdoku generate --count N` makes several puzzles, and `--line` prints each one as 81 digits on
  a line of its own. `--line` and `--json` cannot be used together.

### Changed

- The `vision` extra now needs Pillow 13.0.0 or later, up from 11.0. This is the version that the
  tests run with. It supports the same versions of Python as before. If another package holds Pillow
  below 13, pip will report a conflict.
- The `vision` extra now needs OpenCV 4.10.0.84 or later, up from 4.10. The only version this rules
  out is 4.10.0.82, which does not load with NumPy 2, so pictures could not be read with it.
- The command line now opens only these kinds of picture: PNG, JPEG (including the MPO files that
  some phone cameras make), GIF, BMP, TIFF, WebP and AVIF. They are listed in
  `snapdoku.vision.IMAGE_FORMATS`. Before, a picture copied on Linux could be of any kind that Pillow
  opens.
- Text is refused if its digits could end up in the wrong squares, and the message says what to do,
  such as writing `0` for each blank. Some text that was accepted before is refused now:
  - rows with empty fields between commas that do not have nine cells each, even if the whole text
    adds up to 81
  - rows with a gap between tabs that could be a blank
  - in `snapdoku enter`, part of a grid that has gaps, dashes or empty lines that could be blanks,
    that runs past the end of its row or of the grid, that has several rows and could also be a block
    starting at the cursor, or that has nine rows but not 81 cells

### Fixed

- A puzzle copied from a spreadsheet keeps its blanks. Rows separated by tabs are read like rows
  separated by commas, and may have an empty row and column, or ones with lines in, between the
  boxes. Before, `snapdoku enter` moved the digits to the left without saying so.
- Grids drawn with box characters, as snapdoku prints them in a terminal, can be read back in.
- In the browser version, **Undo** now changes the picture along with the puzzle. Before, the picture
  stayed when its puzzle was undone, and **Save the solved picture** could write one puzzle's answer
  on a picture of another. Undoing **Clear all**, **New puzzle** or **Paste text** now brings the
  picture back. A new picture that cannot be read no longer takes the place of the one that the
  puzzle on the grid came from.
- In the browser version, **Save the solved picture** now works after **Stop** has been pressed, or
  after the solver has had to be loaded again. Before, it failed every time until the picture was
  added again. If the picture's file can no longer be opened, the page now says so.
- In the browser version, a picture or the example no longer replaces something that was started while
  it was still being downloaded or opened, such as digits typed in the meantime. The page now shows
  that it is busy during that time, with a **Stop** button.
- Solved pictures now keep the brightness of the original when it is 16-bit greyscale or floating
  point. Before, they came out washed out or almost black. A picture of this kind that uses very
  little of its range, such as 12-bit values in a 16-bit file, is still stretched to full contrast,
  and is now saved that way too.
- 16-bit greyscale pictures with a transparent colour, and floating point pictures with values that
  are not finite, can now be read.
- Reading and saving large pictures takes much less memory. For a picture of 25 megapixels, reading
  now adds about 30 MB to what opening it takes, where it used to add 170 MB to 290 MB. Saving the
  answer holds one full-size copy of the picture, the one that is saved.
- Solved pictures now keep the colour profile and the resolution of the original. Before, colours
  were shifted in pictures with a wide range of colour, such as screenshots from a Mac and photos
  from an iPhone. The profile is left out if the original is greyscale or CMYK, or if the profile is
  damaged. Nothing else is copied from the original file, such as where a photo was taken.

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
