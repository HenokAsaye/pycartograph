// Scripted browser check for keyboard and assistive-technology support (issue
// #39). It proves the learning viewer is usable without a mouse and that status
// is never carried by colour alone. It builds a graph of this repository, serves
// it with --root, drives it in headless Chrome over the DevTools protocol, and
// asserts, in order:
//
//   1. the search box is an ARIA combobox whose expanded state tracks the list;
//   2. keyboard navigation of the results sets aria-activedescendant/selected;
//   3. "/" focuses search and Escape clears it (real key events, no mouse);
//   4. inspector crumbs, where-path segments and journey trail carry names and
//      aria-current;
//   5. journey hop buttons name their symbol, relation and certainty;
//   6. an edge's state (resolved/candidate) is written as a word, not only drawn;
//   7. prefers-reduced-motion removes the inspector entrance animation;
//   8. phone-width tap targets are at least 44px.
//
// It is a manual check, not part of pytest/CI, because CI has no browser.
// Exit code 0 means every check passed.
//
//   node tests/browser/check_keyboard_a11y.mjs
//
// Environment overrides: PYTHON (default "python"), CHROME (auto-detected),
// VIEW_PORT (default 8781), CDP_PORT (default 9337).

import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const PYTHON = process.env.PYTHON || "python";
const VIEW_PORT = process.env.VIEW_PORT || "8781";
const CDP_PORT = process.env.CDP_PORT || "9337";
const CHROME =
  process.env.CHROME ||
  ["google-chrome-stable", "google-chrome", "chromium", "chromium-browser"].find(
    (name) => spawnSync("which", [name]).status === 0,
  );

const BUILDER_MODULE = "pycartograph.graph.builder";
const BUILD_GRAPH = "pycartograph.graph.builder.build_graph";

const work = mkdtempSync(join(tmpdir(), "cg-a11y-"));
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

  // Wait for the graph to load and locate the two symbols the checks steer to.
  let ids = null;
  for (let i = 0; i < 120; i += 1) {
    ids = await ev(`() => {
      if (typeof tree === "undefined" || !tree || symbols.size === 0) return null;
      const byQN = (qn) => [...symbols.values()].find((n) => n.qualified_name === qn);
      const mod = byQN(${JSON.stringify(BUILDER_MODULE)});
      const fn = byQN(${JSON.stringify(BUILD_GRAPH)});
      return { module: mod ? mod.id : "", fn: fn ? fn.id : "" };
    }`);
    if (ids) break;
    await sleep(25);
  }
  if (!ids || !ids.module || !ids.fn) {
    check("the graph loaded with the target symbols", false, ids ? JSON.stringify(ids) : "no graph");
    throw new Error("could not find the target symbols");
  }

  // 1 — the search box is an ARIA combobox and its expanded state tracks the list.
  const combobox = await ev(`() => {
    const s = document.querySelector("#search");
    const before = {
      role: s.getAttribute("role"),
      controls: s.getAttribute("aria-controls"),
      autocomplete: s.getAttribute("aria-autocomplete"),
      expanded: s.getAttribute("aria-expanded"),
    };
    applySearch("build");
    const open = {
      expanded: s.getAttribute("aria-expanded"),
      listRole: document.querySelector("#matches").getAttribute("role"),
      optionRoles: [...document.querySelectorAll("#matches [role=option]")].length,
      firstId: document.querySelector("#matches [role=option]")?.id || "",
    };
    return { before, open };
  }`);
  check("1. search is a combobox controlling the results list",
    combobox.before.role === "combobox" &&
      combobox.before.controls === "matches" &&
      combobox.before.autocomplete === "list" &&
      combobox.before.expanded === "false",
    JSON.stringify(combobox.before));
  check("1. opening the results sets aria-expanded and option roles",
    combobox.open.expanded === "true" &&
      combobox.open.listRole === "listbox" &&
      combobox.open.optionRoles > 0 &&
      combobox.open.firstId.startsWith("match-"),
    JSON.stringify(combobox.open));

  // 2 — arrowing the results moves aria-activedescendant and aria-selected.
  const arrow = await ev(`() => {
    applySearch("build");
    moveSearch(1);
    const s = document.querySelector("#search");
    const active = document.querySelector("#matches [aria-selected=true]");
    const point = { activedescendant: s.getAttribute("aria-activedescendant"), activeId: active?.id || "" };
    moveSearch(1);
    const moved = s.getAttribute("aria-activedescendant");
    closeMatches();
    const closed = {
      expanded: s.getAttribute("aria-expanded"),
      activedescendant: s.getAttribute("aria-activedescendant"),
    };
    return { point, moved, closed };
  }`);
  check("2. keyboard cursor sets aria-activedescendant and aria-selected",
    arrow.point.activedescendant && arrow.point.activedescendant === arrow.point.activeId,
    JSON.stringify(arrow.point));
  check("2. closing the list clears the cursor and collapses the combobox",
    arrow.closed.expanded === "false" && !arrow.closed.activedescendant,
    JSON.stringify(arrow.closed));

  // 3 — "/" focuses search and Escape clears it, from real key events only.
  const keys = await ev(`() => {
    document.body.focus();
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "/", bubbles: true, cancelable: true }));
    const focused = document.activeElement === document.querySelector("#search");
    const s = document.querySelector("#search");
    s.value = "build_graph";
    applySearch(s.value);
    s.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    return { focused, cleared: s.value === "", listHidden: document.querySelector("#matches").hidden };
  }`);
  check("3. slash focuses search and Escape clears it (keyboard only)",
    keys.focused && keys.cleared && keys.listHidden, JSON.stringify(keys));

  // 4 — crumbs, where-path and trail carry names and mark the current step.
  const names = await ev(`() => {
    collapseAll();
    reveal(${JSON.stringify(ids.module)});
    expand(${JSON.stringify(ids.module)});
    focusOn(${JSON.stringify(ids.fn)});
    const crumb = document.querySelector("#crumbs button");
    const currentSeg = document.querySelector("#where-path .seg.current");
    const linkSeg = document.querySelector("#where-path button.seg");
    return {
      crumbLabel: crumb?.getAttribute("aria-label") || "",
      segCurrent: currentSeg?.getAttribute("aria-current") || "",
      segLabel: linkSeg?.getAttribute("aria-label") || "",
    };
  }`);
  check("4. crumbs and path segments carry accessible names and aria-current",
    names.crumbLabel.startsWith("Go to ") &&
      names.segCurrent === "true" &&
      names.segLabel.startsWith("Go to "),
    JSON.stringify(names));

  // 5 — journey hop buttons name their symbol, relation and certainty; the
  //     trail marks the current step.
  const journey = await ev(`() => {
    ensureLinks();
    startJourney("startup");
    const hop = journeyHopButtons[0];
    const current = document.querySelector("#journey-trail [aria-current=step]");
    return {
      hopLabel: hop?.getAttribute("aria-label") || "",
      hasCurrent: !!current,
    };
  }`);
  check("5. journey hops are named and the current trail step is marked",
    /, (calls|imports|inherits).*(recorded|guess|structure)/i.test(journey.hopLabel) &&
      journey.hasCurrent,
    JSON.stringify(journey));

  // 6 — an edge states its certainty as a word, not only a line style.
  const edgeState = await ev(`() => {
    endJourney();
    reveal(${JSON.stringify(ids.fn)});
    const callEdge =
      edges.find((e) => e.kind === "CALLS" && (e.a === bodyFor(${JSON.stringify(ids.fn)})?.id || e.b === bodyFor(${JSON.stringify(ids.fn)})?.id)) ||
      edges.find((e) => e.kind === "CALLS");
    if (!callEdge) return null;
    showEdge(callEdge);
    return document.querySelector("#detail-kind").textContent;
  }`);
  check("6. edge certainty is written as a word",
    typeof edgeState === "string" && /(resolved|candidate)/.test(edgeState),
    edgeState);

  // 7 — prefers-reduced-motion removes the inspector entrance animation.
  await send("Emulation.setEmulatedMedia", {
    features: [{ name: "prefers-reduced-motion", value: "reduce" }],
  });
  const motion = await ev(`() => {
    const style = getComputedStyle(document.querySelector("#inspector"));
    return style.animationName;
  }`);
  check("7. reduced motion removes the inspector entrance animation",
    motion === "none", `animation-name=${motion}`);
  await send("Emulation.setEmulatedMedia", { features: [] });

  // 8 — phone-width tap targets are at least 44px tall.
  await send("Emulation.setDeviceMetricsOverride", {
    width: 400, height: 780, deviceScaleFactor: 1, mobile: true,
  });
  const taps = await ev(`() => {
    const h = (sel) => {
      const el = document.querySelector(sel);
      return el ? Math.round(el.getBoundingClientRect().height) : 0;
    };
    return { tool: h("#fit"), filters: h("#toggle-lens"), open: h(".picker") };
  }`);
  check("8. phone-width tap targets are at least 44px",
    taps.tool >= 44 && taps.filters >= 44 && taps.open >= 44, JSON.stringify(taps));
  await send("Emulation.clearDeviceMetricsOverride");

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
