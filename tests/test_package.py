import subprocess
import sys
import tomllib
from pathlib import Path

from packaging.requirements import Requirement


def test_importing_the_core_loads_no_third_party_packages() -> None:
    code = (
        "import sys, snapdoku, snapdoku.cli, snapdoku.vision; "
        "print([m for m in ('numpy', 'PIL', 'cv2') if m in sys.modules])"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"


def test_the_vision_extra_needs_pillow_13_or_later() -> None:
    pyproject = Path(__file__).parents[1] / "pyproject.toml"
    project = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]
    extra = [Requirement(line) for line in project["optional-dependencies"]["vision"]]
    [pillow] = [requirement for requirement in extra if requirement.name == "pillow"]
    assert not pillow.specifier.contains("12.3.0")
    assert pillow.specifier.contains("13.0.0")
