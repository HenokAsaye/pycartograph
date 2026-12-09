# Newcomer learning walkthrough

The release gate for the "Repository learning platform" milestone. It proves a
newcomer can learn PyCartograph *using PyCartograph itself*: open the repository in
the viewer, follow one recorded path end to end, and read the source behind it,
without ever seeing invented explanations or getting lost.

Work through the nine steps below by hand against PyCartograph's own graph before a
release. Every step also has automated coverage (last column) so regressions are
caught between manual passes; run that with:

```
node tests/browser/check_newcomer_walkthrough.mjs
```

The script builds a graph of this repository, serves it with `--root .` so
source is available, drives the viewer in headless Chrome, and asserts each step
in order. Exit code `0` means the whole walk passed.

## Setup

```
pycartograph graph --root . --output graph.json
pycartograph view graph.json --root .
```

Open the printed URL. `--root .` is what lets the source pane read files in
step 7; without it, step 7 shows a recorded location instead of the code.

## Walkthrough

| # | Step | What you should see | Automated check |
|---|------|---------------------|-----------------|
| 1 | Open the overview | Modules and packages only — not all ~1200 symbols at once | `check_newcomer_walkthrough.mjs` step 1 |
| 2 | Start the startup journey | The journey begins at a recorded entry point (a `__main__` guard), not an arbitrary symbol | step 2 |
| 3 | Follow a resolved call hop | At least one hop marked a fact (`resolved CALLS`) with a `path:line` under it; candidate hops are labelled guesses | step 3 |
| 4 | Open the `builder` module | Its internal symbols appear, including `build_graph` | step 4 |
| 5 | Search `build_graph` | It is the top hit; selecting it centres the graph on it and shows its neighborhood | step 5 |
| 6 | Inspect a CALLS edge | One factual sentence built only from the edge, plus source, target, direction, state, and a `path:line` location — no invented purpose text | step 6 |
| 7 | Open source at the span | The source pane shows the recorded file with the symbol's lines highlighted | step 7 |
| 8 | Return to the overview | Collapsing drops back to the module-scale map; you are not lost among leaves | step 8 |
| 9 | Use Back | Inside a journey, Back restores the previous selection | step 9 |
| 10 | Walk it again without a mouse | Tab reaches every control; `/` focuses search, arrows move the results, Enter selects; arrow keys walk the tree; `[`/`]` and digit keys drive the journey; Escape backs out — all nine steps complete by keyboard alone, with each selection announced | `check_keyboard_a11y.mjs` |

## Robustness contracts

These are not steps a newcomer takes, but they protect the walk from breaking
silently. They are checked by the same script and by pytest.

| Contract | Where it is proven |
|----------|--------------------|
| A non-version-1 or structurally broken graph is refused with a plain message, not a crash | `check_newcomer_walkthrough.mjs` (client) and `tests/unit/test_graph_builder.py::test_json_rejects_a_broken_graph` (server) |
| The viewer never imports the analysis pipeline (the page stays a pure reader) | `tests/unit/test_view.py::test_the_viewer_does_not_import_the_pipeline` |
| First paint is a module-only overview with the edge model deferred | `tests/browser/check_performance.mjs` |
| Search, trail, path, journey and edge controls carry screen-reader names and certainty is text, not colour alone | `tests/browser/check_keyboard_a11y.mjs` |
| `prefers-reduced-motion` is honoured and phone tap targets are ≥ 44px | `tests/browser/check_keyboard_a11y.mjs` (checks 7–8) |

## Requirements

The `pycartograph` package installed in the active environment and a
Chrome/Chromium binary. Overrides for the script: `PYTHON`, `CHROME`,
`VIEW_PORT`, `CDP_PORT`.
