# snapdoku

[![Test and publish](https://github.com/morganzwest/snapdoku/actions/workflows/pages.yml/badge.svg)](https://github.com/morganzwest/snapdoku/actions/workflows/pages.yml)
[![MIT licence](https://img.shields.io/badge/licence-MIT-blue)](LICENSE)

Give it a screenshot of a Sudoku and it writes in the answer.

![A Sudoku screenshot and a tilted page, each before and after the answer is drawn on](docs/scan.png)

**[Try it in your browser](https://morganzwest.github.io/snapdoku/)**. There is nothing to install, and your pictures stay on your device.

After a solve, **Show performance** breaks down how long each part took and what the solver had to do.

It is also a command-line tool and a Python library. It solves, explains each step in plain English, rates difficulty and makes new puzzles.

## Install

You need Python 3.11 or later.

```bash
pip install "snapdoku[vision] @ git+https://github.com/morganzwest/snapdoku"
```

Leave out `[vision]` if you don't need to read images. The rest has no dependencies.

## Use it

```bash
snapdoku solve screenshot.png -o solved.png   # read a picture and draw the answer on it
snapdoku solve --clipboard                    # read a picture you have just copied
snapdoku solve puzzle.txt --watch             # watch the solver think
snapdoku enter                                # type a puzzle into a coloured grid
```

Puzzles can also be typed straight in, as 81 digits with `0` or `.` for blanks:

```bash
snapdoku solve 530070000600195000098000060800060003400803001700020006060000280000419005000080079
snapdoku hint 530070000600195000098000060800060003400803001700020006060000280000419005000080079
snapdoku explain 530070000600195000098000060800060003400803001700020006060000280000419005000080079
snapdoku generate --difficulty hard
```

Explanations are written for people:

> In box 1, an 8 can only go in R3C1 or R3C3. Both are in row 3, so no other cell there can be 8: rule out 8 at R3C5, R3C7 and R3C9.

So are the problems it finds, such as `2 5s in row 9 (R9C8, R9C9)`. Run `snapdoku --help` for everything else, or `snapdoku solve --help` for one command. `solve`, `hint`, `explain`, `rate` and `generate` all take `--json` for scripts (and `generate` also takes `--line` and `--count`), alongside the exit codes.

### From Python

```python
from snapdoku import Board, generate, hint, solve

result = solve(
    Board.parse("530070000600195000098000060800060003400803001700020006060000280000419005000080079")
)
print(result.status)  # unique, multiple, unsolvable or invalid
print(result.solutions[0].to_grid())

puzzle = generate(seed=7, difficulty="medium")
print(hint(puzzle).reason)
```

`snapdoku.vision` has `scan_and_solve` and `draw_solution` for images.

## How it works

```mermaid
flowchart LR
    image[Screenshot or photo] --> find[Find the grid] --> flat[Flatten it] --> read[Read 81 cells]
    read --> board[Board]
    text[Text, file or typing] --> board
    board --> solver[Solver] --> answer[Answer]
    solver -. impossible? .-> repair[Look for a misread digit] -.-> board
```

### The solver

![The solver working through a hard puzzle, guessing, hitting dead ends and backing out](docs/solve.gif)

Each cell keeps its remaining options as nine bits in one integer. Placing a digit removes it from every related cell, and anything that becomes forced is filled in at once. Only when nothing is forced does it guess, starting with the cell that has the fewest options, or a digit with only two places left to go. It keeps going until it has either proved the answer is the only one or found a second.

### Reading images

[OpenCV](https://opencv.org/) finds the grid and flattens it, even if the page is tilted or curved. A small neural network then reads the digits. If they don't make a puzzle with one answer and some are in doubt, it tries the grid sideways and upside down too, and tells you if it had to turn the picture. The network has 27,562 weights, takes up 112 KB, and was trained on [Google Fonts](https://github.com/google/fonts) digits drawn with blur, shadows, noise and pencil marks. It runs in plain NumPy, which is why the same code works in the browser.

A misread digit usually makes a puzzle impossible, so the solver doubles as a proofreader. It tries changing one or two of the digits it was least sure of. If exactly one change gives a single answer, snapdoku makes it, outlines the cell and tells you: `Read R5C4 as 7, corrected to blank.` It never changes a digit it read clearly. If those don't add up, it says the puzzle itself may have a mistake.

## How fast is it?

| | Median time | Search steps |
|---|---:|---:|
| An easy puzzle | 0.2 ms | 1 |
| A 17-clue puzzle, the fewest possible | 0.35 ms | 1 |
| A puzzle built to be very hard | 17 ms | 265 |
| 200 mixed puzzles, typical | 0.36 ms | 2 |
| Making a new puzzle | 21 ms | |

Solving times include proving that the answer is the only one. This is plain Python 3.13 on an Intel i7-13700K. The [full results](benchmarks/results.json) are recorded, and CI fails if the solver ever needs more steps.

## How well does it read?

Measured on 2,400 drawn test images in fonts the model never saw in training:

| | Images | Right answer | Refused, not sure | Wrong answer |
|---|---:|---:|---:|---:|
| Clean screenshots | 1,200 | 99.7% | 0.3% | 0 |
| Blurred, noisy or badly compressed | 600 | 99.5% | 0.5% | 0 |
| Drawn to look like photos | 600 | 99.8% | 0.2% | 0 |

The test and training images come from the same drawing code, so expect real screenshots to do a little worse.

**Real photos are experimental.** Only six have been tested. It solved four, correctly refused one that has several solutions, and couldn't find the grid on a jigsaw puzzle.

It can still get things wrong. Now and then a misread digit, or a wrong correction, makes a different puzzle that also has one answer. That is why it always shows you the digits it read. Handwriting isn't supported.

## Develop

```bash
git clone https://github.com/morganzwest/snapdoku
cd snapdoku
python -m venv .venv
.venv/bin/pip install -e ".[dev,vision]"   # on Windows: .venv\Scripts\pip
.venv/bin/pytest
```

| Folder | What's in it |
|---|---|
| [`src/snapdoku`](src/snapdoku) | The package: `solver.py`, `techniques.py`, `generator.py`, `cli.py` and `vision/` |
| [`web`](web) | The browser version, which runs the same Python with [Pyodide](https://pyodide.org/) |
| [`training`](training) | Drawing the training images, training the digit reader and measuring it |
| [`benchmarks`](benchmarks) | 200 test puzzles and the recorded results |

`snapdoku bench` reruns the timings, and `pytest -m slow` runs the longer tests.

## Credits and licence

- **This code** is under the [MIT licence](LICENSE).
- **The six test photos** belong to their photographers, who are listed with their licences in [SOURCES.md](tests/data/vision/photos/SOURCES.md).
