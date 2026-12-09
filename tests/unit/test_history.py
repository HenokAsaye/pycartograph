from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from pycartograph import history


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))


def _graph(tmp_path: Path, name: str) -> Path:
    path = tmp_path / name
    path.write_text("{}", encoding="utf-8")
    return path


def test_record_creates_an_entry(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    graph = _graph(tmp_path, "graph.json")

    entry = history.record(root, graph, node_count=12, edge_count=7)

    assert entry is not None
    assert entry.name == "repo"
    saved = history.load()
    assert len(saved) == 1
    assert saved[0].root == root.resolve()
    assert saved[0].graph == graph.resolve()
    assert saved[0].node_count == 12
    assert saved[0].edge_count == 7


def test_record_updates_the_same_root_in_place(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    graph = _graph(tmp_path, "graph.json")

    history.record(root, graph, node_count=1, edge_count=1)
    history.record(root, graph, node_count=99, edge_count=42)

    saved = history.load()
    assert len(saved) == 1
    assert saved[0].node_count == 99
    assert saved[0].edge_count == 42


def test_most_recent_entry_sorts_first(tmp_path: Path) -> None:
    first = tmp_path / "one"
    second = tmp_path / "two"
    first.mkdir()
    second.mkdir()
    history.record(first, _graph(tmp_path, "one.json"), node_count=1, edge_count=0)
    history.record(second, _graph(tmp_path, "two.json"), node_count=2, edge_count=0)

    assert [entry.name for entry in history.load()] == ["two", "one"]
    recent = history.most_recent()
    assert recent is not None
    assert recent.name == "two"


def test_load_is_empty_when_no_file_exists() -> None:
    assert history.load() == []
    assert history.most_recent() is None


def test_load_is_empty_when_the_file_is_corrupt() -> None:
    path = history.history_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not json {", encoding="utf-8")

    assert history.load() == []


def test_is_stale_when_a_source_file_is_newer_than_the_graph(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    graph = _graph(tmp_path, "graph.json")
    old = time.time() - 1000
    os.utime(graph, (old, old))
    (root / "module.py").write_text("x = 1\n", encoding="utf-8")

    entry = history.record(root, graph, node_count=1, edge_count=0)
    assert entry is not None
    assert history.is_stale(entry) is True


def test_is_not_stale_when_the_graph_is_newer(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "module.py").write_text("x = 1\n", encoding="utf-8")
    graph = _graph(tmp_path, "graph.json")
    future = time.time() + 1000
    os.utime(graph, (future, future))

    entry = history.record(root, graph, node_count=1, edge_count=0)
    assert entry is not None
    assert history.is_stale(entry) is False


def test_is_not_stale_when_the_graph_file_is_missing(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "module.py").write_text("x = 1\n", encoding="utf-8")
    entry = history.record(root, tmp_path / "gone.json", node_count=1, edge_count=0)
    assert entry is not None
    assert history.is_stale(entry) is False
