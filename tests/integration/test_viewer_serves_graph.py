"""The real Viewer HTTP server, serving a real graph built from a real repository."""

from __future__ import annotations

import json
import urllib.request

from pycartograph.project import Project
from pycartograph.view.server import Viewer


def test_viewer_serves_the_page_and_the_real_graph(git_repo) -> None:
    project = Project.open(git_repo.path)
    graph_path = git_repo.path.parent / "graph.json"
    graph_path.write_text(project.graph_json(), encoding="utf-8")

    viewer = Viewer(graph_path, port=0, root=git_repo.path)
    viewer.start()
    try:
        with urllib.request.urlopen(viewer.url) as response:
            assert response.status == 200
            assert response.headers["Content-Type"].startswith("text/html")

        with urllib.request.urlopen(viewer.url + "app.js") as response:
            assert response.status == 200
            body = response.read()
            assert b"buildTree" in body

        with urllib.request.urlopen(viewer.url + "graph.json") as response:
            assert response.status == 200
            payload = json.loads(response.read())
            ids = {node["id"] for node in payload["nodes"]}
            assert "pkg.a::function::helper" in ids

        with urllib.request.urlopen(viewer.url + "capabilities.json") as response:
            capabilities = json.loads(response.read())
            assert capabilities["source"] is True
            assert capabilities["repository"] == git_repo.path.name

        source_url = viewer.url + "source?path=pkg/a.py"
        with urllib.request.urlopen(source_url) as response:
            source = json.loads(response.read())
            assert "def helper" in source["text"]
    finally:
        viewer.close()
