"""Draw docs/scan.png: two test images, before and after `snapdoku solve IMAGE -o OUT`.

Run with the vision extra installed: python scripts/make_scan_image.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from snapdoku.vision import IMAGE_FORMATS, draw_solution, scan_and_solve

ROOT = Path(__file__).parents[1]
BOARDS = ROOT / "tests" / "data" / "vision" / "boards"  # rendered by training/fixtures.py
OUTPUT = ROOT / "docs" / "scan.png"

HEIGHT = 460
GAP = 16
ARROW = 56
GREY = (128, 134, 142)  # readable on GitHub's light and dark pages


def main() -> None:
    parts: list[Image.Image] = []
    for name in ("dark.png", "perspective.jpg"):
        image = Image.open(BOARDS / name, formats=IMAGE_FORMATS).convert("RGB")
        result = scan_and_solve(image)
        for shown in (image, draw_solution(image, result)):
            # The grid takes up the middle, so trim the empty edges.
            left, top, right, bottom = crop_box(result.scan.corners, image.size)
            part = shown.crop((left, top, right, bottom))
            width = round(part.width * HEIGHT / part.height)
            parts.append(part.resize((width, HEIGHT), Image.Resampling.LANCZOS))

    width = sum(part.width for part in parts) + 2 * ARROW + 3 * GAP
    sheet = Image.new("RGBA", (width, HEIGHT), (0, 0, 0, 0))
    pen = ImageDraw.Draw(sheet)
    x = 0
    for number, part in enumerate(parts):
        sheet.paste(part, (x, 0))
        x += part.width
        if number % 2 == 0:
            middle = HEIGHT // 2
            pen.line((x + 12, middle, x + ARROW - 18, middle), GREY, 5)
            tip = x + ARROW - 10
            pen.polygon([(tip, middle), (tip - 14, middle - 11), (tip - 14, middle + 11)], GREY)
            x += ARROW
        else:
            x += 3 * GAP
    sheet.save(OUTPUT, optimize=True)
    print(f"{OUTPUT}: {sheet.size}, {OUTPUT.stat().st_size / 1024:.0f} KB")


def crop_box(
    corners: tuple[tuple[float, float], ...], size: tuple[int, int]
) -> tuple[int, int, int, int]:
    xs, ys = [x for x, _ in corners], [y for _, y in corners]
    pad = 0.02 * (max(ys) - min(ys))
    return (
        max(0, round(min(xs) - pad)),
        max(0, round(min(ys) - pad)),
        min(size[0], round(max(xs) + pad)),
        min(size[1], round(max(ys) + pad)),
    )


if __name__ == "__main__":
    main()
