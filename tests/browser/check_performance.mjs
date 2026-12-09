// Scripted browser performance checklist for the viewer (issue #33).
//
// Self-contained: builds a graph of this repository, starts the viewer, drives
// it in headless Chrome over the DevTools protocol, and verifies the viewer
// stays responsive on a real graph (~1200 symbols, ~10000 edges):
//
//   - the first paint is a module-scale overview (only packages/modules shown)
//     with the dependency-edge model still deferred (lazy load);
//   - building the edge model stays within budget;
//   - expand, select, search and return-to-overview each stay within budget;
//   - no console errors occur.
//
// It is a manual check, not part of pytest/CI, because CI has no browser.
// Exit code 0 means every check passed.
//
//   node tests/browser/check_performance.mjs
//
// Environment overrides: PYTHON (default "python"), CHROME (auto-detected),
// VIEW_PORT (default 8778), CDP_PORT (default 9334).

import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const PYTHON = process.env.PYTHON || "python";
const VIEW_PORT = process.env.VIEW_PORT || "8778";
const CDP_PORT = process.env.CDP_PORT || "9334";
const CHROME =
  process.env.CHROME ||
  ["google-chrome-stable", "google-chrome", "chromium", "chromium-browser"].find(
    (name) => spawnSync("which", [name]).status === 0,
  );

// Budgets. Generous for a loaded CI-less laptop; the point is to catch an
// order-of-magnitude regression, not to police single-millisecond noise.
const BUDGET = { edges: 200, expand: 120, select: 120, search: 120, overview: 120 };

const work = mkdtempSync(join(tmpdir(), "cg-perf-"));
const graphPath = join(work, "graph.json");
const procs = [];
const results = [];
const check = (name, ok, detail) => results.push({ name, ok: Boolean(ok), detail });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(url, tries = 40) {
  for (let i = 0; i < tries; i += 1) {
    try {
      if ((await fetch(url)).ok) return true;
    } catch {}
    await sleep(250);
  }
  return false;
}

function run(cmd, args) {
  const child = spawn(cmd, args, { stdio: ["ignore", "ignore", "inherit"] });
  procs.push(child);
  return child;
}

function stop() {
  for (const child of procs) {
    try {
      child.kill("SIGTERM");
    } catch {}
  }
}

async function main() {
  if (!CHROME) {
    console.error("No Chrome/Chromium found. Set CHROME=/path/to/chrome.");
    process.exit(2);
  }

  const built = spawnSync(
    PYTHON,
    ["-m", "pycartograph.cli", "graph", "--root", ".", "--output", graphPath],
    { stdio: "inherit" },
  );
  if (built.status !== 0 || !existsSync(graphPath)) {
    console.error("Could not build the graph. Is the pycartograph package installed?");
    process.exit(2);
  }

  run(PYTHON, ["-m", "pycartograph.cli", "view", graphPath, "--root", ".", "--port", VIEW_PORT]);
  run(CHROME, [
    "--headless=new",
    "--disable-gpu",
    "--no-sandbox",
    `--remote-debugging-port=${CDP_PORT}`,
    `--user-data-dir=${join(work, "chrome")}`,
    "about:blank",
  ]);

  const base = `http://127.0.0.1:${VIEW_PORT}`;
  if (!(await waitFor(`${base}/capabilities.json`))) throw new Error("viewer did not start");
  if (!(await waitFor(`http://127.0.0.1:${CDP_PORT}/json`))) throw new Error("chrome did not start");

  const pages = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json`)).json();
  const page = pages.find((p) => p.type === "page");
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  let id = 0;
  const waiting = new Map();
  const errors = [];
  ws.addEventListener("message", (e) => {
    const m = JSON.parse(e.data);
    if (m.id && waiting.has(m.id)) {
      waiting.get(m.id)(m);
      waiting.delete(m.id);
    }
    if (m.method === "Runtime.exceptionThrown") {
      errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
    }
  });
  await new Promise((r) => ws.addEventListener("open", r));
  const send = (method, params = {}) =>
    new Promise((r) => {
      const i = (id += 1);
      waiting.set(i, r);
      ws.send(JSON.stringify({ id: i, method, params }));
    });
  const ev = async (expr) => {
    const r = await send("Runtime.evaluate", {
      expression: `(${expr})()`,
      returnByValue: true,
      awaitPromise: true,
    });
    if (r.result.exceptionDetails)
      throw new Error(r.result.exceptionDetails.exception?.description || "eval failed");
    return r.result.result.value;
  };

  await send("Runtime.enable");
  await send("Page.enable");
  await send("Page.navigate", { url: `${base}/` });

  // Observe the first paint as early as possible: the overview should be on
  // screen while the edge model is still deferred.
  let firstPaint = { bodies: 0, linksReady: true, moduleScale: false };
  for (let i = 0; i < 80; i += 1) {
    firstPaint = await ev(`() => {
      if (typeof bodies === "undefined" || !bodies) return { bodies: 0, linksReady: true, moduleScale: false };
      const kinds = [...bodies.values()].map((b) => b.kind);
      return {
        bodies: bodies.size,
        linksReady,
        moduleScale: kinds.length > 0 && kinds.every((k) => k === "root" || k === "package" || k === "module"),
      };
    }`);
    if (firstPaint.bodies > 0) break;
    await sleep(20);
  }
  check("first paint shows a module-scale overview", firstPaint.bodies > 0 && firstPaint.moduleScale,
    `${firstPaint.bodies} bodies`);
  check("edge model is deferred at first paint (lazy)", firstPaint.linksReady === false);

  // Edge-model build cost (what the lazy path keeps off first paint).
  const edges = await ev(`() => {
    const s = performance.now();
    const l = dependencyLinks(pendingGraph.nodes, pendingGraph.edges);
    return { ms: performance.now() - s, count: l.length };
  }`);
  check(`edge model builds within ${BUDGET.edges}ms`, edges.ms <= BUDGET.edges,
    `${edges.ms.toFixed(1)}ms for ${edges.count} links`);

  await sleep(800); // let the idle hydrate run
  const hydrated = await ev(`() => linksReady`);
  check("edge model hydrates after first paint", hydrated === true);

  // Interaction latency.
  const timings = await ev(`() => {
    const t = {};
    const mod = [...bodies.values()].find((b) => b.kind === "module" && canExpand(b.treeId));
    let s = performance.now();
    if (mod) toggle(mod.treeId);
    t.expand = performance.now() - s;

    const leaf = [...symbols.values()].find((n) => n.kind === "function" || n.kind === "method");
    s = performance.now();
    if (leaf) { reveal(leaf.id); select(leaf.id); }
    t.select = performance.now() - s;

    s = performance.now();
    search.value = "node";
    search.dispatchEvent(new Event("input"));
    t.search = performance.now() - s;

    s = performance.now();
    collapseAll();
    t.overview = performance.now() - s;
    return t;
  }`);
  for (const key of ["expand", "select", "search", "overview"]) {
    check(`${key} within ${BUDGET[key]}ms`, timings[key] <= BUDGET[key], `${timings[key].toFixed(1)}ms`);
  }

  check("no console errors", errors.length === 0, errors.join("; "));

  console.log(
    `\nmeasured: edges ${edges.ms.toFixed(1)}ms, expand ${timings.expand.toFixed(1)}ms, ` +
      `select ${timings.select.toFixed(1)}ms, search ${timings.search.toFixed(1)}ms, ` +
      `overview ${timings.overview.toFixed(1)}ms`,
  );
  ws.close();
}

main()
  .catch((err) => {
    check("harness ran without throwing", false, String(err && err.message));
  })
  .finally(() => {
    stop();
    let failed = 0;
    for (const r of results) {
      if (!r.ok) failed += 1;
      console.log(`${r.ok ? "PASS" : "FAIL"}  ${r.name}${r.detail ? `  (${r.detail})` : ""}`);
    }
    console.log(`\n${results.length - failed}/${results.length} checks passed`);
    process.exit(failed === 0 ? 0 : 1);
  });
