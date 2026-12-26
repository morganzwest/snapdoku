import json
from pathlib import Path

import pytest

from snapdoku import bench

LINES = bench.CORPUS.read_text(encoding="utf-8").splitlines()


@pytest.fixture
def small(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Shorten the run, and keep it away from the real results. Returns the results path."""
    corpus = tmp_path / "corpus.txt"
    corpus.write_text("\n".join(LINES[:5]), encoding="utf-8")
    monkeypatch.setattr(bench, "CORPUS", corpus)
    monkeypatch.setattr(bench, "RESULTS", tmp_path / "results.json")
    monkeypatch.setattr(bench, "NAMED_RUNS", 2)
    monkeypatch.setattr(bench, "CORPUS_RUNS", 2)
    monkeypatch.setattr(bench, "GENERATE_RUNS", 2)
    return tmp_path / "results.json"


def no_ceilings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Leave timing out of the outcome, since a test machine can be any speed."""
    monkeypatch.setattr(bench, "CEILINGS_MS", {})
    monkeypatch.setattr(bench, "CORPUS_CEILINGS_MS", {})
    monkeypatch.setattr(bench, "GENERATE_CEILING_MS", float("inf"))


@pytest.mark.parametrize("argv", [["--nodes-only"], ["--check", "--nodes-only"]])
def test_node_check_passes_and_saves_nothing(
    argv: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(bench, "RESULTS", tmp_path / "results.json")
    assert bench.main(argv) == 0
    assert not bench.RESULTS.exists()


def test_missed_node_target_fails(
    small: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    no_ceilings(monkeypatch)
    monkeypatch.setitem(bench.NODE_TARGETS, ("hardest", 2), 10)
    assert bench.main(["--nodes-only"]) == 1
    assert "hardest, proving uniqueness: 265 nodes" in capsys.readouterr().err
    assert bench.main(["--check"]) == 1
    assert bench.main([]) == 0


def test_missed_ceiling_fails_only_when_checking(
    small: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    no_ceilings(monkeypatch)
    assert bench.main(["--check"]) == 0
    monkeypatch.setattr(bench, "CORPUS_CEILINGS_MS", {"p95": 0.000001})
    assert bench.main(["--check"]) == 1
    assert "corpus p95" in capsys.readouterr().err
    assert bench.main([]) == 0


def test_ambiguous_corpus_puzzle_fails(small: Path) -> None:
    bench.CORPUS.write_text("0" * 81, encoding="utf-8")
    assert bench.main(["--nodes-only"]) == 1


def test_results_describe_the_run(small: Path) -> None:
    assert bench.main([]) == 0
    engine = json.loads(small.read_text(encoding="utf-8"))["engine"]
    assert {"date", "python", "cpu", "system", "commit"} <= engine.keys()
    assert engine["python"] and engine["cpu"]
    assert {(row["puzzle"], row["limit"]) for row in engine["named"]} == set(bench.NODE_TARGETS)
    for row in engine["named"]:
        assert row["runs"] == 2
        assert 0 < row["min_ms"] <= row["median_ms"] <= row["max_ms"]
    assert engine["corpus"]["puzzles"] == 5


@pytest.mark.parametrize(
    ("content", "message"),
    [(None, "pip install -e"), ("", "is empty"), ("12x", "is damaged")],
)
def test_unusable_corpus_gives_a_clear_message(
    content: str | None, message: str, small: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    if content is None:
        bench.CORPUS.unlink()
    else:
        bench.CORPUS.write_text(content, encoding="utf-8")
    assert bench.main(["--check"]) == 2
    assert message in capsys.readouterr().err
    assert not small.exists()
