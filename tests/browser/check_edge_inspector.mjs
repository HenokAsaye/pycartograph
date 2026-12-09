// Scripted browser checklist for the edge inspector (issue #35).
//
// Self-contained: builds a graph of this repository, starts the viewer, drives
// it in headless Chrome over the DevTools protocol, and verifies that clicking
// a relationship explains it honestly:
//
//   - a single recorded edge shows the qualified symbols it connects and one
//     factual sentence built only from the edge and its evidence;
//   - a rollup of several edges says plainly how many it stands for and lists
//     the contributing edges, so it never reads as one source-level edge;
//   - no invented "purpose" text appears anywhere in the inspector;
//   - selecting an edge highlights it (pickedEdge + focusEdges);
//   - a quick preset narrows the filters and names itself in the context bar.
//
// It is a manual check, not part of pytest/CI, because CI has no browser.
// Exit code 0 means every check passed.
//
//   node tests/browser/check_edge_inspector.mjs
//
// Environment overrides: PYTHON (default "python"), CHROME (auto-detected),
// VIEW_PORT (default 8779), CDP_PORT (default 9335).

import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const PYTHON = process.env.PYTHON || "python";
const VIEW_PORT = process.env.VIEW_PORT || "8779";
const CDP_PORT = process.env.CDP_PORT || "9335";
const CHROME =
  process.env.CHROME ||
  ["google-chrome-stable", "google-chrome", "chromium", "chromium-browser"].find(
    (name) => spawnSync("which", [name]).status === 0,
  );

// Phrases that would mean the inspector invented a reason for an edge. The
// graph records structure and evidence, never intent, so none may appear.
const FABRICATION = ["in order to", "so that", "responsible for", "is used to", "to construct", "purpose of"];

const work = mkdtempSync(join(tmpdir(), "cg-edge-"));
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

  // Wait for the graph, then open the tree far enough that real relationship
  // edges form between on-screen nodes.
  let ready = 0;
  for (let i = 0; i < 100; i += 1) {
    ready = await ev(`() => (typeof tree !== "undefined" && tree ? symbols.size : 0)`);
    if (ready > 0) break;
    await sleep(20);
  }
  const edgeCount = await ev(`() => {
    ensureLinks();
    for (let i = 0; i < 6; i += 1) expandLevel();
    return edges.length;
  }`);
  check("graph loads and relationship edges form", ready > 0 && edgeCount > 0,
    `${ready} symbols, ${edgeCount} on-screen edges`);

  const shape = await ev(`() => ({
    single: edges.some((e) => e.count === 1),
    rollup: edges.some((e) => e.count > 1),
  })`);
  check("both a single edge and a rollup exist to test", shape.single && shape.rollup,
    `single=${shape.single} rollup=${shape.rollup}`);

  // --- A single recorded edge ---
  const single = await ev(`() => {
    const e = edges.find((x) => x.count === 1);
    if (!e) return null;
    showEdge(e);
    const link = e.links[0];
    const srcQN = (symbols.get(link.source) || {}).qualified_name || "";
    const tgtQN = (symbols.get(link.target) || {}).qualified_name || "";
    const say = document.querySelector("#edge-say");
    return {
      sayHidden: say.hidden,
      sayText: say.textContent,
      kindText: document.querySelector("#detail-kind").textContent,
      fields: document.querySelector("#detail-fields").textContent,
      relations: document.querySelector("#relations").textContent.trim(),
      srcQN, tgtQN,
      state: link.state,
      highlighted: !!pickedEdge && pickedEdge.key === e.key && !!focusEdges && focusEdges.has(e.key),
    };
  }`);
  check("single edge shows the qualified source and target",
    !!single && single.fields.includes(single.srcQN) && single.fields.includes(single.tgtQN),
    single ? `${single.srcQN} → ${single.tgtQN}` : "no single edge");
  check("single edge shows one factual sentence",
    !!single && !single.sayHidden &&
      single.sayText.includes(single.srcQN) && single.sayText.includes(single.tgtQN) &&
      single.sayText.includes(single.state === "candidate" ? "candidate" : "resolved"),
    single && single.sayText);
  check("single edge is labelled as one edge, not a rollup",
    !!single && single.kindText.includes("one recorded edge") && single.relations === "",
    single && single.kindText);
  check("selecting a single edge highlights it", !!single && single.highlighted);

  // --- A rollup of several edges ---
  const rollup = await ev(`() => {
    const e = edges.find((x) => x.count > 1);
    if (!e) return null;
    showEdge(e);
    return {
      count: e.count,
      sayText: document.querySelector("#edge-say").textContent,
      kindText: document.querySelector("#detail-kind").textContent,
      contribRows: document.querySelectorAll("#relations .evidence li").length,
    };
  }`);
  check("rollup says how many edges it summarises",
    !!rollup && rollup.sayText.includes(`summarises ${rollup.count}`) && rollup.sayText.includes("not a single edge"),
    rollup && rollup.sayText);
  check("rollup is labelled as a summary, not one edge",
    !!rollup && rollup.kindText.includes("summarises"),
    rollup && rollup.kindText);
  check("rollup lists its contributing edges",
    !!rollup && rollup.contribRows >= 1,
    rollup && `${rollup.contribRows} rows`);

  // --- No invented purpose text anywhere in the inspector ---
  const inspectorText = await ev(`() => document.querySelector("#inspector").textContent.toLowerCase()`);
  const invented = FABRICATION.filter((phrase) => inspectorText.includes(phrase));
  check("no fabricated purpose text in the inspector", invented.length === 0, invented.join(", "));

  // --- Quick preset, visible in the context bar ---
  const preset = await ev(`() => {
    clearSelection();
    applyPreset("calls");
    const out = {
      active: detectPreset(),
      pressed: document.querySelector('#presets button[data-preset="calls"]').getAttribute("aria-pressed"),
      bar: document.querySelector("#where-filters").textContent,
      kinds: [...filters.kinds],
    };
    applyPreset("calls"); // toggling the active preset clears it
    out.clearedActive = detectPreset();
    return out;
  }`);
  check("calls-only preset narrows filters to CALLS",
    !!preset && preset.active === "calls" && preset.kinds.length === 1 && preset.kinds[0] === "CALLS",
    preset && preset.kinds.join(","));
  check("active preset is pressed and named in the context bar",
    !!preset && preset.pressed === "true" && preset.bar.includes("Calls only"),
    preset && preset.bar);
  check("clicking the active preset clears it", !!preset && preset.clearedActive === null);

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
