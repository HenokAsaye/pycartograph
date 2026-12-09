# Browser checks

Manual, browser-driven checklists for the viewer. They are not part of pytest
or CI (CI has no browser); run them by hand when changing the viewer.

## Guided journeys (issue #31)

```
node tests/browser/check_journeys.mjs
```

It builds a graph of this repository, starts `pycartograph view` with `--root .`,
drives the page in headless Chrome over the DevTools protocol, and verifies:

- the **Application startup** journey begins at an entry point and walks at
  least two resolved call hops, each backed by `path:line` evidence;
- the breadcrumb records every step and Back/Forward move one step;
- a dead end states a specific reason and offers alternative journeys the graph
  supports;
- the **Who depends on this** journey shows only incoming relations;
- no console errors occur.

Requirements: the `pycartograph` package installed in the active environment and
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

## Newcomer walkthrough (issue #36)

```
node tests/browser/check_newcomer_walkthrough.mjs
```

The release gate for the "Repository learning platform" milestone. It walks the
nine steps of [docs/newcomer_walkthrough.md](../../docs/newcomer_walkthrough.md),
in order, on PyCartograph's own graph, failing with the specific step name if any
link breaks:

- the overview shows modules, not every symbol;
- the startup journey begins at a recorded entry point and follows at least one
  resolved call hop backed by evidence;
- opening the `builder` module reveals its internal symbols;
- searching `build_graph` selects it and lands on its neighborhood;
- inspecting a CALLS edge gives a factual explanation with a `path:line`;
- the source pane opens at the symbol's recorded span;
- returning to the overview restores the module-scale map;
- Back inside a journey restores the prior selection;
- a non-version-1 or structurally broken graph is refused with a plain message
  instead of crashing, and no console errors occur.

## Keyboard and accessibility (issue #39)

```
node tests/browser/check_keyboard_a11y.mjs
```

It proves the viewer is usable without a mouse and never carries status by
colour alone. On PyCartograph's own graph it verifies:

- the search box is an ARIA combobox whose `aria-expanded` tracks the results
  list, whose options carry `role="option"`, and whose keyboard cursor moves
  `aria-activedescendant`/`aria-selected`;
- `/` focuses search and Escape clears it, from real key events (no mouse);
- inspector crumbs, context-bar path segments and the journey trail carry
  accessible names and mark the current step with `aria-current`;
- journey hop buttons name their symbol, relation and certainty in one label;
- an edge's certainty is written as a word (resolved/candidate), not drawn only
  as a line style;
- `prefers-reduced-motion` removes the inspector entrance animation;
- phone-width tap targets are at least 44px;
- no console errors occur.

Requirements and overrides are the same as the other checks. Defaults here are
`VIEW_PORT=8781`, `CDP_PORT=9337`, so it can run alongside the walkthrough.

## Understand this change: impact marks and journey (issue #40)

```
node tests/browser/check_impact_journey.mjs
```

Builds a real impact graph by comparing two commits of this repository (so
every mark class — changed, direct, transitive, uncertain — is backed by an
actual recorded edge, not a fixture), then verifies:

- loading an impact graph highlights changed symbols without drawing every
  symbol at once, and the recorded wave auto-plays from the marks;
- the wave panel's "Walk through it" button starts the **Understand this
  change** journey at a changed (hop 0) symbol;
- walking forward follows the same hit map that paints the wave (`impact.hits`)
  outward through direct, transitive and uncertain reach, and every hop's
  certainty tag matches its mark class — an uncertain hop is shown as a guess,
  never dressed up as resolved;
- inspector copy for a marked symbol states the mark comes from comparing two
  revisions and is not a runtime guarantee;
- the overview's "Only symbols with a recorded mark" filter — reusing the
  search/matches list — shows only marked symbols, each with its mark badge,
  and closes again once unchecked with no query typed;
- no console errors occur.

Requirements and overrides are the same as the other checks. Defaults here are
`VIEW_PORT=8782`, `CDP_PORT=9338`.
