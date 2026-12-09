// Scripted browser walkthrough for the newcomer learning path (issue #36).
//
// This is the release gate for the "Repository learning platform" milestone:
// it proves a newcomer can learn PyCartograph *using PyCartograph itself*. It builds
// a graph of this repository, starts the viewer with --root so source is
// served, drives it in headless Chrome over the DevTools protocol, and walks
// the nine steps of the checklist in docs/newcomer_walkthrough.md, in order,
// failing with the specific step name if any link in the chain breaks:
//
//   1. the overview shows modules, not every symbol;
//   2. the startup journey begins at a recorded entry point;
//   3. it follows at least one resolved call hop backed by evidence;
//   4. opening the `builder` module reveals its internal symbols;
//   5. searching `build_graph` selects it and lands on its neighborhood;
//   6. inspecting a CALLS edge gives a factual explanation with a location;
//   7. the source pane opens at the symbol's recorded span;
//   8. returning to the overview restores the module-scale map;
//   9. Back inside a journey restores the prior selection.
//
// It then checks two robustness contracts the checklist calls out: the client
// refuses a non-version-1 graph with a plain message instead of crashing, and
// refuses a structurally broken one the same way.
//
// It is a manual check, not part of pytest/CI, because CI has no browser.
// Exit code 0 means every check passed.
//
//   node tests/browser/check_newcomer_walkthrough.mjs
//
// Environment overrides: PYTHON (default "python"), CHROME (auto-detected),
// VIEW_PORT (default 8780), CDP_PORT (default 9336).

import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const PYTHON = process.env.PYTHON || "python";
const VIEW_PORT = process.env.VIEW_PORT || "8780";
const CDP_PORT = process.env.CDP_PORT || "9336";
const CHROME =
  process.env.CHROME ||
  ["google-chrome-stable", "google-chrome", "chromium", "chromium-browser"].find(
    (name) => spawnSync("which", [name]).status === 0,
  );

// The symbols the walkthrough steers towards. They live in this repository, so
// the check is specific to PyCartograph's own graph by design.
const BUILDER_MODULE = "pycartograph.graph.builder";
const BUILD_GRAPH = "pycartograph.graph.builder.build_graph";

const work = mkdtempSync(join(tmpdir(), "cg-walk-"));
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

  // Wait for the graph to load, and locate the two symbols the walk steers to.
  let ids = null;
  for (let i = 0; i < 120; i += 1) {
    ids = await ev(`() => {
      if (typeof tree === "undefined" || !tree || symbols.size === 0) return null;
      const byQN = (qn) => [...symbols.values()].find((n) => n.qualified_name === qn);
      const mod = byQN(${JSON.stringify(BUILDER_MODULE)});
      const fn = byQN(${JSON.stringify(BUILD_GRAPH)});
      return { module: mod ? mod.id : "", fn: fn ? fn.id : "", fnLine: fn ? fn.start_line : null };
    }`);
    if (ids) break;
    await sleep(25);
  }
  if (!ids || !ids.module || !ids.fn) {
    check("the builder module and build_graph exist in the graph", false,
      ids ? `module=${ids.module} fn=${ids.fn}` : "graph did not load");
    throw new Error("could not find the walkthrough's target symbols");
  }

  // Step 1 — the overview shows module-scale nodes, not every symbol.
  const overview = await ev(`() => {
    const kinds = [...bodies.values()].map((b) => b.kind);
    return {
      bodies: bodies.size,
      moduleScale: kinds.length > 0 && kinds.every((k) => k === "root" || k === "package" || k === "module"),
      symbols: symbols.size,
    };
  }`);
  check("1. overview shows modules, not all symbols",
    overview.moduleScale && overview.bodies < overview.symbols,
    `${overview.bodies} bodies for ${overview.symbols} symbols`);

  // Step 2 — the startup journey begins at a recorded entry point.
  const start = await ev(`() => {
    ensureLinks();
    startJourney("startup");
    const first = journey && journey.type === "startup" ? journey.stack[0] : null;
    return { ok: !!first, entry: !!(first && symbols.get(first.id)?.is_entrypoint) };
  }`);
  check("2. startup journey begins at an entry point", start.ok && start.entry);

  // Step 3 — follow at least one resolved call hop backed by evidence.
  const hops = await ev(`() => {
    let resolved = 0;
    for (let i = 0; i < 4; i += 1) {
      const fact = journeyHopButtons.find(
        (b) => b.querySelector(".tag.fact") && b.querySelector(".hop-rel")?.textContent === "calls",
      );
      if (!fact) break;
      fact.click();
      const via = journey.stack[journey.stack.length - 1].via;
      if (via?.state === "resolved" && via.evidence && via.evidence.path) resolved += 1;
    }
    return resolved;
  }`);
  check("3. follows a resolved call hop with evidence", hops >= 1, `${hops} resolved hops`);

  // Step 4 — opening the builder module reveals its internal symbols.
  const opened = await ev(`() => {
    endJourney();
    collapseAll();
    reveal(${JSON.stringify(ids.module)});
    expand(${JSON.stringify(ids.module)});
    reveal(${JSON.stringify(ids.fn)});
    const inside = tree.get(${JSON.stringify(ids.module)}).children.length;
    return { expanded: expanded.has(${JSON.stringify(ids.module)}), inside, fnVisible: !!bodyFor(${JSON.stringify(ids.fn)}) };
  }`);
  check("4. opening the builder module shows its internal symbols",
    opened.expanded && opened.inside > 0 && opened.fnVisible,
    `${opened.inside} symbols inside, build_graph visible=${opened.fnVisible}`);

  // Step 5 — searching build_graph selects it and lands on its neighborhood.
  const found = await ev(`() => {
    applySearch("build_graph");
    const top = searchHits[0];
    pickHit(${JSON.stringify(ids.fn)});
    const incident = links.filter((l) => l.source === ${JSON.stringify(ids.fn)} || l.target === ${JSON.stringify(ids.fn)});
    return {
      topId: top ? top.id : "",
      selected,
      neighbors: incident.length,
    };
  }`);
  check("5. searching build_graph finds it as the top hit",
    found.topId === ids.fn, found.topId || "no hit");
  check("5. picking the hit selects it and lands on its neighborhood",
    found.selected === ids.fn && found.neighbors > 0,
    `selected=${found.selected} neighbors=${found.neighbors}`);

  // Step 6 — inspecting a CALLS edge gives a factual explanation with a location.
  const edge = await ev(`() => {
    reveal(${JSON.stringify(ids.fn)});
    const callEdge =
      edges.find((e) => e.kind === "CALLS" && (e.a === bodyFor(${JSON.stringify(ids.fn)})?.id || e.b === bodyFor(${JSON.stringify(ids.fn)})?.id)) ||
      edges.find((e) => e.kind === "CALLS");
    if (!callEdge) return null;
    showEdge(callEdge);
    const say = document.querySelector("#edge-say");
    const fields = document.querySelector("#detail-fields").textContent;
    return { say: say.textContent, sayHidden: say.hidden, fields, hasLocation: /:\\d+/.test(fields) };
  }`);
  check("6. a CALLS edge gives a factual explanation",
    !!edge && !edge.sayHidden && /\bcall(s|ed)?\b/i.test(edge.say),
    edge && edge.say);
  check("6. the CALLS edge names a path:line location",
    !!edge && edge.hasLocation, edge && edge.fields);

  // Step 7 — the source pane opens at the symbol's recorded span.
  const source = await ev(`() => {
    focusOn(${JSON.stringify(ids.fn)});
    const panel = document.querySelector("#source");
    const hot = [...document.querySelectorAll("#source-code .row.hot .no")].map((n) => n.textContent);
    return {
      enabled: sourceEnabled,
      panelShown: !panel.hidden,
      path: document.querySelector("#source-path").textContent,
      hotLines: hot,
    };
  }`);
  check("7. the source pane opens at the recorded span",
    source.enabled && source.panelShown && source.hotLines.includes(String(ids.fnLine)),
    `path=${source.path} hot=${source.hotLines.join(",")} want line ${ids.fnLine}`);

  // Step 8 — returning to the overview restores the module-scale map. The
  // builder module is still open from the steps above, so leaf symbols are on
  // screen; collapsing drops back to a map of only modules and packages.
  const home = await ev(`() => {
    const before = bodies.size;
    const leavesBefore = [...bodies.values()].some((b) => b.kind !== "root" && b.kind !== "package" && b.kind !== "module");
    collapseAll();
    const kinds = [...bodies.values()].map((b) => b.kind);
    return {
      before,
      leavesBefore,
      after: bodies.size,
      moduleScale: kinds.length > 0 && kinds.every((k) => k === "root" || k === "package" || k === "module"),
    };
  }`);
  check("8. returning to the overview restores the module map",
    home.leavesBefore && home.moduleScale && home.after < home.before,
    `${home.before} bodies with leaves -> ${home.after} module-scale bodies`);

  // Step 9 — Back inside a journey restores the prior selection.
  const back = await ev(`() => {
    startJourney("startup");
    const fact = journeyHopButtons.find(
      (b) => b.querySelector(".tag.fact") && b.querySelector(".hop-rel")?.textContent === "calls",
    );
    if (!fact) return null;
    fact.click();
    const afterHop = selected;
    const prior = journey.stack[journey.stack.length - 2].id;
    journeyBack();
    return { afterHop, prior, afterBack: selected };
  }`);
  check("9. Back restores the prior selection",
    !!back && back.afterBack === back.prior && back.afterBack !== back.afterHop,
    back ? `${back.afterHop} -> ${back.afterBack}` : "no call hop to step back from");

  // Robustness — the client refuses a non-version-1 graph without crashing.
  const refusal = await ev(`() => {
    const wrongVersion = readGraph({ version: 2, nodes: [], edges: [] });
    const brokenShape = readGraph({ version: 1, nodes: "x", edges: [] });
    load({ version: 2, nodes: [], edges: [] }, "bad.json", generation);
    const sheet = document.querySelector("#sheet");
    return {
      wrongVersion,
      brokenShape,
      sheetText: document.querySelector("#sheet-text").textContent,
      sheetShown: !sheet.hidden,
      failed: sheet.classList.contains("failed"),
    };
  }`);
  check("version refusal: a non-version-1 graph is refused by contract",
    typeof refusal.wrongVersion === "string" && refusal.wrongVersion.includes("version 1"),
    refusal.wrongVersion);
  check("version refusal: a broken graph shape is refused by contract",
    typeof refusal.brokenShape === "string" && refusal.brokenShape.includes("graph JSON"),
    refusal.brokenShape);
  check("version refusal: the viewer shows the refusal instead of crashing",
    refusal.sheetShown && refusal.failed && refusal.sheetText.includes("version 1"),
    refusal.sheetText);

  check("no console errors", errors.length === 0, errors.join("; "));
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
