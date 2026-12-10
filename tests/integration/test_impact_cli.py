"""`pycartograph impact` across two real commits, through the real CLI."""

from __future__ import annotations

import json

from typer.testing import CliRunner

from pycartograph.cli import app

runner = CliRunner()


def test_impact_classifies_direct_transitive_and_uncertain(git_repo) -> None:
    result = runner.invoke(
        app,
        [
            "impact",
            git_repo.start,
            git_repo.modified,
            "--root",
            str(git_repo.path),
            "--json",
        ],
    )

    assert result.exit_code == 0, result.stdout + result.stderr

    summary = json.loads(result.stdout)

    assert summary["before"] == git_repo.start
    assert summary["after"] == git_repo.modified
    assert "pkg.a::function::helper" in summary["changed_ids"]

    by_symbol: dict[str, list[dict]] = {}
    for item in summary["results"]:
        by_symbol.setdefault(item["symbol_id"], []).append(item)

    assert by_symbol["pkg.a::function::caller"][0]["classification"] == "direct"
    assert by_symbol["pkg.a::function::caller"][0]["changed_id"] == "pkg.a::function::helper"
    assert by_symbol["pkg.b::function::use"][0]["classification"] == "transitive"

    uncertain = [item for item in summary["results"] if item["classification"] == "uncertain"]
    assert any(
        hop["evidence"]["method"] == "builtin" and hop["evidence"]["detail"] == "len"
        for item in uncertain
        for hop in item["path"]
    )


def test_impact_reports_a_real_rename_as_removed_and_added_paths(git_repo) -> None:
    result = runner.invoke(
        app,
        [
            "impact",
            git_repo.added,
            git_repo.renamed,
            "--root",
            str(git_repo.path),
            "--json",
        ],
    )

    assert result.exit_code == 0, result.stdout + result.stderr

    summary = json.loads(result.stdout)
    by_path = {(item["path"], item["status"]) for item in summary["files"]}

    assert ("pkg/c.py", "removed") in by_path
    assert ("pkg/c2.py", "added") in by_path
