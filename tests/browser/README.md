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
