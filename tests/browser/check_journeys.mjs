// Scripted browser checklist for the viewer's guided journeys (issue #31).
//
// It is self-contained: it builds a graph of this repository, starts the
// viewer, drives it in headless Chrome over the DevTools protocol, and checks
// the happy path (a startup walk of at least two resolved call hops) and the
// empty path (a dead end that states a specific reason and offers supported
// alternatives). It is a manual check, not part of pytest/CI, because CI has
// no browser. Exit code 0 means every check passed.
//
// Run from the repository root:
//   node tests/browser/check_journeys.mjs
//
// Environment overrides: PYTHON (default "python"), CHROME (auto-detected),
// VIEW_PORT (default 8777), CDP_PORT (default 9333).

import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const PYTHON = process.env.PYTHON || "python";
const VIEW_PORT = process.env.VIEW_PORT || "8777";
const CDP_PORT = process.env.CDP_PORT || "9333";
const CHROME =
  process.env.CHROME ||
  ["google-chrome-stable", "google-chrome", "chromium", "chromium-browser"].find(
    (name) => spawnSync("which", [name]).status === 0,
  );

const work = mkdtempSync(join(tmpdir(), "cg-journey-"));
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

  // 1. Build a graph of this repository.
  const built = spawnSync(PYTHON, ["-m", "pycartograph.cli", "graph", "--root", ".", "--output", graphPath], {
    stdio: "inherit",
  });
  if (built.status !== 0 || !existsSync(graphPath)) {
    console.error("Could not build the graph. Is the pycartograph package installed?");
    process.exit(2);
  }

  // 2. Start the viewer and headless Chrome.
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

  // 3. Connect to the page over CDP.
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
    const r = await send("Runtime.evaluate", { expression: `(${expr})()`, returnByValue: true, awaitPromise: true });
    if (r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description || "eval failed");
    return r.result.result.value;
  };

  await send("Runtime.enable");
  await send("Page.enable");
  await send("Page.navigate", { url: `${base}/` });
  await sleep(3500);

  // Happy path: startup walks at least two resolved call hops, each with evidence.
  const walk = await ev(`() => {
    startJourney("startup");
    if (!journey || journey.type !== "startup") return { ok: false };
    const isEntry = !!symbols.get(journey.stack[0].id)?.is_entrypoint;
    const hops = [];
    for (let i = 0; i < 4; i++) {
      const factCall = journeyHopButtons.find((b) => b.querySelector(".tag.fact") && b.querySelector(".hop-rel")?.textContent === "calls");
      if (!factCall) break;
      factCall.click();
      const via = journey.stack[journey.stack.length - 1].via;
      hops.push({ state: via?.state, hasEvidence: !!(via?.evidence && via.evidence.path) });
    }
    return { ok: true, isEntry, resolved: hops.filter((h) => h.state === "resolved" && h.hasEvidence).length };
  }`);
  check("startup begins at an entry point", walk.ok && walk.isEntry);
  check("startup walks >= 2 resolved call hops with evidence", walk.resolved >= 2, `got ${walk.resolved}`);

  // Breadcrumb history and back/forward.
  const history = await ev(`() => {
    const crumbs = $("#journey-trail").querySelectorAll("button").length;
    const d0 = journey.stack.length;
    journeyBack();
    const d1 = journey.stack.length;
    journeyForward();
    const d2 = journey.stack.length;
    return { crumbs, back: d1 === d0 - 1, forward: d2 === d0 };
  }`);
  check("breadcrumb lists every step", history.crumbs >= 3, `${history.crumbs} crumbs`);
  check("back and forward move one step", history.back && history.forward);

  // Empty path: follow calls to a leaf, then a specific reason + alternatives.
  const dead = await ev(`() => {
    let guard = 0;
    while (guard++ < 60) {
      const callBtn = journeyHopButtons.find((b) => b.querySelector(".hop-rel")?.textContent === "calls");
      if (!callBtn) break;
      callBtn.click();
    }
    const blocks = [...$("#journey-next").querySelectorAll(".deadends")];
    const text = blocks.map((b) => b.textContent).join(" ");
    const reason = /cannot continue|not matched to a definition|cannot follow/.test(text);
    const alts = $("#journey-next").querySelectorAll(".journey-start").length;
    return { reason, alts };
  }`);
  check("dead end states a specific reason", dead.reason);
  check("dead end offers supported alternatives", dead.alts >= 1, `${dead.alts} alternatives`);

  // Dependents journey walks incoming edges only.
  const dependents = await ev(`() => {
    const target = [...inIndex.entries()].find(([, ls]) => ls.some((l) => l.kind === "CALLS" && tree.has(l.source)));
    if (!target) return { ok: true, skipped: true };
    startJourney("dependents", target[0]);
    const groups = [...$("#journey-next").querySelectorAll("h4")].map((h) => h.firstChild.textContent);
    return { ok: groups.every((g) => g === "Called by" || g === "Imported by"), groups };
  }`);
  check("dependents journey shows only incoming relations", dependents.ok, (dependents.groups || []).join(", "));

  // No console errors across the run.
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
