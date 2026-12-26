"""Download the fonts used for rendering, at the exact versions in `fonts.json`.

    python training/fonts.py

Every file comes from one commit of https://github.com/google/fonts and is checked against its
SHA-256. `fonts.json` also records each family's licence, copyright line and split. Families that
share digit shapes, such as Lato and Carlito, are kept in the same split.
"""

from __future__ import annotations

import hashlib
import json
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
FOLDER = HERE / "fonts"
LOCK = json.loads((HERE / "fonts.json").read_text(encoding="utf-8"))


def font_files(split: str) -> list[Path]:
    """List the downloaded font files of one split: `train`, `val` or `test`."""
    names = [
        file["path"]
        for family in LOCK["families"]
        if family["split"] == split
        for file in family["files"]
    ]
    missing = [name for name in names if not (FOLDER / name).exists()]
    if missing:
        raise SystemExit(f"{len(missing)} fonts are missing. Run: python training/fonts.py")
    return [FOLDER / name for name in names]


def fetch(file: dict[str, str]) -> None:
    """Download one file unless a correct copy is already there."""
    path = FOLDER / file["path"]
    if path.exists() and _digest(path.read_bytes()) == file["sha256"]:
        return
    url = LOCK["repository"].replace("github.com", "raw.githubusercontent.com")
    url = f"{url}/{LOCK['commit']}/{urllib.parse.quote(file['path'])}"
    request = urllib.request.Request(url, headers={"User-Agent": "font-fetch/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read()
    if _digest(data) != file["sha256"]:
        raise SystemExit(f"{file['path']} does not match its checksum.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


if __name__ == "__main__":
    wanted = [file for family in LOCK["families"] for file in family["files"]]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(fetch, wanted))
    print(f"{len(wanted)} font files are ready in {FOLDER}")
