import subprocess
import sys


def test_importing_the_core_loads_no_third_party_packages() -> None:
    code = (
        "import sys, snapdoku, snapdoku.cli, snapdoku.vision; "
        "print([m for m in ('numpy', 'PIL', 'cv2') if m in sys.modules])"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"
