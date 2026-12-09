# PyCartograph — Current State

> A developer's map of what exists today, where each piece lives, and how the
> parts fit together. Written as a reference to read before changing anything.
> For the design rationale and stage contracts, see
> [docs/architecture.md](architecture.md); for what the analysis deliberately
> does *not* resolve, see [docs/limitations.md](limitations.md).

**Package name on disk:** `pycartograph` · **CLI command:** `pycartograph` ·
**Python:** `>=3.11` · **Runtime deps:** `typer`, `textual` (core pipeline uses
the standard library only) · **Tests:** 150 unit tests, all passing.

> ⚠️ Naming note: the distribution/import package is `pycartograph`, the CLI and
> branding are `pycartograph`, and the repo is `PyCartograph`. This is tracked as a
> pre-publish decision in the issue tracker.

---

## 1. What PyCartograph does

PyCartograph reads a Python repository and builds a **typed program graph**
(modules, classes, functions, methods and the `CONTAINS` / `IMPORTS` / `CALLS` /
`INHERITS` relationships between them). It then answers one main question: given
a change between two Git revisions, **which symbols can that change reach?**

Three properties hold throughout and are worth keeping in mind before editing:

1. **It never imports or executes the code it analyzes.** Everything is derived
   from `ast` over source text. (See `parse_source`.)
2. **The core pipeline has no third-party runtime dependencies.** `typer` and
   `textual` are only for the CLI/TUI shells. The graph, resolver, parser and
   impact analysis import the standard library only.
3. **Every edge carries evidence and a resolution state** (`resolved`,
   `candidate`, `unresolved`). Uncertainty is kept in the graph, never hidden.
   A symbol with no path is "no known impact in the model" — *not* a proof of
   safety.

---

## 2. Status at a glance

| Area | Status | Where |
|---|---|---|
| Repository scanner (root discovery, pruning, size/encoding guards, symlink safety) | ✅ Implemented | [repository/](../src/pycartograph/repository/) |
| Python parser (defs, imports, calls, bases, decorators, spans) | ✅ Implemented | [parsing/python_parser.py](../src/pycartograph/parsing/python_parser.py) |
| Symbol index + resolver (imports, name calls, attribute/method calls, class bases) | ✅ Implemented | [symbols/resolver.py](../src/pycartograph/symbols/resolver.py) |
| Graph model + builder + JSON (de)serialization (v1) | ✅ Implemented | [graph/](../src/pycartograph/graph/) |
| Change-impact analysis (direct / transitive / uncertain) | ✅ Implemented | [analysis/impact.py](../src/pycartograph/analysis/impact.py) |
| Git integration (clone/cache, diff, worktrees, PRs, token auth) | ✅ Implemented | [integrations/git.py](../src/pycartograph/integrations/git.py) |
| `Project` public facade | ✅ Implemented | [project.py](../src/pycartograph/project.py) |
| CLI (`config`, `pulls`, `graph`, `view`, `impact`, guided session) | ✅ Implemented | [cli.py](../src/pycartograph/cli.py) |
| Terminal UI (Textual) | ✅ Implemented | [tui.py](../src/pycartograph/tui.py) |
| Local web viewer (canvas, no dependencies) | ✅ Implemented | [view/](../src/pycartograph/view/) |
| Local credential storage (name/email/token) | ✅ Implemented | [settings.py](../src/pycartograph/settings.py) |
| Packaging for PyPI (license, metadata, release flow, `py.typed`, public API) | 🚧 Incomplete | tracked in issues #41–#55 |
| Languages other than Python | ❌ Not implemented (profile hook exists) | [repository/python.py](../src/pycartograph/repository/python.py) |

---

## 3. The pipeline, end to end

```text
                         ┌─────────── Git side ───────────┐
start path ─▶ scanner ─▶ parser ─▶ resolver ─▶ graph builder ─▶ ProgramGraph
                                                                │   ▲
  two revisions ─▶ git diff ─▶ changed line ranges ─▶ changed symbol ids
                                                                │
                                                                ▼
                                                     impact analysis ─▶ RevisionReport
                                                                │
                                              ┌─────────────────┼──────────────────┐
                                              ▼                 ▼                  ▼
                                        CLI text/JSON      TUI screens        web viewer (JSON)
```

Every stage takes a typed input and returns a typed output, so each is testable
in isolation. `Project` is the only thing that wires them together; nothing in
the core imports `project` or `cli`.

### A concrete walkthrough

Running `pycartograph impact HEAD~1 HEAD` does this (orchestrated by
`Project.compare` in [project.py](../src/pycartograph/project.py)):

1. **Diff** `HEAD~1..HEAD` → `FileChange` records with new-side line ranges
   (`compare` → `_parse_diff` in [integrations/git.py](../src/pycartograph/integrations/git.py)).
2. **Check out** `HEAD` into a throwaway worktree (hooks disabled) and build the
   graph of *that* revision (`revision_worktree` + `_load`).
3. **Map lines → symbols**: every node whose span overlaps a changed line range
   becomes a "changed id" (`changed_symbol_ids` → `_node_changed`).
4. **Walk impact** backward over `CALLS`/`IMPORTS`/`INHERITS` edges
   (`impact` in [analysis/impact.py](../src/pycartograph/analysis/impact.py)).
5. **Render** as a Rich table/panels (CLI), JSON (`--json`), and/or an impact
   graph JSON for the viewer (`reports.py` + `Project.impact_graph_json`).

---

## 4. Module-by-module map

Paths are under [src/pycartograph/](../src/pycartograph/).

### 4.1 `repository/` — find the files to read
| File | Responsibility | Key names |
|---|---|---|
| [scanner.py](../src/pycartograph/repository/scanner.py) | Root discovery + directory walk | `find_root`, `scan`, `_collect`, `_prune_directory`, `_consider_file` |
| [models.py](../src/pycartograph/repository/models.py) | Scan records | `LanguageProfile`, `ScanOptions`, `ScanResult`, `SourceFile`, `SourceDirectory`, `ScanError` |
| [constants.py](../src/pycartograph/repository/constants.py) | Size limit, excluded dirs, root markers, Python suffixes | `DEFAULT_MAX_BYTES` (1 MiB), `UNIVERSAL_*`, `PYTHON_*` |
| [python.py](../src/pycartograph/repository/python.py) | The one shipped `LanguageProfile` | `PYTHON` |

Notes: `find_root` walks upward to the nearest `pyproject.toml`/`setup.py`/
`setup.cfg`/VCS dir. The walk prunes `.venv`, caches, `node_modules`, build
output, etc. **before** descending. Symlinks are never followed; a file that
resolves outside the root, is too big, or isn't valid UTF-8 is reported in
`ScanResult.errors` and skipped rather than crashing the scan. This is the
single generic walker — adding a language means a new profile, not a new walker.

### 4.2 `parsing/` — one file → one extract
| File | Responsibility | Key names |
|---|---|---|
| [python_parser.py](../src/pycartograph/parsing/python_parser.py) | AST → `ModuleExtract` | `parse_source`, `module_name_from_path`, `_Extractor`, `_callee` |

The `_Extractor` is an **explicit-stack** AST walk (not recursion) so pathologically
nested files raise `RecursionError` in controlled spots and are reported as a
parse error instead of crashing. It records: the module node, classes,
functions, methods (a `def` directly inside a `class` is a `method`; a `def`
inside a method is a `function`), imports (with relative level + alias + per-name
span), calls (`name` / `attribute` / `other` forms), bare decorators (recorded
as calls), class bases and keywords (`metaclass=`, `**extra`). Definition spans
start at the first decorator. It **does not** decide what any name means — that
is the resolver's job.

### 4.3 `symbols/` — parser models + cross-file resolution
| File | Responsibility | Key names |
|---|---|---|
| [models.py](../src/pycartograph/symbols/models.py) | Shared records | `Definition`, `ImportRef`, `CallRef`, `ModuleExtract`, `Resolution`, `SymbolRef`, `SourceSpan`, `ParseError` |
| [resolver.py](../src/pycartograph/symbols/resolver.py) | Turn references into `Resolution` records | `resolve` (entry point), `build_index`, `bind_imports`, `resolve_name_calls`, `resolve_attribute_calls`, `resolve_bases` |

`resolve(extracts)` returns `(SymbolIndex, tuple[Resolution, ...])`. Internally it
runs, in order: import binding → bare-name calls → class bases → attribute/method
calls (which use the base resolutions for inherited methods). Each `Resolution`
has a `state` of `resolved` (exactly one target), `candidate` (several plausible
targets), or `unresolved` (recognized but no reliable in-repo target). Only
in-repo symbols are ever targets; calls to `len`/`print` are tagged
`builtin` but still unresolved as targets. See
[docs/limitations.md](limitations.md) for exactly what is and isn't resolved.

### 4.4 `graph/` — the typed program graph
| File | Responsibility | Key names |
|---|---|---|
| [models.py](../src/pycartograph/graph/models.py) | Nodes, edges, evidence, invariants | `ProgramGraph`, `Node`, `Edge`, `Evidence`, `GraphStats`, `GraphError` |
| [builder.py](../src/pycartograph/graph/builder.py) | Extracts + resolutions → graph | `build_graph`, `_make_node`, `_contains_edge`, `_resolution_edge` |
| [serialization.py](../src/pycartograph/graph/serialization.py) | JSON v1 out/in | `to_json`, `from_json`, `GRAPH_VERSION = 1` |

`ProgramGraph.__post_init__` enforces the invariants: unique node ids, known
node/edge kinds, every edge endpoint exists, and the `state ↔ target/candidates`
rules (resolved ⇒ exactly one `target_id`; candidate ⇒ ≥1 `candidate_ids`, no
`target_id`; unresolved ⇒ neither). It also precomputes id/name indexes and
incoming/outgoing adjacency (`edges_from` / `edges_to`). The graph is a custom
structure — **NetworkX is intentionally not a dependency.**

**Node id scheme:** `module.path::kind::name`, e.g.
`src.auth::function::validate_token`, `src.auth::method::Token.validate`,
`src.auth::module::src.auth`. A collision appends `@line:col`, then the file
path if still colliding. Edge directions: `CONTAINS` points container → child;
`CALLS`/`IMPORTS`/`INHERITS` point dependent → dependency (impact walks these
**backward**).

### 4.5 `analysis/` — change impact
| File | Responsibility | Key names |
|---|---|---|
| [impact.py](../src/pycartograph/analysis/impact.py) | Reachability from changed ids | `impact`, `ImpactReport`, `Impact`, `ImpactHop` |

`impact(graph, changed_ids)` does a three-phase reverse BFS over dependency
edges: (1) `_walk_resolved` over `resolved` edges → `direct` (1 hop) /
`transitive` (≥2 hops); (2) `_walk_uncertain` over `candidate` edges and any
resolved edges reached *through* a candidate gap → `uncertain`; (3)
`_unresolved_edges` adds standalone `unresolved` edges as `uncertain`. Supports
optional `kinds` filter and `max_depth`.

### 4.6 `integrations/` — Git and GitHub
| File | Responsibility | Key names |
|---|---|---|
| [git.py](../src/pycartograph/integrations/git.py) | All `git`/GitHub work | `acquire`, `compare`, `revision_worktree`, `resolve_comparison`, `changed_symbol_ids`, `list_authored_pull_requests`, `list_repository_pull_requests`, `pull_request_identity` |
| [models.py](../src/pycartograph/integrations/models.py) | Git records | `FileChange`, `LineRange`, `RemotePullRequest`, `GitError`, `GitAuthError` |

Everything shells out to the `git` executable via `subprocess` (hooks disabled
with `core.hooksPath=/dev/null`, `GIT_TERMINAL_PROMPT=0`). Remote repos are
cloned into a cache under `~/.cache/pycartograph/repos/` (keyed by a hash so every
spelling of a repo shares one folder); a GitHub link tries SSH before HTTPS.
Token auth is injected through a generated `GIT_ASKPASS` script and offered only
to `github.com` over HTTPS. The diff is `--unified=0 --find-renames`; renames
become a remove + add pair. GitHub REST calls are restricted to
`api.github.com`, paginate up to 10 pages, and translate 401/403/404 and rate
limits into `GitAuthError`/`GitError`.

> Known rough edge: a missing `git` binary currently raises an uncaught
> `FileNotFoundError` (tracked in issue #46). Windows token auth via the `.sh`
> askpass script is also a gap (#47).

### 4.7 `project.py` — the public facade
`Project` is what callers (CLI, TUI, library users) use. Highlights:
`Project.open(path)` / `Project.open_link(url)` build a graph; `.graph()` /
`.graph_json()` expose it; `.compare(before, after)` and
`.compare_request(spec)` / `.impact_pull_request(spec)` produce a
`RevisionReport`; `.impact_graph_json(report)` emits the marked subgraph for the
viewer; `.authored_pull_requests()` / `.repository_pull_requests()` list PRs.
Errors surface as `ProjectError` / `ProjectAuthError`.

### 4.8 `cli.py` — command line
Built with Typer. Commands:

| Command | What it does |
|---|---|
| (no args, interactive) | Launches the guided Textual session (`_session` → `tui.run_session`) |
| `pycartograph config` | Save GitHub username/email on this machine |
| `pycartograph pulls [--repository] [--url/--root]` | List open PRs (yours, or a repo's) |
| `pycartograph graph [-o out] [--root/--url]` | Write the whole repo graph JSON |
| `pycartograph view [graph.json] [--port]` | Serve the local drawing page |
| `pycartograph impact <before> <after> [--json] [-o] [--graph] [--full-graph] [--root/--url]` | Change-impact report; also accepts a PR link in place of `<before>` |

Token handling (`_with_token`) tries the saved token, and on a GitHub refusal
prompts once (interactive only) and saves the token only after GitHub accepts
it. Progress is shown via a Rich status spinner on stderr (`_Activity`).
There is currently **no `--version` flag** (tracked in #54).

### 4.9 `tui.py` — terminal UI
A Textual app (`PyCartographApp`, ~1200 lines) with a splash, config/token modals,
a help screen, a file/symbol tree, data tables, and background workers for
opening projects, saving graphs, listing PRs, and running impact. "Visualize"
launches the web viewer. This is the richest surface and the main home of the
"learning map" feature work in the open issues.

### 4.10 `view/` — local web viewer
| File | Responsibility |
|---|---|
| [server.py](../src/pycartograph/view/server.py) | `Viewer`: a `ThreadingHTTPServer` bound to `127.0.0.1` that serves the page and the one graph JSON |
| static/index.html, app.js (~3300 lines), fonts/ | The drawing page: a dependency-free canvas renderer with its own force layout |

The server only serves an allow-listed set of paths (no arbitrary file access).
It reads `graph.json` from the single file passed on the command line, or the
page lets you open (or drop) a file. `app.js` turns `CONTAINS` plus file paths
into a package → module → class → function hierarchy of bubbles that open and
close in place (double-click). `CALLS`/`IMPORTS`/`INHERITS` edges are lifted to
the nearest visible bubble and drawn as currents whose particles flow from the
dependent to the dependency. "Simulate a change" walks those edges backwards in
the browser, with the same direct / transitive / uncertain rules as
`analysis/impact.py` (it skips the "every unresolved edge is uncertain" pass),
and plays the reach as a wave. Marks already stored in the file (`changed`/`direct`/
`transitive`/`uncertain`) play the same way on load. Search, kind/state filters,
a neighborhood depth/direction control, and a detail panel with evidence remain.

> Assets are loaded via `__file__` paths today; moving to `importlib.resources`
> is tracked in #52.

### 4.11 `settings.py` — on-machine config
Stores identity and token under `~/.config/pycartograph/` (`$XDG_CONFIG_HOME`
honored). Writes are atomic (`write_private`, temp file + `os.replace`) with
`0o700` dir / `0o600` token permissions; the token is also read from
`PYCARTOGRAPH_GITHUB_TOKEN`. A damaged config reads as "nothing saved" rather than
erroring.

### 4.12 `reports.py` — JSON + safe writes
`summary_json(report)` serializes a `RevisionReport`; `write_output(path, text)`
writes atomically so a reader (e.g. the viewer) never sees a half-written file.

---

## 5. Data model reference (the records you'll touch most)

| Record | Defined in | Fields (shape) |
|---|---|---|
| `SourceFile` | repository/models.py | `relative_path`, `absolute_path`, `text` |
| `Definition` | symbols/models.py | `kind`, `name`, `qualified_name`, `span`, `parent`, `bases`, `keywords`, `is_async` |
| `ImportRef` / `CallRef` | symbols/models.py | the raw references the parser found |
| `Resolution` | symbols/models.py | `kind` (import/call/inherits), `owner`, `targets`, `state`, `method`, `path`, `line`, `detail` |
| `Node` | graph/models.py | `id`, `kind`, `name`, `qualified_name`, `path`, span fields, `is_async` |
| `Edge` | graph/models.py | `kind`, `source_id`, `target_id?`, `candidate_ids`, `evidence` |
| `Evidence` | graph/models.py | `path`, `line`, `method`, `state`, `detail` |
| `FileChange` / `LineRange` | integrations/models.py | diff output, new-side line ranges |
| `Impact` / `ImpactReport` | analysis/impact.py | one affected symbol + its path back to a changed id |
| `RevisionReport` | project.py | `before`, `after`, `files`, `impact`, `graph`, optional PR fields |

All records are frozen, slotted dataclasses.

---

## 6. Tests

150 unit tests under [tests/unit/](../tests/unit/), roughly one file per stage:

| File | Count | File | Count |
|---|---|---|---|
| test_python_parser.py | 21 | test_import_bindings.py | 11 |
| test_name_calls.py | 15 | test_cli.py | 10 |
| test_git_changes.py | 14 | test_bases.py | 9 |
| test_review_fixes.py | 12 | test_graph_builder.py | 9 |
| test_scanner.py | 12 | test_impact.py | 7 |
| test_attribute_calls.py | 11 | test_view.py / test_tui.py | 5 / 5 |
| | | test_resolver_index.py / test_pull_requests.py / test_resolve.py | 4 / 4 / 1 |

Gaps: [tests/integration/](../tests/integration/) and
[tests/fixtures/](../tests/fixtures/) are empty placeholders — no end-to-end
tests against a real repo yet, and no coverage measurement (tracked in #50).

Run them:
```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check .
ruff format --check .
```

---

## 7. What is NOT done (before this is a "perfect" package)

**Correctness / UX**
- Missing-`git` binary crashes with a raw traceback (#46).
- Windows token auth relies on a POSIX `.sh` askpass script (#47).

**Packaging (blockers for publishing)**
- No `LICENSE` file and no license declared (#41).
- `pyproject.toml` version is `0.0.0`; no authors, classifiers, URLs, keywords (#42).
- Name mismatch `pycartograph` / `pycartograph` / `PyCartograph` — and `pycartograph` is
  already taken on PyPI (#43).
- README is written for contributors and contains an out-of-date "still
  boundaries" claim that would appear on the PyPI page (#44).
- No `py.typed` marker and `__init__.py` exports no public API, so
  `import pycartograph; pycartograph.Project` fails and type hints don't ship (#45).
- No `--version` flag (#54).

**Project health / release**
- CI tests only on Python 3.12 / Linux, though `>=3.11` is claimed (#48).
- No automated PyPI release workflow (#49).
- No integration tests or coverage (#50).
- Static assets loaded via `__file__` rather than `importlib.resources` (#52).
  (The vendored Cytoscape bundle from #51 was removed with the canvas viewer.)
- Missing CONTRIBUTING / CHANGELOG / SECURITY / issue & PR templates (#53).

**Scope (by design, not bugs)**
- Python is the only language (the `LanguageProfile` hook is ready for more).
- The resolver is intentionally conservative; dynamic dispatch, method calls on
  objects of unknown type, module-level variables (no graph node), and
  third-party targets are `candidate`/`unresolved` rather than guessed.
  Package re-exports, including `from .sub import *`, are followed. See [docs/limitations.md](limitations.md).

Issue **#55** is the tracking issue that ties the pre-publish work together.

---

## 8. Mental model to keep while refactoring

- **Direction of dependency imports is a rule, not a habit** — see the table in
  [architecture.md](architecture.md#dependency-rules). No core subpackage may
  import `project` or `cli`; `symbols.models` and `graph.models` stay on the
  standard library. Keep it that way so each stage stays unit-testable and the
  core stays dependency-free.
- **Evidence is mandatory.** Every edge records why it exists. Don't add an edge
  without a method/state/line.
- **Uncertainty is first-class.** When in doubt, emit `candidate`/`unresolved`,
  never a guess presented as fact.
- **Never import or run analyzed code.** Stay on `ast` + source text.
