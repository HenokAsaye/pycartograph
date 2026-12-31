# PyCartograph

[![CI](https://github.com/HenokAsaye/pycartograph/actions/workflows/ci.yml/badge.svg)](https://github.com/HenokAsaye/pycartograph/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue.svg)](https://github.com/HenokAsaye/pycartograph/blob/main/pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/HenokAsaye/pycartograph/blob/main/LICENSE)

PyCartograph reads a Python repository with `ast`, builds a typed program graph of its symbols, calls, and inheritance, and uses that graph to answer one question: if these lines change, what else can it reach? It never imports or executes the code it reads, so it is safe to point at a repository you don't fully trust yet.

## Install

```bash
pip install pycartograph
```

Or, to work on it from a clone:

```bash
git clone https://github.com/HenokAsaye/pycartograph.git
cd pycartograph
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Quick start

Run it with no arguments from inside a Python repository and it drops you into an interactive session:

```bash
pycartograph
```

Or use the subcommands directly. Build the whole program graph for the current repository:

```bash
pycartograph graph
# Saved to graph.json

pycartograph view --last
# Drawing at http://127.0.0.1:51234
```

`view` opens a local page in your browser that draws the graph: a tree on the left built from containment, and dependency edges that load lazily as you explore.

See what a change can reach, between any two revisions:

```bash
pycartograph impact HEAD~1 HEAD
```

```
╭─ Change ─────────────────────────────────────╮
│ henok <henok@example.com>                     │
│ HEAD~1 → HEAD                                 │
╰────────────────────────────────────────────────╯
        Symbols the change can reach
┌────────┬────────────┬───────────┬─────────┐
│ Direct │ Transitive │ Uncertain │ Changed │
├────────┼────────────┼───────────┼─────────┤
│   2     │     5      │    1      │    1    │
└────────┴────────────┴───────────┴─────────┘
╭─ direct ─────────────────────────────────────╮
│ src.billing::function::charge_customer        │
│ reaches src.billing::function::apply_discount │
│ CALLS  src.billing::function::charge_customer │
│       → src.billing::function::apply_discount │
│   src/billing.py:42  ast  resolved            │
╰────────────────────────────────────────────────╯
```

Each result is marked `direct`, `transitive`, or `uncertain`. `uncertain` means the path crosses a candidate or unresolved edge — PyCartograph is telling you it isn't sure, not that the change is safe. A symbol that doesn't appear has no known impact in the model, which is also not proof the change is safe.

You can also point `impact` at a pull request link instead of two revisions:

```bash
pycartograph impact https://github.com/owner/repo/pull/123
```

Write the impact graph as JSON instead of (or alongside) the text report:

```bash
pycartograph impact HEAD~1 HEAD --json --graph impact-graph.json
```

List pull requests for your saved GitHub username, or re-open a repository you've scanned before:

```bash
pycartograph config --username you --email you@example.com
pycartograph pulls
pycartograph history
```

## What it does

- **Repository scanner** — finds the Python files worth reading in a repository, skipping virtual environments, build output, and similar noise.
- **Parser** — walks each file's `ast` to extract definitions, imports, and calls without running any of it.
- **Resolver** — turns raw names into cross-file references, marking each one `resolved`, `candidate`, or `unresolved` depending on how confident it is.
- **Graph builder** — assembles typed nodes and evidenced edges (`CONTAINS`, `CALLS`, `IMPORTS`, `INHERITS`) into one program graph, in pure Python or through an optional native extension for larger repositories.
- **Impact analysis** — given a set of changed symbols, walks the graph outward and classifies everything it reaches as `direct`, `transitive`, or `uncertain`.
- **Git integration** — diffs two revisions or a pull request, maps the changed line ranges onto the symbols they overlap, and clones/fetches repositories by link when needed.
- **`Project` facade** — the public entry point other code imports to do all of the above without going through the CLI.
- **Viewer** — a local web page for exploring a graph JSON file and walking through an impact report hop by hop.

See [docs/limitations.md](https://github.com/HenokAsaye/pycartograph/blob/main/docs/limitations.md) for the Python constructs the resolver and graph builder do not (yet) resolve, and how each one shows up in results.

## Using it as a library

```python
from pycartograph.project import Project

project = Project.open(".")
report = project.compare("HEAD~1", "HEAD")

print(report.impact.changed_ids)
for result in report.impact.results:
    print(result.classification, result.symbol_id)
```

`Project.open_link(url)` clones or updates a repository by GitHub link instead of reading a local path, and `project.compare_request(pull_request_url)` compares the two sides of a pull request the same way `pycartograph impact` does.

## Requirements

- Python 3.11 or newer.
- A `git` executable on `PATH` — needed for revision comparison, cloning a repository by link, and pull request support.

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

See [docs/learning_workflow.md](https://github.com/HenokAsaye/pycartograph/blob/main/docs/learning_workflow.md) to learn how to use PyCartograph on an unfamiliar repository. For the stage contracts and dependency rules see [docs/architecture.md](https://github.com/HenokAsaye/pycartograph/blob/main/docs/architecture.md).

## Development

See [CONTRIBUTING.md](https://github.com/HenokAsaye/pycartograph/blob/main/CONTRIBUTING.md) for how to set up a development environment, run the
tests and lint/format checks, and the release process.
