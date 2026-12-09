"""The repositories this machine has scanned, remembered for next time.

A successful ``pycartograph graph`` records where the repository was and where its
``graph.json`` landed, so a later session can re-open the drawing without
scanning again. The list lives under ``$XDG_DATA_HOME/pycartograph`` (default
``~/.local/share/pycartograph``), outside any repository PyCartograph reads.

This module is best-effort and never the point of a command: reading a missing
or damaged file yields an empty list, and a failed write is swallowed so it can
never break the scan it is recording. The scanner, graph model, and viewer do
not import it.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

_LIMIT = 50


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    name: str
    root: Path
    graph: Path
    scanned_at: str
    node_count: int
    edge_count: int


def history_path() -> Path:
    configured = os.environ.get("XDG_DATA_HOME")
    home = Path(configured) if configured else Path.home() / ".local" / "share"
    return home / "pycartograph" / "history.json"


def record(root: Path, graph: Path, node_count: int, edge_count: int) -> HistoryEntry | None:
    """Remember one scanned repository, replacing any earlier entry for ``root``.

    The newest entry sorts first. A write that fails is reported once to stderr
    and otherwise ignored: history must never break the command that writes it.
    """

    root = root.resolve()
    entry = HistoryEntry(
        name=root.name or str(root),
        root=root,
        graph=graph.resolve(),
        scanned_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        node_count=node_count,
        edge_count=edge_count,
    )
    kept = [other for other in load() if other.root != root]
    try:
        _write([entry, *kept][:_LIMIT])
    except OSError as exc:
        print(f"Could not save scan history: {exc}", file=sys.stderr)
        return None
    return entry


def load() -> list[HistoryEntry]:
    """Read the saved history. A missing or damaged file reads as nothing saved."""

    try:
        payload = json.loads(history_path().read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    if not isinstance(payload, list):
        return []
    entries = []
    for item in payload:
        entry = _entry_from(item)
        if entry is not None:
            entries.append(entry)
    return entries


def most_recent() -> HistoryEntry | None:
    entries = load()
    return entries[0] if entries else None


def is_stale(entry: HistoryEntry) -> bool:
    """Whether any ``.py`` file under the repository is newer than its graph.

    Returns ``False`` when the graph file is gone (there is nothing to compare)
    or the repository folder has moved. The walk skips the usual noise folders
    and stops at the first newer file, so it stays cheap on a large tree.
    """

    try:
        graph_mtime = entry.graph.stat().st_mtime
    except OSError:
        return False
    if not entry.root.is_dir():
        return False
    skip = {".git", ".venv", "venv", "__pycache__", ".mypy_cache", ".ruff_cache", "node_modules"}
    stack = [entry.root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as scan:
                for item in scan:
                    if item.is_dir(follow_symlinks=False):
                        if item.name not in skip:
                            stack.append(Path(item.path))
                    elif item.name.endswith(".py"):
                        try:
                            if item.stat(follow_symlinks=False).st_mtime > graph_mtime:
                                return True
                        except OSError:
                            continue
        except OSError:
            continue
    return False


def _entry_from(item: object) -> HistoryEntry | None:
    if not isinstance(item, dict):
        return None
    name = item.get("name")
    root = item.get("root")
    graph = item.get("graph")
    scanned_at = item.get("scanned_at")
    node_count = item.get("node_count")
    edge_count = item.get("edge_count")
    if not isinstance(name, str) or not isinstance(root, str) or not isinstance(graph, str):
        return None
    if not isinstance(scanned_at, str):
        return None
    if not isinstance(node_count, int) or not isinstance(edge_count, int):
        return None
    return HistoryEntry(name, Path(root), Path(graph), scanned_at, node_count, edge_count)


def _write(entries: list[HistoryEntry]) -> None:
    body = [
        {
            "name": entry.name,
            "root": str(entry.root),
            "graph": str(entry.graph),
            "scanned_at": entry.scanned_at,
            "node_count": entry.node_count,
            "edge_count": entry.edge_count,
        }
        for entry in entries
    ]
    path = history_path()
    folder = path.parent
    folder.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(body, indent=2) + "\n")
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
