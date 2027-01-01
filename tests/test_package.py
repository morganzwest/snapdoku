import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement


def test_importing_the_core_loads_no_third_party_packages() -> None:
    code = (
        "import sys, snapdoku, snapdoku.cli, snapdoku.vision; "
        "print([m for m in ('numpy', 'PIL', 'cv2') if m in sys.modules])"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"


@pytest.mark.parametrize(
    ("library", "too_old", "lowest"),
    [
        ("pillow", "12.3.0", "13.0.0"),
        # OpenCV 4.10.0.82 was built for NumPy 1 and does not load with NumPy 2.
        ("opencv-python-headless", "4.10.0.82", "4.10.0.84"),
    ],
)
def test_the_lowest_versions_in_the_vision_extra(library: str, too_old: str, lowest: str) -> None:
    pyproject = Path(__file__).parents[1] / "pyproject.toml"
    project = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]
    extra = [Requirement(line) for line in project["optional-dependencies"]["vision"]]
    [found] = [requirement for requirement in extra if requirement.name == library]
    assert not found.specifier.contains(too_old)
    assert found.specifier.contains(lowest)
