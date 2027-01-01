"""Tests for `scan`, using committed images. They need the `vision` extra."""

from __future__ import annotations

import io
import json
import random
import tracemalloc
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")
Image = pytest.importorskip("PIL.Image")
ImageOps = pytest.importorskip("PIL.ImageOps")

from snapdoku.vision import CellRead, GridNotFound, Scan, _cells, _grid, _model, _scan, scan  # noqa: E402

DATA = Path(__file__).parent / "data/vision"
BOARDS = json.loads((DATA / "boards/labels.json").read_text(encoding="utf-8"))


def read(name: str) -> Scan:
    with Image.open(DATA / "boards" / name) as image:
        return scan(image)


@pytest.mark.parametrize("name", BOARDS)
def test_reads_every_cell_of_a_rendered_board(name: str) -> None:
    result = read(name)
    assert result.board.to_line() == BOARDS[name]["cells"]
    side = np.linalg.norm(np.subtract(*BOARDS[name]["corners"][:2]))
    off = np.linalg.norm(np.subtract(result.corners, BOARDS[name]["corners"]), axis=1)
    assert off.max() < 0.25 * side / 9


# How to turn an image clockwise, by how many degrees.
CLOCKWISE = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


@pytest.mark.parametrize("degrees", CLOCKWISE)
@pytest.mark.parametrize("name", BOARDS)
def test_reads_a_board_that_is_sideways_or_upside_down(name: str, degrees: int) -> None:
    with Image.open(DATA / "boards" / name) as image:
        width, height = image.size
        result = scan(image.transpose(CLOCKWISE[degrees]))
    assert result.board.to_line() == BOARDS[name]["cells"]
    assert result.turned == degrees
    x, y = np.transpose(BOARDS[name]["corners"])
    moved = {90: (height - y, x), 180: (width - x, height - y), 270: (y, width - x)}[degrees]
    expected = np.transpose(moved)
    side = np.linalg.norm(expected[1] - expected[0])
    off = np.linalg.norm(result.corners - expected, axis=1)
    assert off.max() < 0.25 * side / 9, "the corners start at the top left of the puzzle"


@pytest.mark.parametrize("name", BOARDS)
def test_an_upright_board_is_read_only_once(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    flats = []

    def cut(flat: np.ndarray) -> list[_cells.Cell]:
        flats.append(flat)
        return _cells.cut_cells(flat)

    monkeypatch.setattr(_scan, "cut_cells", cut)
    assert read(name).turned == 0
    assert len(flats) == 1


def reading(*confidences: float) -> tuple[CellRead, ...]:
    """Digits read with these confidences, in a grid that is blank after them."""
    digits = [CellRead(1, confidence, (), 0.1) for confidence in confidences]
    return (*digits, *[CellRead(0, 1.0, (), 0.0)] * (81 - len(digits)))


def test_a_turn_is_used_only_if_its_digits_are_clearly_surer() -> None:
    poor, fair, good = (reading(*[sure] * 30) for sure in (0.7, 0.9, 0.99))
    assert _scan._pick_turn([poor, poor, good, poor]) == 2
    assert _scan._pick_turn([good, poor, fair, poor]) == 0
    assert _scan._pick_turn([fair, poor, reading(*[0.94] * 30), poor]) == 0, "close to upright"
    assert _scan._pick_turn([poor, good, poor, good]) == 0, "nothing shows which turn is right"
    assert _scan._pick_turn([good] * 4) == 0


def test_digits_that_are_missing_from_a_reading_count_against_it() -> None:
    poor, fair = (reading(*[sure] * 30) for sure in (0.7, 0.9))
    few = reading(*[0.999] * 8)
    assert _scan._pick_turn([fair, few, poor, few]) == 0
    assert _scan._pick_turn([few, fair, few, poor]) == 1
    assert _scan._pick_turn([reading(), fair, reading(), poor]) == 1


def test_a_few_digits_are_too_little_to_turn_a_picture_for() -> None:
    poor, good = (reading(*[sure] * 16) for sure in (0.7, 0.99))
    assert _scan._pick_turn([poor, poor, good, poor]) == 0


def test_scan_describes_each_cell() -> None:
    result = read("pencil.png")
    assert len(result.reads) == 81
    assert result.board.cells == tuple(cell.digit for cell in result.reads)
    for cell in result.reads:
        assert 0 <= cell.confidence <= 1
        assert 0 <= cell.ink <= 1
        chances = [chance for _, chance in cell.alternatives]
        assert chances == sorted(chances, reverse=True)
        if cell.digit:
            assert {cell.digit, *(digit for digit, _ in cell.alternatives)} == set(range(10))
            assert cell.confidence + sum(chances) == pytest.approx(1, abs=1e-4)
            assert cell.ink > 0
    assert any(cell.ink > 0 for cell in result.reads if not cell.digit), "pencil marks are ink"


def test_scan_reports_each_stage_without_changing_the_result() -> None:
    stages: list[str] = []
    with Image.open(DATA / "boards/light.png") as image:
        assert _scan.scan(image, stages.append) == scan(image)
    assert stages == ["find", "cut", "read"]


def test_exif_rotation_is_applied_and_the_image_is_not_changed() -> None:
    with Image.open(DATA / "boards/light.png") as image:
        upright = image.convert("RGB")
    sideways = upright.transpose(Image.Transpose.ROTATE_90)
    exif = Image.Exif()
    exif[0x0112] = 6  # "rotate 90 degrees clockwise to show"
    file = io.BytesIO()
    sideways.save(file, "PNG", exif=exif)
    before = sideways.tobytes()
    with Image.open(file) as image:
        assert scan(image).board.to_line() == BOARDS["light.png"]["cells"]
    assert sideways.tobytes() == before


@pytest.mark.parametrize("mode", ["1", "L", "P", "RGBA", "LA", "CMYK", "I;16", "I;16B", "I", "F"])
def test_accepts_other_image_modes(mode: str) -> None:
    with Image.open(DATA / "boards/light.png") as image:
        if mode.startswith("I"):
            kind = {"I;16": "<u2", "I;16B": ">u2", "I": np.int32}[mode]
            values = np.asarray(image.convert("L")).astype(np.int32) * 257
            image = Image.fromarray(values.astype(kind))
        else:
            image = image.convert("RGB").convert("L" if mode in ("LA", "F") else mode).convert(mode)
    assert image.mode == mode
    assert scan(image).board.to_line() == BOARDS["light.png"]["cells"]


@pytest.mark.parametrize("mode", ["I;16", "I;16B", "I", "F"])
def test_deep_images_become_the_same_8_bit_image(mode: str) -> None:
    grey = np.arange(20, 220, dtype=np.uint8).reshape(10, 20)
    kinds = {"I;16": "<u2", "I;16B": ">u2", "I": np.int32, "F": np.float32}
    for white in (255, 65535) if mode != "F" else (1, 255, 65535):
        image = Image.fromarray((grey * (white / 255)).astype(kinds[mode]))
        assert image.mode == mode
        small = _grid.to_8bit(image)
        assert small.mode == "L"
        assert np.array_equal(np.asarray(small), grey)
        # A part of the image looks the same as it does in the whole.
        part = _grid.to_8bit(image.crop((3, 2, 5, 4)), _grid.find_levels(image))
        assert np.array_equal(np.asarray(part), grey[2:4, 3:5])


def test_deep_images_that_use_little_of_their_range_are_stretched() -> None:
    twelve_bit = Image.fromarray(np.array([[0, 1365, 4095]], np.uint16))
    assert np.asarray(_grid.to_8bit(twelve_bit)).tolist() == [[0, 85, 255]]
    signed = Image.fromarray(np.array([[-100, 0, 100]], np.int32))
    assert np.asarray(_grid.to_8bit(signed)).tolist() == [[0, 128, 255]]


@pytest.mark.parametrize(
    ("value", "kind", "shade"),
    [
        (0, np.uint16, 0),
        (32896, np.uint16, 128),
        (65535, np.uint16, 255),
        (0, np.float32, 0),
        (1, np.float32, 255),
        (100, np.float32, 100),
        (-5, np.int32, 0),
        (100_000, np.int32, 255),
        (np.nan, np.float32, 255),
    ],
)
def test_a_deep_image_of_one_value_keeps_its_brightness(
    value: float, kind: type, shade: int
) -> None:
    image = _grid.to_8bit(Image.fromarray(np.full((2, 3), value, kind)))
    assert np.asarray(image).tolist() == [[shade] * 3] * 2


def test_values_that_are_not_finite_do_not_change_the_rest() -> None:
    with Image.open(DATA / "boards/light.png") as image:
        values = np.asarray(image.convert("L")) / np.float32(255)
    values[0, :3] = np.nan, np.inf, -np.inf
    image = Image.fromarray(values)
    assert np.asarray(_grid.to_8bit(image))[0, :3].tolist() == [255, 255, 0]
    assert scan(image).board.to_line() == BOARDS["light.png"]["cells"]


@pytest.mark.parametrize("colour", [0, 5, 65535])
def test_a_16_bit_image_with_a_transparent_colour_is_read_like_one_without(colour: int) -> None:
    with Image.open(DATA / "boards/light.png") as image:
        deep = Image.fromarray(np.asarray(image.convert("L")).astype(np.uint16) * 257)
    file = io.BytesIO()
    deep.save(file, "PNG", transparency=colour)
    with Image.open(file) as image:
        assert (image.mode, image.info["transparency"]) == ("I;16", colour)
        assert scan(image) == scan(deep)


def test_transparent_paper_is_white() -> None:
    with Image.open(DATA / "boards/light.png") as image:
        grey = np.asarray(image.convert("L"))
    ink = np.zeros((*grey.shape, 4), np.uint8)
    ink[:, :, 3] = 255 - grey
    assert scan(Image.fromarray(ink)).board.to_line() == BOARDS["light.png"]["cells"]


def test_a_large_image_keeps_its_own_corner_coordinates() -> None:
    with Image.open(DATA / "boards/light.png") as image:
        big = image.resize((image.width * 4, image.height * 4))
    result = scan(big)
    assert result.board.to_line() == BOARDS["light.png"]["cells"]
    expected = np.multiply(BOARDS["light.png"]["corners"], 4)
    cell = np.linalg.norm(expected[1] - expected[0]) / 9
    assert np.abs(np.subtract(result.corners, expected)).max() < 0.25 * cell


def in_mode(rgb: Image.Image, kind: str) -> Image.Image:
    """Change the mode of an image. Some kinds hide a dark colour where it is transparent."""
    grey = np.asarray(rgb.convert("L"))
    if kind in ("RGBA", "LA"):
        ink = Image.fromarray(grey).convert(kind)
        ink.putalpha(Image.fromarray(grey // 2))
        return ink
    if kind == "P, transparent":
        image = rgb.quantize(16)
        image.info["transparency"] = bytes(0 if n % 3 == 0 else 255 for n in range(16))
        return image
    if kind == "I;16":
        image = Image.fromarray(grey.astype(np.uint16) * 257)
        image.info["transparency"] = 65535
        return image
    if kind == "F":
        values = grey / np.float32(255)
        values[::97, ::89], values[1::97, ::89] = np.nan, np.inf
        return Image.fromarray(values)
    return rgb.convert(kind)


KINDS = ["RGB", "L", "1", "CMYK", "RGBA", "LA", "P, transparent", "I;16", "F"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("size", [(3200, 2400), (1700, 2311), (5003, 300)])
def test_a_large_image_shrinks_as_if_it_were_made_grey_first(
    size: tuple[int, int], kind: str
) -> None:
    with Image.open(DATA / "boards/light.png") as image:
        given = in_mode(image.convert("RGB").resize(size), kind)
    grey, scale = _grid.load_grey(given)
    assert max(grey.shape) == _grid.MAX_SIDE
    assert scale == _grid.MAX_SIDE / max(size)
    levels = _grid.find_levels(given) if _grid.is_deep(given) else None
    whole = _grid._to_grey(given, levels)
    expected = cv2.resize(whole, grey.shape[::-1], interpolation=cv2.INTER_AREA)
    assert np.abs(np.subtract(grey, expected, dtype=int)).max() <= 1


@pytest.mark.parametrize("orientation", range(1, 9))
def test_a_large_image_is_turned_upright(orientation: int) -> None:
    with Image.open(DATA / "boards/light.png") as image:
        given = image.convert("RGB").resize((2400, 1800))
    given.getexif()[0x0112] = orientation
    grey, _ = _grid.load_grey(given)
    upright, _ = _grid.load_grey(ImageOps.exif_transpose(given))
    assert np.abs(np.subtract(grey, upright, dtype=int)).max() <= 1


def test_a_large_image_is_read_without_a_full_size_copy() -> None:
    with Image.open(DATA / "boards/light.png") as image:
        big = image.convert("L").resize((5000, 5000))
    tracemalloc.start()  # this counts arrays, but not the memory that Pillow and OpenCV use
    try:
        grey, _ = _grid.load_grey(big)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert grey.shape == (1600, 1600)
    assert peak < 25_000_000


# Images with no grid


def blank() -> np.ndarray:
    return np.full((600, 600), 255, np.uint8)


def noise() -> np.ndarray:
    return np.random.default_rng(0).integers(0, 256, (600, 800), np.uint8)


def gradient() -> np.ndarray:
    return np.tile(np.linspace(0, 255, 700).astype(np.uint8), (500, 1))


def lattice(lines: int) -> np.ndarray:
    """A square divided into `lines` by `lines` cells."""
    image = np.full((720, 720), 255, np.uint8)
    for k in range(lines + 1):
        at = 60 + round(k * 600 / lines)
        image[at : at + 3, 60:663] = image[60:663, at : at + 3] = 0
    return image


def stripes() -> np.ndarray:
    image = np.full((600, 600), 255, np.uint8)
    for k in range(10):
        image[k * 60 : k * 60 + 3] = 0
    return image


def circles() -> np.ndarray:
    y, x = np.mgrid[:600, :600]
    return np.where((np.hypot(x - 300, y - 300) // 25) % 2, 255, 0).astype(np.uint8)


def text() -> np.ndarray:
    from PIL import ImageDraw, ImageFont

    page = Image.new("L", (700, 900), 255)
    draw = ImageDraw.Draw(page)
    rng = random.Random(0)
    for line in range(30):
        words = " ".join("".join(rng.choices("aeimnorst127", k=6)) for _ in range(9))
        draw.text((30, 20 + line * 28), words, fill=0, font=ImageFont.load_default(18))
    return np.asarray(page)


NO_GRID = {
    "blank": blank(),
    "noise": noise(),
    "gradient": gradient(),
    "stripes": stripes(),
    "circles": circles(),
    "text": text(),
    "noughts and crosses": lattice(3),
    "4x4": lattice(4),
    "6x6": lattice(6),
    "chessboard": np.kron(np.indices((8, 8)).sum(axis=0) % 2, np.ones((80, 80))).astype(np.uint8)
    * 255,
    "8x8": lattice(8),
    "10x10": lattice(10),
    "10x10, light on dark": 255 - lattice(10),
    "10x10, blurred": cv2.GaussianBlur(lattice(10), (0, 0), 2),
    "12x12": lattice(12),
    "tiny": np.zeros((8, 8), np.uint8),
    "thin": np.full((2, 900), 128, np.uint8),
}


@pytest.mark.parametrize("gap", [8, 14, 25])
def test_buttons_below_are_not_more_grid(gap: int) -> None:
    image = np.full((900, 720), 255, np.uint8)
    image[:720] = lattice(9)
    for k in range(9):
        left = 60 + round(k * 600 / 9)
        image[662 + gap : 730 + gap, left + 3 : left + 64] = 0
        image[664 + gap : 728 + gap, left + 5 : left + 62] = 255
    _, flat = _grid.locate(image)
    assert _grid.lattice_score(np.pad(flat, _grid.MARGIN, mode="edge")) > 0.95


@pytest.mark.parametrize("name", NO_GRID)
def test_no_grid(name: str) -> None:
    with pytest.raises(GridNotFound):
        scan(Image.fromarray(NO_GRID[name]))


def test_an_empty_grid_is_still_a_grid() -> None:
    assert scan(Image.fromarray(lattice(9))).board.cells == (0,) * 81


def test_grid_not_found_is_a_value_error() -> None:
    assert issubclass(GridNotFound, ValueError)


# The parts


def test_weights_are_small_and_finite() -> None:
    file = Path(_model.__file__).with_name("digits.npz")
    assert file.stat().st_size < 200_000
    weights = _model.load_weights()
    assert sum(value.size for value in weights.values()) == 27_562
    assert all(np.isfinite(value).all() for value in weights.values())


def test_probabilities_add_up_even_for_extreme_input() -> None:
    glyphs = np.stack([np.zeros((28, 28)), np.ones((28, 28)), np.full((28, 28), 1e3)])
    chances = _model.classify(glyphs)
    assert chances.shape == (3, 10)
    assert np.allclose(chances.sum(axis=1), 1)


def test_polarity_does_not_matter() -> None:
    with Image.open(DATA / "boards/light.png") as image:
        grey = np.asarray(image.convert("L"))
    assert scan(Image.fromarray(255 - grey)).board.to_line() == BOARDS["light.png"]["cells"]


def test_a_flat_grid_is_left_flat() -> None:
    grey, _ = _grid.load_grey(Image.fromarray(lattice(9)))
    found = _grid.locate(grey)
    assert found is not None
    assert found[1].shape == (_grid.SIDE, _grid.SIDE)
    assert len(_cells.cut_cells(found[1])) == 81
