"""Tests for `scan_and_solve` and `draw_solution`. They need the `vision` extra."""

from __future__ import annotations

import io
import json
import random
from collections.abc import Sequence
from functools import cache
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")
Image = pytest.importorskip("PIL.Image")
ImageOps = pytest.importorskip("PIL.ImageOps")
features = pytest.importorskip("PIL.features")

from snapdoku import cli  # noqa: E402
from snapdoku.board import Board  # noqa: E402
from snapdoku.solver import SolveResult, Status, solve  # noqa: E402
from snapdoku.vision import (  # noqa: E402
    CellRead,
    Scan,
    ScanResult,
    _draw,
    _grid,
    _repair,
    draw_solution,
    scan,
    scan_and_solve,
)

DATA = Path(__file__).parent / "data/vision/boards"
BOARDS = json.loads((DATA / "labels.json").read_text(encoding="utf-8"))

EASY = "530070000600195000098000060800060003400803001700020006060000280000419005000080079"
# If the 4 in R1C1 is read as an 8, it clashes with the 8 beside it. Changing either of them to a 4
# gives a puzzle with one solution, so nothing shows which was misread.
TWO_WAYS = "480003000206000003000900080000508140001200506002000900018470000900300210000000000"


def digits(line: str) -> tuple[int, ...]:
    return tuple(int(character) for character in line)


def read_as(digit: int, confidence: float, next_best: Sequence[int] = ()) -> CellRead:
    """A cell read as `digit`, with `next_best` as the most likely alternatives."""
    others = [n for n in range(10) if n != digit and n not in next_best]
    order = [*next_best, *others]
    share = (1 - confidence) / 45
    chances = [(n, share * (9 - place)) for place, n in enumerate(order)]
    return CellRead(digit, confidence, tuple(chances), 0.1)


def make_scan(line: str, changes: dict[int, CellRead] | None = None) -> Scan:
    """A scan that read every digit of the line correctly, apart from the changes."""
    reads = [read_as(n, 0.999) if n else CellRead(0, 1.0, (), 0.0) for n in digits(line)]
    for cell, read in (changes or {}).items():
        reads[cell] = read
    board = Board(tuple(read.digit for read in reads))
    return Scan(board, tuple(reads), ((0, 0), (90, 0), (90, 90), (0, 90)))


def answer(line: str) -> tuple[Board, ...]:
    result = solve(Board.parse(line))
    assert result.status == Status.UNIQUE
    return result.solutions


# Repairs


def test_a_correct_read_is_left_alone() -> None:
    result = _repair.check(make_scan(EASY))
    assert result.result.solutions == answer(EASY)
    assert result.corrections == ()
    assert result.doubtful == ()


def test_doubtful_cells_are_listed_with_the_answer() -> None:
    changes = {0: read_as(5, 0.89), 1: read_as(3, 0.90), 80: read_as(9, 0.4), 2: read_as(0, 0.6)}
    result = _repair.check(make_scan(EASY, changes))
    assert result.result.solutions == answer(EASY)
    assert (result.corrections, result.doubtful) == ((), (0, 2, 80))


def test_one_wrong_digit_is_corrected_and_reported() -> None:
    read = make_scan(EASY, {0: read_as(8, 0.55, [5]), 1: read_as(3, 0.7)})
    result = _repair.check(read)
    assert result.result.status == Status.UNIQUE
    assert result.result.solutions == answer(EASY)
    assert result.corrections == ((0, 8, 5),)
    assert result.doubtful == (1,), "the corrected cell is reported once, as corrected"
    assert result.scan is read, "the scan keeps what was read"


def test_a_clear_digit_is_never_corrected() -> None:
    # A misprint, or a slip by whoever filled it in. Changing another digit would solve it too.
    wrong = "8" + EASY[1:]
    read = make_scan(wrong, {0: read_as(8, 0.90, [5]), 1: read_as(3, 0.95, [4])})
    result = _repair.check(read)
    assert result.result.status == Status.INVALID
    assert (result.corrections, result.doubtful) == ((), ())


def test_a_mark_read_as_a_digit_is_cleared() -> None:
    result = _repair.check(make_scan(EASY, {2: read_as(7, 0.5, [0, 1, 2])}))
    assert result.result.solutions == answer(EASY)
    assert result.corrections == ((2, 7, 0),)


def test_two_wrong_digits_are_corrected_and_reported() -> None:
    changes = {0: read_as(8, 0.55, [5]), 80: read_as(7, 0.6, [1, 9])}
    result = _repair.check(make_scan(EASY, changes))
    assert result.result.solutions == answer(EASY)
    assert result.corrections == ((0, 8, 5), (80, 7, 9))


def test_a_missing_digit_is_reported_and_not_guessed() -> None:
    clue = next(
        cell
        for cell, digit in enumerate(digits(TWO_WAYS))
        if digit and solve(Board.parse(without(TWO_WAYS, cell))).status == Status.MULTIPLE
    )
    missed = CellRead(0, 0.7, ((digits(TWO_WAYS)[clue], 0.2),), 0.05)
    result = _repair.check(make_scan(TWO_WAYS, {clue: missed}))
    assert result.result.status == Status.MULTIPLE
    assert (result.corrections, result.doubtful) == ((), (clue,))


def without(line: str, cell: int) -> str:
    return line[:cell] + "0" + line[cell + 1 :]


def test_an_ambiguous_repair_is_refused() -> None:
    changes = {0: read_as(8, 0.6, [4]), 1: read_as(8, 0.6, [4])}
    result = _repair.check(make_scan(TWO_WAYS, changes))
    assert result.result.status == Status.INVALID
    assert result.result.solutions == ()
    assert (result.corrections, result.doubtful) == ((), (0, 1))
    # With only one of the two in play, the same misread can be put right.
    changes[1] = read_as(8, 0.99, [6, 9])
    assert _repair.check(make_scan(TWO_WAYS, changes)).corrections == ((0, 8, 4),)


def test_a_repair_is_refused_when_there_are_too_many_to_try() -> None:
    boards = []

    def solver(board: Board) -> SolveResult:
        boards.append(board)
        unique = len(boards) == 60  # found early among the pairs, but the rest remain untried
        status = Status.UNIQUE if unique else Status.UNSOLVABLE
        return SolveResult(status, (board,) if unique else (), 1)

    diagonal = "".join(str(n % 9 + 1) + "0" * 9 for n in range(9))[:81]
    read = make_scan(diagonal, {n * 10: read_as(n + 1, 0.5) for n in range(9)})
    result = _repair.check(read, solver)
    assert len(boards) == 201, "the board as read, then 200 tries"
    assert result.result.status == Status.UNSOLVABLE
    assert result.corrections == ()


@pytest.mark.parametrize("wrong", [1, 2])
@pytest.mark.parametrize("known", [True, False], ids=["true digit likely", "true digit unlikely"])
@pytest.mark.parametrize("tries", [12, pytest.param(200, marks=pytest.mark.slow)])
def test_no_change_is_silent(wrong: int, known: bool, tries: int) -> None:
    rng = random.Random(f"{wrong}{known}")
    corrected = 0
    for _ in range(tries):
        clues = [cell for cell, digit in enumerate(digits(TWO_WAYS)) if digit]
        changes = {}
        for cell in rng.sample(clues, wrong):
            true = digits(TWO_WAYS)[cell]
            read = rng.choice([digit for digit in range(1, 10) if digit != true])
            others = [digit for digit in range(1, 10) if digit not in (read, true)]
            likely = [true] if known else rng.sample(others, 2)
            changes[cell] = read_as(read, rng.uniform(0.3, 0.89), likely)
        read_scan = make_scan(TWO_WAYS, changes)
        result = _repair.check(read_scan)
        # Applying the corrections to what was read must account for the whole result.
        board = list(read_scan.board.cells)
        for cell, before, after in result.corrections:
            assert board[cell] == before != after
            board[cell] = after
        assert result.result == solve(Board(tuple(board)))
        assert len(result.corrections) <= 2
        corrected += result.result.solutions == answer(TWO_WAYS) and bool(result.corrections)
    assert not known or corrected >= tries / 2


# Whole images


@cache
def solved(name: str) -> tuple[Image.Image, ScanResult]:
    with Image.open(DATA / name) as image:
        image.load()
    return image, scan_and_solve(image)


@pytest.mark.parametrize("name", BOARDS)
def test_the_answer_is_drawn_where_the_blanks_were(name: str) -> None:
    image, result = solved(name)
    truth = answer(BOARDS[name]["cells"])
    assert result.result.solutions == truth
    assert result.corrections == ()

    before = image.tobytes()
    drawn = draw_solution(image, result)
    assert image.tobytes() == before
    assert drawn.size == image.size

    changed = np.abs(np.subtract(drawn.convert("RGB"), image.convert("RGB"), dtype=int)).max(axis=2)
    for cell, digit in enumerate(digits(BOARDS[name]["cells"])):
        middle = changed[cell_window(BOARDS[name]["corners"], cell)]
        assert (middle.max() == 0) if digit else ((middle > 60).mean() > 0.03), cell
    # The reader has never seen the font used, so if it can read the answer, so can a person.
    # Cells with pencil marks under the answer are not a fair test.
    if name != "pencil.png":
        reread = scan(drawn).board.cells
        assert sum(a != b for a, b in zip(reread, truth[0].cells, strict=True)) <= 1


def cell_window(corners: Sequence[Sequence[float]], cell: int) -> tuple[slice, slice]:
    """Return the middle of a cell. Curved grids are close enough to flat for this."""
    top_left, top_right, bottom_right, bottom_left = np.array(corners)
    u, v = (cell % 9 + 0.5) / 9, (cell // 9 + 0.5) / 9
    x, y = (top_left * (1 - u) + top_right * u) * (1 - v) + (
        bottom_left * (1 - u) + bottom_right * u
    ) * v
    reach = np.linalg.norm(top_right - top_left) / 9 * 0.3
    return (
        slice(int(y - reach), int(y + reach) + 1),
        slice(int(x - reach), int(x + reach) + 1),
    )


def test_corrected_cells_are_outlined_and_not_drawn_over() -> None:
    image, result = solved("light.png")
    cells = result.scan.board.cells
    cell = next(n for n, digit in enumerate(cells) if digit)
    misread = [*cells]
    misread[cell] = cells[cell] % 9 + 1
    pretend = Scan(Board(tuple(misread)), result.scan.reads, result.scan.corners)
    corrected = ScanResult(pretend, result.result, ((cell, misread[cell], cells[cell]),), ())
    plain, marked = (np.asarray(draw_solution(image, r)).astype(int) for r in (result, corrected))
    changed = np.abs(marked - plain).max(axis=2) > 0
    corners = BOARDS["light.png"]["corners"]
    assert not changed[cell_window(corners, cell)].any(), "the digit can still be seen"
    assert changed.any()
    for other in range(81):
        assert other == cell or not changed[cell_window(corners, other)].any()


# The kind of number in each deep mode, and its value for white.
DEEP = {"I;16": ("<u2", 65535), "I;16B": (">u2", 65535), "I": ("i4", 65535), "F": ("f4", 1)}


def deepen(image: Image.Image, mode: str) -> Image.Image:
    kind, white = DEEP[mode]
    deep = Image.fromarray((np.asarray(image.convert("L")) * (white / 255)).astype(kind))
    assert deep.mode == mode
    return deep


@pytest.mark.parametrize("mode", ["RGBA", "L", "P", "LA", "CMYK", *DEEP])
def test_draws_in_colour_on_any_kind_of_image(mode: str) -> None:
    image, result = solved("light.png")
    if mode in DEEP:
        given = deepen(image, mode)
    else:
        given = image.convert("L" if mode == "LA" else mode).convert(mode)
    drawn = draw_solution(given, result)
    assert drawn.mode == ("RGBA" if mode in ("RGBA", "LA") else "RGB")
    pixels = np.asarray(drawn.convert("RGB")).astype(int)
    assert (pixels[:, :, 2] - pixels[:, :, 0] > 100).sum() > 500, "the answer is blue"
    # The paper and the printed digits keep their brightness.
    shades = pixels.mean(axis=2)
    expected = np.asarray(image.convert("L")).astype(int)
    for cell, digit in enumerate(digits(BOARDS["light.png"]["cells"])):
        if digit:
            window = cell_window(BOARDS["light.png"]["corners"], cell)
            assert abs(shades[window].min() - expected[window].min()) < 20, cell
            assert abs(shades[window].max() - expected[window].max()) < 20, cell


@pytest.mark.parametrize("mode", DEEP)
@pytest.mark.parametrize("name", ["light.png", "dark.png", "lighting.jpg"])
def test_a_deep_image_is_drawn_like_its_8_bit_version(name: str, mode: str) -> None:
    image, result = solved(name)
    drawn = draw_solution(deepen(image, mode), result)
    expected = draw_solution(image.convert("L"), result)
    assert drawn.mode == expected.mode == "RGB"
    assert np.abs(np.subtract(drawn, expected, dtype=int)).max() <= 1


def test_drawing_keeps_the_transparent_colour_of_a_16_bit_image() -> None:
    image, result = solved("light.png")
    deep = deepen(image, "I;16")
    opaque = np.asarray(draw_solution(deep, result))
    deep.info["transparency"] = 65535
    drawn = draw_solution(deep, result)
    assert drawn.mode == "RGBA"
    pixels = np.asarray(drawn)
    assert np.array_equal(pixels[:, :, :3], opaque)
    untouched = (opaque == np.asarray(image.convert("L"))[:, :, None]).all(axis=2)
    paper = np.asarray(deep) == 65535
    assert (pixels[untouched & paper, 3] == 0).all()
    assert (pixels[~paper, 3] == 255).all()


def test_drawing_turns_a_sideways_photo_upright() -> None:
    image, result = solved("curved.jpg")
    sideways = image.transpose(Image.Transpose.ROTATE_90)
    sideways.getexif()[0x0112] = 6  # "rotate 90 degrees clockwise to show"
    drawn = draw_solution(sideways, scan_and_solve(sideways))
    assert drawn.size == image.size
    assert drawn.tobytes() == draw_solution(image, result).tobytes()


@pytest.mark.parametrize("turn", ["ROTATE_90", "ROTATE_180", "ROTATE_270"])
@pytest.mark.parametrize("name", ["light.png", "dark.png", "perspective.jpg", "curved.jpg"])
def test_the_answer_is_drawn_the_same_way_up_as_the_puzzle(name: str, turn: str) -> None:
    image, _ = solved(name)
    turned = image.transpose(Image.Transpose[turn])
    result = scan_and_solve(turned)
    drawn = draw_solution(turned, result)
    assert drawn.size == turned.size, "the picture itself is left as it was"
    back = {"ROTATE_90": "ROTATE_270", "ROTATE_270": "ROTATE_90"}.get(turn, turn)
    upright = drawn.transpose(Image.Transpose[back])
    changed = np.abs(np.subtract(upright.convert("RGB"), image.convert("RGB"), dtype=int))
    for cell, digit in enumerate(digits(BOARDS[name]["cells"])):
        middle = changed.max(axis=2)[cell_window(BOARDS[name]["corners"], cell)]
        assert (middle.max() == 0) if digit else ((middle > 60).mean() > 0.03), cell
    reread = scan(upright)
    truth = answer(BOARDS[name]["cells"])[0]
    assert reread.turned == 0
    assert sum(a != b for a, b in zip(reread.board.cells, truth.cells, strict=True)) <= 1


@pytest.mark.parametrize("orientation", range(1, 9))
@pytest.mark.parametrize("mode", ["RGB", "LA", "I;16"])
def test_drawing_turns_every_part_of_the_picture(mode: str, orientation: int) -> None:
    image, _ = solved("light.png")
    given = deepen(image, mode) if mode in DEEP else image.convert(mode)
    given.getexif()[0x0112] = orientation
    upright = ImageOps.exif_transpose(given)
    if mode in DEEP:
        upright = _grid.to_8bit(upright)
    drawn = _draw._copy(given)
    assert drawn.mode == ("RGBA" if mode == "LA" else "RGB")
    assert np.array_equal(drawn, upright.convert(drawn.mode))


def test_the_drawn_picture_has_no_metadata() -> None:
    image, result = solved("light.png")
    given = image.copy()
    given.info["comment"] = "private"
    assert draw_solution(given, result).info == {}


def make_profile(colours: bytes = b"RGB ") -> bytes:
    """Return the start of a colour profile, which is the part that is checked."""
    profile = bytearray(200)
    profile[:4] = len(profile).to_bytes(4, "big")
    profile[16:20] = colours
    profile[36:40] = b"acsp"
    return bytes(profile)


def copied_info(mode: str, orientation: int = 1, **info: object) -> dict[str, object]:
    image = Image.new(mode, (60, 40))
    image.info.update(info)
    image.getexif()[0x0112] = orientation
    return _draw._copy(image).info


def test_the_drawn_picture_keeps_its_profile_and_resolution() -> None:
    image, result = solved("light.png")
    given = image.convert("RGB")
    exif = Image.Exif()
    exif[0x010E] = "private"  # the description
    kept = {"icc_profile": make_profile(), "dpi": (144, 72)}
    given.info = {**kept, "exif": exif.tobytes(), "xmp": b"<x/>", "comment": "private"}
    assert draw_solution(given, result).info == kept


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "P", "L", "LA", "1", "CMYK", "I;16", "F"])
def test_a_profile_is_kept_only_for_a_picture_in_rgb(mode: str) -> None:
    kept = {"icc_profile": make_profile()} if mode in ("RGB", "RGBA", "P") else {}
    assert copied_info(mode, icc_profile=make_profile()) == kept


@pytest.mark.parametrize(
    "profile",
    [
        None,
        b"",
        "text",
        b"x" * 200,
        make_profile()[:-1],
        make_profile()[:20],
        make_profile(b"GRAY"),
        make_profile(b"CMYK"),
    ],
)
def test_a_profile_that_does_not_fit_or_is_damaged_is_dropped(profile: object) -> None:
    assert copied_info("RGB", icc_profile=profile) == {}


def test_what_follows_a_profile_is_dropped() -> None:
    assert copied_info("RGB", icc_profile=make_profile() + b"private") == {
        "icc_profile": make_profile()
    }


@pytest.mark.parametrize("orientation", range(1, 9))
def test_the_resolution_is_turned_with_the_picture(orientation: int) -> None:
    expected = (72, 144) if orientation >= 5 else (144, 72)
    assert copied_info("RGB", orientation, dpi=(144, 72)) == {"dpi": expected}


@pytest.mark.parametrize("orientation", [1, 3, 6, 8])
def test_the_resolution_of_a_tiff_is_turned_with_the_picture(orientation: int) -> None:
    file = io.BytesIO()
    tags = {0x0112: orientation}
    Image.new("RGB", (60, 40)).save(file, "TIFF", dpi=(144, 72), tiffinfo=tags)
    drawn = _draw._copy(Image.open(file))
    sideways = orientation >= 5
    assert drawn.size == ((40, 60) if sideways else (60, 40))
    assert drawn.info == {"dpi": (72, 144) if sideways else (144, 72)}


@pytest.mark.parametrize(
    "dpi", [(0, 0), (1, 1), (-72, 72), (float("nan"), 72), (72, float("inf")), 72, ("a", "b")]
)
def test_a_resolution_that_makes_no_sense_is_dropped(dpi: object) -> None:
    assert copied_info("RGB", dpi=dpi) == {}


def test_drawing_needs_a_single_answer() -> None:
    read = make_scan("0" * 81)
    with pytest.raises(ValueError, match="no single answer"):
        draw_solution(Image.new("RGB", (100, 100)), _repair.check(read))


# The command line


@pytest.mark.parametrize("kind", ["png", "jpg", "tif", "webp", "avif"])
def test_a_saved_drawing_keeps_its_profile_and_resolution(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    if kind in ("webp", "avif") and not features.check(kind):
        pytest.skip(f"this Pillow has no {kind}")
    source, output = tmp_path / "source.png", tmp_path / f"answer.{kind}"
    exif = Image.Exif()
    exif[0x010E] = "private"  # the description
    image = solved("light.png")[0].convert("RGB")
    image.save(source, icc_profile=make_profile(), dpi=(144, 72), exif=exif)
    assert cli.main(["solve", str(source), "-o", str(output)]) == 0
    assert b"private" not in output.read_bytes()
    with Image.open(output) as drawn:
        assert drawn.info["icc_profile"] == make_profile()
        if kind not in ("webp", "avif"):  # these have no place for it
            assert drawn.info["dpi"] == pytest.approx((144, 72), abs=0.1)
        assert 0x010E not in drawn.getexif()


def test_the_solve_command_reads_and_draws(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "answer.png"
    name = "perspective.jpg"
    assert cli.main(["solve", str(DATA / name), "--json", "-o", str(output)]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["read"] == shown["puzzle"] == BOARDS[name]["cells"]
    assert shown["solution"] == answer(BOARDS[name]["cells"])[0].to_line()
    assert shown["corrections"] == []
    with Image.open(output) as drawn, Image.open(DATA / name) as image:
        assert drawn.size == image.size
