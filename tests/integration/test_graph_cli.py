"""`pycartograph graph` against a real repository, through the real CLI."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from pycartograph.cli import app

runner = CliRunner()


def test_graph_builds_a_real_program_graph(git_repo, tmp_path: Path) -> None:
    output = tmp_path / "graph.json"

    result = runner.invoke(app, ["graph", "--root", str(git_repo.path), "--output", str(output)])

    assert result.exit_code == 0, result.stdout + result.stderr
    payload = json.loads(output.read_text(encoding="utf-8"))
    ids = {node["id"] for node in payload["nodes"]}
    assert "pkg.a::function::helper" in ids
    assert "pkg.a::function::caller" in ids
    assert "pkg.b::function::use" in ids

    calls = {
        (edge["source_id"], edge["target_id"])
        for edge in payload["edges"]
        if edge["kind"] == "CALLS" and edge["target_id"] is not None
    }
    assert ("pkg.a::function::caller", "pkg.a::function::helper") in calls
    assert ("pkg.b::function::use", "pkg.a::function::caller") in calls

    unresolved_builtins = [
        edge
        for edge in payload["edges"]
        if edge["kind"] == "CALLS" and edge["evidence"]["method"] == "builtin"
    ]
    assert any(edge["evidence"]["detail"] == "len" for edge in unresolved_builtins)

    imports = [edge for edge in payload["edges"] if edge["kind"] == "IMPORTS"]
    assert any(edge["target_id"] == "pkg.a::function::caller" for edge in imports)
