# CodeGraph

CodeGraph is a local-first Python library that turns a Python repository into a typed program graph and uses it to report which symbols a source change may affect. It analyzes source with `ast` and never imports or executes the repository it reads.

The package layout is in place. The repository scanner is the first stage with behavior; it discovers a project root and returns source files for the parser. Later stages are still boundaries only.

## Layout

```text
src/changegraph/
├── project.py          Public facade: open a repository, build a graph, query impact
├── repository/         Find eligible Python files
├── parsing/            Extract definitions, imports, and calls from one file
├── symbols/            Parse results and cross-file resolution
├── graph/              Typed nodes, evidenced edges, construction, JSON export
├── analysis/           Dependency and change-impact queries over a built graph
├── integrations/       Git revision comparison
└── cli.py              Command-line interface
```

See [docs/architecture.md](docs/architecture.md) for the stage contracts and dependency rules, and `docs/CodeGraph Research and Implementation Plan.docx` for the full plan.

## Development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check .
```
