"""Run the examples in the README, so that they cannot go out of date."""

import re
import shlex
from pathlib import Path

import pytest

from snapdoku import cli

README = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
# Commands that need no picture, file or terminal.
COMMANDS = re.findall(
    r"^snapdoku ((?:solve|hint|explain) \d{81}|generate .*)$", README, re.MULTILINE
)


@pytest.mark.parametrize("command", COMMANDS, ids=lambda command: command.split()[0])
def test_command(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(shlex.split(command)) == 0
    assert capsys.readouterr().out


def test_every_command_is_covered() -> None:
    assert {command.split()[0] for command in COMMANDS} == {"solve", "hint", "explain", "generate"}


def test_python_example(capsys: pytest.CaptureFixture[str]) -> None:
    (example,) = re.findall(r"^```python\n(.*?)^```", README, re.MULTILINE | re.DOTALL)
    exec(example, {})
    assert capsys.readouterr().out.startswith("unique\n5 3 4 | 6 7 8 | 9 1 2\n")


def test_quoted_explanation_is_real() -> None:
    from snapdoku import explain, generate

    quote = next(line[2:] for line in README.splitlines() if line.startswith("> In box 1"))
    steps = explain(generate(seed=7, difficulty="medium")).steps
    assert quote in [step.reason for step in steps]


def test_linked_files_exist() -> None:
    links = re.findall(r"\]\((?!https?:)([^)#]+)\)", README)
    assert links
    for link in links:
        assert (Path(__file__).parents[1] / link).exists(), link
