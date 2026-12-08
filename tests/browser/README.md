# Browser checks

Manual, browser-driven checklists for the viewer. They are not part of pytest
or CI (CI has no browser); run them by hand when changing the viewer.

## Guided journeys (issue #31)

```
node tests/browser/check_journeys.mjs
```

It builds a graph of this repository, starts `changegraph view` with `--root .`,
drives the page in headless Chrome over the DevTools protocol, and verifies:

- the **Application startup** journey begins at an entry point and walks at
  least two resolved call hops, each backed by `path:line` evidence;
- the breadcrumb records every step and Back/Forward move one step;
- a dead end states a specific reason and offers alternative journeys the graph
  supports;
- the **Who depends on this** journey shows only incoming relations;
- no console errors occur.

Requirements: the `changegraph` package installed in the active environment and
a Chrome/Chromium binary. Overrides: `PYTHON`, `CHROME`, `VIEW_PORT`, `CDP_PORT`.
Exit code `0` means every check passed.

## Performance and lazy loading (issue #33)

```
node tests/browser/check_performance.mjs
```

On this repository's own graph (~1200 symbols, ~10000 edges) it verifies:

- the first paint is a module-scale overview (only packages/modules), with the
  dependency-edge model still deferred — it is not built on the first-paint
  path;
- the edge model builds within budget and hydrates after first paint;
- expand, select, search and return-to-overview each stay within budget;
- no console errors occur.

### Performance budget

Interactions must stay well under one animation frame of blocking work. The
budgets the check enforces (generous, to catch order-of-magnitude regressions
rather than millisecond noise): edge-model build ≤ 200 ms; expand, select,
search and overview-return ≤ 120 ms each. Typical measured values on this graph
are single-digit milliseconds (edge model ~5 ms, interactions ~3–5 ms). The
overview draws only module-scale nodes, per-parent children are capped at a
`SHOW_STEP` block with a "show more" control, and `prefers-reduced-motion` turns
off camera and layout animation.

## Edge inspector (issue #35)

```
node tests/browser/check_edge_inspector.mjs
```

It opens the tree until relationship edges form, then verifies:

- a single recorded edge shows the qualified source and target symbols and one
  factual sentence built only from the edge and its `path:line` evidence;
- a rollup states how many edges it summarises, is labelled a summary rather
  than one edge, and lists its contributing edges;
- no invented "purpose" text appears anywhere in the inspector;
- selecting an edge highlights it;
- the **Calls only** quick preset narrows the filters to `CALLS`, is shown as
  pressed, names itself in the context bar, and clears when clicked again;
- no console errors occur.
