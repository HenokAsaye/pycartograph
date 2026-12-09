# PyCartograph

PyCartograph is a local-first Python library that turns a Python repository into a typed program graph and uses it to report which symbols a source change may affect. It analyzes source with `ast` and never imports or executes the repository it reads.

The repository scanner, the Python parser, and the graph builder are implemented. The resolver, impact analysis, Git integration, and the public `Project` facade are still boundaries.

## Layout

```text
src/pycartograph/
├── project.py          Public facade: open a repository, build a graph, query impact
├── repository/         Find eligible Python files
├── parsing/            Extract definitions, imports, and calls from one file
├── symbols/            Parse results and cross-file resolution
├── graph/              Typed nodes, evidenced edges, construction, JSON export
├── analysis/           Dependency and change-impact queries over a built graph
├── integrations/       Git revision comparison
└── cli.py              Command-line interface
```

See [docs/learning_workflow.md](docs/learning_workflow.md) to learn how to use PyCartograph on an unfamiliar repository. For the stage contracts and dependency rules see [docs/architecture.md](docs/architecture.md).

## Development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check .
```
