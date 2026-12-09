"""JSON reports for a revision comparison, and safe writes of report files."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from pycartograph.analysis import Impact
from pycartograph.project import RevisionReport


def summary_json(report: RevisionReport) -> str:
    """Return the diff, the counts, and every impact path as JSON."""

    counts = {label: 0 for label in ("direct", "transitive", "uncertain")}
    for result in report.impact.results:
        counts[result.classification] += 1
    payload: dict[str, object] = {
        "before": report.before,
        "after": report.after,
        "files": [
            {
                "path": item.path,
                "status": item.status,
                "ranges": [list(span) for span in item.ranges],
            }
            for item in report.files
        ],
        "changed_ids": list(report.impact.changed_ids),
        "counts": counts,
        "results": [_result_payload(result) for result in report.impact.results],
    }
    if report.pull_url:
        payload["pull_request"] = {
            "number": report.pull_number,
            "url": report.pull_url,
            "repository": report.pull_repository,
        }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def write_output(path: Path, text: str) -> Path:
    """Replace ``path`` with ``text`` in one step and return the full path.

    A reader such as the visualizer sees the old file or the new one, never
    a file that is half written.
    """

    target = path.expanduser()
    folder = target.parent
    folder.mkdir(parents=True, exist_ok=True)
    try:
        mode = target.stat().st_mode & 0o777
    except FileNotFoundError:
        mode = 0o644
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=f".{target.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.chmod(temporary, mode)
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return target.resolve()


def _result_payload(result: Impact) -> dict[str, object]:
    return {
        "symbol_id": result.symbol_id,
        "classification": result.classification,
        "changed_id": result.changed_id,
        "path": [
            {
                "kind": hop.kind,
                "source_id": hop.source_id,
                "target_id": hop.target_id,
                "candidate_ids": list(hop.candidate_ids),
                "evidence": {
                    "path": hop.evidence.path,
                    "line": hop.evidence.line,
                    "method": hop.evidence.method,
                    "state": hop.evidence.state,
                    "detail": hop.evidence.detail,
                },
            }
            for hop in result.path
        ],
    }
