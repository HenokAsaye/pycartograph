# Learning an unfamiliar repository with PyCartograph

This guide is for engineers who have never seen the target repository and have
never used PyCartograph. It walks the full workflow end to end: install, build a
graph, open the viewer, read the map, follow recorded paths, inspect edges, and
understand what the graph can and cannot claim.

---

## 1. Install

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"          # inside a clone of this repo
```

Confirm the CLI is available:

```
$ pycartograph --help
Usage: pycartograph [OPTIONS] COMMAND [ARGS]...
  Read a Python repository and see what a change can reach.
...
```

Python 3.11 or later is required. There are no third-party runtime dependencies
in the core pipeline — `typer` and `textual` are the only additions.

---

## 2. Build a graph

Point `pycartograph graph` at a local clone. For large repositories on a slow
network, clone first and pass `--root`; that avoids the tool re-cloning on each
run.

**Local folder (recommended):**

```bash
# Navigate to the repository you want to learn, or pass --root explicitly.
cd /path/to/target-repo
pycartograph graph --root . --output graph.json
```

**Remote URL (clones once, caches under `~/.cache/pycartograph/repos/`):**

```bash
pycartograph graph --url https://github.com/owner/name --output graph.json
```

A progress panel shows the pipeline stages as they run:

```
╭──────────────────────── Repository graph ────────────────────────╮
│ Scanning …                                                        │
│ Parsing …                                                         │
│ Resolving …                                                       │
│ Building graph …                                                  │
│ 1225 symbols, 10088 edges                                         │
╰──────────────────────────────────────────────────────────────────╯
Saved to graph.json
```

The output is a single JSON file (version 1 schema). You can re-open it any
number of times without rebuilding.

**Slow clone:** `--url` clones the full repository once into
`~/.cache/pycartograph/repos/`. On a slow connection, clone it yourself with
`git clone --depth 1` and use `--root` on the clone.

---

## 3. Open the viewer

There are two ways to open the graph.

**Command line:**

```bash
pycartograph view graph.json --root .
```

The viewer starts on a free local port and prints the URL. Open it in a
browser. `--root .` tells the viewer where to find source files, so the source
pane can show you the code behind any symbol you click. Without it, the viewer
still opens — it just shows file paths and line numbers instead of the text.

**TUI (Textual):**

```bash
pycartograph          # no arguments → opens the interactive TUI session
```

Inside the TUI, navigate to a repository, build the graph, and choose
**Visualize** to open it in the browser. The TUI keeps context (which repository,
which revision) so the viewer knows where the files are.

---

## 4. Reading the map

The viewer opens at the **overview level**: one box per package or module,
connected by dependency edges. This is intentional — a repository can have
thousands of symbols, and dropping all of them on screen at once would not help
you learn anything.

```
[ pycartograph.graph ] ──IMPORTS──▶ [ pycartograph.symbols ]
       │
   CONTAINS
       │
       ▼
[ pycartograph.graph.builder ]
```

There are three levels you move between:

| Level | What you see | How to get there |
|---|---|---|
| **Overview** | Packages and modules only | Click anywhere empty; press Escape |
| **Module** | The module's classes and functions | Double-click a module box, or click Open in the inspector |
| **Symbol** | One function, class, or method and its neighbors | Click any node |

**Edges** connect the nearest visible ancestor of two symbols. Clicking an edge
opens the inspector and shows exactly which recorded links it represents.

**Boxes** are sized by how many symbols they contain. A box with a colored ring
is an entry point (a function that runs under a `__main__` guard).

**Zoom and pan:** scroll to zoom; click and drag the background to pan.

---

## 5. Following recorded paths honestly

PyCartograph records two kinds of paths you can follow.

### Startup journey

Press **S** or click the entry-point button (the ring icon) to start a startup
journey. The panel walks you from an entry point forward through the calls it
makes:

```
▶ main                              src/pycartograph/cli.py:12
  calls run_session                 src/pycartograph/cli.py:14   resolved
    calls PyCartographApp              src/pycartograph/tui.py:48   resolved
```

Each hop shows the relationship kind, the source file and line, and whether the
edge is **resolved** (the target is exactly the function in this repository),
**candidate** (the name matched more than one definition — the tool lists the
possibilities), or **unresolved** (the name was recognized but no in-repo target
was found).

A journey that hits a dead end says *why*: "No resolved call leaves here" or "not
matched to a definition in this graph". It is never silently empty.

### Dependents journey

Click **Who depends on this** in the inspector to walk backward: who calls this
function, who imports this module. This is structural dependence — it shows what
in the repository refers to this symbol, not a prediction that those things will
break.

---

## 6. Inspecting an edge

Click any edge between two boxes. The inspector shows:

- **Source** — the qualified name and kind of the calling symbol
- **Target** — the qualified name and kind of the called symbol
- **Relationship** — `CALLS`, `IMPORTS`, or `INHERITS`
- **Direction** — dependent → dependency
- **State** — `resolved`, `candidate`, or `unresolved`
- **Evidence** — the file path and line number where the reference appears
- **One factual sentence** — built only from the fields above, for example:

  > `pycartograph.graph.builder.build_graph` calls
  > `pycartograph.graph.builder._native_requested` (resolved CALLS) at
  > `src/pycartograph/graph/builder.py:34.`

For a **rollup edge** (a line that represents several recorded links between the
same two modules), the inspector says how many edges it summarises and lists
each one. It never presents a summary as a single source-level edge.

---

## 7. What the graph cannot claim

This is the most important section for learning to trust the tool.

**PyCartograph never imports or executes the code it reads.** Everything comes from
`ast` over source text. This means:

- **No runtime behavior.** The graph cannot tell you what a function returns, what
  values a variable holds, or which branch of an `if` a program takes. The edges
  record *structure*, not execution.

- **No invented purpose.** The inspector never generates a sentence like "this
  function is responsible for X" unless `X` comes from the recorded docstring.
  If there is no docstring, there is no purpose claim.

- **Unresolved and candidate edges are real.** An edge whose state is
  `unresolved` means the reference was recorded (PyCartograph saw the call or
  import in the source) but could not find a matching definition in this
  repository. It might be a third-party call, a dynamically generated name, or
  simply a name the resolver cannot trace. An `unresolved` edge is not an error
  and not a gap in the tool — it is an honest representation of what is known.

  A `candidate` edge means the name matched two or more definitions. The tool
  lists all candidates and marks each hop clearly rather than silently picking one.

- **Dynamic dispatch is not modeled.** A call through an object whose type is
  not statically known (`self.method()` on an unknown `self`, or a name looked
  up at runtime) will appear as `candidate` or `unresolved`. The resolver is
  conservative by design.

- **Third-party calls are not in the graph.** A call to `os.path.join` or
  `requests.get` appears as `unresolved` with no target. The graph models
  the in-repository structure only.

For the full list of constructs the resolver handles and skips, see
[docs/limitations.md](limitations.md).

---

## 8. Impact marks from `pycartograph impact`

When you run `pycartograph impact`, or when you open the viewer from the TUI after
a comparison, some symbols are marked with colors:

| Color | Meaning |
|---|---|
| **changed** (orange) | This symbol's source lines changed between the two revisions |
| **direct** (red) | Calls or imports the changed symbol — one hop back |
| **transitive** (amber) | Reaches the changed symbol through one or more intermediate resolved hops |
| **uncertain** (grey) | May reach the changed symbol, but through at least one candidate or unresolved edge |

No mark means the symbol is not reachable from any changed id by any recorded
path. That is *not* a guarantee of safety — it means no recorded structural
path connects it, given the resolution limits above.

To generate and view an impact graph:

```bash
pycartograph impact HEAD~1 HEAD --graph impact.json
pycartograph view impact.json --root .
```

Or, to include the whole repository graph with marks overlaid:

```bash
pycartograph impact HEAD~1 HEAD --full-graph full.json
pycartograph view full.json --root .
```

---

## 9. Troubleshooting

**Slow clone**

`--url` performs a full `git clone` on first use. If the repository is large or
the connection is slow, pre-clone it yourself:

```bash
git clone --depth 1 https://github.com/owner/name /path/to/clone
pycartograph graph --root /path/to/clone --output graph.json
```

**Missing `graph.json`**

If `pycartograph graph` exits without writing the file, check:
1. The exit message — it names the stage that failed.
2. That Python 3.11+ is active (`python --version`).
3. That the repository path exists and is readable.

**Version mismatch**

The viewer only reads version 1 graph JSON. If you see "This file is not version
1 of the graph JSON", the file was produced by a different tool or a future
version of PyCartograph. Rebuild with the installed version:

```bash
pycartograph graph --root . --output graph.json
```

**`git` not found**

`pycartograph impact` and `--url` require a `git` binary on `PATH`. Check with
`git --version`. If it is missing, install it and retry.

**GitHub authentication**

If `--url` fails on a private repository, run `pycartograph config` to save a
personal access token with `repo` scope. The token is stored at
`~/.config/pycartograph/` with `0o600` permissions and is never sent anywhere
except `api.github.com` and the target host.

---

## Related

- [docs/newcomer_walkthrough.md](newcomer_walkthrough.md) — a nine-step
  manual QA checklist and the automated browser check that covers it
- [docs/architecture.md](architecture.md) — stage contracts and dependency rules
- [docs/limitations.md](limitations.md) — the full list of constructs the
  resolver handles and skips
- [docs/CURRENT_STATE.md](CURRENT_STATE.md) — module-by-module map of the
  codebase
