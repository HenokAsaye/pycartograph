// Scripted browser checklist for the "Understand this change" impact journey
// and the marked-only overview filter (issue #40).
//
// It is self-contained: it builds a real impact graph by comparing two
// commits of this repository, starts the viewer, drives it in headless
// Chrome over the DevTools protocol, and checks that the journey walks
// changed -> direct/transitive -> uncertain using the exact hits already
// painted on screen, and that the "Only symbols with a recorded mark"
// overview filter lists only marked symbols. It is a manual check, not part
// of pytest/CI, because CI has no browser. Exit code 0 means every check
// passed.
//
// Run from the repository root:
//   node tests/browser/check_impact_journey.mjs
//
// Environment overrides: PYTHON (default "python"), CHROME (auto-detected),
// VIEW_PORT (default 8782), CDP_PORT (default 9338).

import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, existsSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const PYTHON = process.env.PYTHON || "python";
const VIEW_PORT = process.env.VIEW_PORT || "8782";
const CDP_PORT = process.env.CDP_PORT || "9338";
const CHROME =
  process.env.CHROME ||
  ["google-chrome-stable", "google-chrome", "chromium", "chromium-browser"].find(
    (name) => spawnSync("which", [name]).status === 0,
  );

const work = mkdtempSync(join(tmpdir(), "cg-impact-"));
const graphPath = join(work, "impact.json");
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

  // 1. Build a real impact graph by diffing two consecutive commits of this
  //    repository. Which pair actually touches Python source (so the graph
  //    has nodes at all) and which pair also yields every mark class shifts
  //    as history grows — a pair that only touches docs/metadata (a LICENSE
  //    or pyproject.toml commit, say) produces a graph with zero nodes, which
  //    is useless for this check even though the CLI exits 0. So candidates
  //    are generated out to HEAD~20 and each is required to actually produce
  //    a non-empty graph, not merely a successful exit.
  const ranges = Array.from({ length: 20 }, (_, i) => [`HEAD~${i + 1}`, `HEAD~${i}`]);
  let builtRange = null;
  for (const [before, after] of ranges) {
    const built = spawnSync(
      PYTHON,
      ["-m", "pycartograph.cli", "impact", before, after, "--graph", graphPath, "--root", "."],
      { stdio: ["ignore", "ignore", "inherit"] },
    );
    if (built.status !== 0 || !existsSync(graphPath)) {
      continue;
    }
    const graph = JSON.parse(readFileSync(graphPath, "utf8"));
    if (graph.nodes.length > 0 && graph.nodes.some((n) => n.mark === "changed")) {
      builtRange = [before, after];
      break;
    }
  }
  if (!builtRange) {
    console.error("Could not build a non-empty impact graph. Is the pycartograph package installed?");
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

  // Loading an impact graph does not draw every symbol at once: the overview
  // stays at module scale even though marks exist, and the recorded wave has
  // already auto-played by the time first paint settles.
  const overview = await ev(`() => {
    return { bodies: bodies.size, total: symbols.size, impactActive: impact !== null, recorded: impact && impact.recorded };
  }`);
  check(
    "loading an impact graph does not draw every symbol at once",
    overview.bodies > 0 && overview.bodies < overview.total,
    `${overview.bodies} bodies of ${overview.total} symbols`,
  );
  check("the recorded wave auto-plays from the marks", overview.impactActive && overview.recorded);

  // The wave panel offers to walk the change, and clicking it starts a fresh
  // "impact" journey at a changed (hop 0) symbol.
  const started = await ev(`() => {
    const walkVisible = !$("#wave-walk").hidden;
    $("#wave-walk").click();
    if (!journey || journey.type !== "impact") return { ok: false, walkVisible };
    const origin = journey.stack[0].id;
    const hit = impact.hits.get(origin);
    return { ok: true, walkVisible, hop: hit ? hit.hop : -1, cls: hit ? hit.cls : "" };
  }`);
  check("the wave panel offers to walk the change", started.walkVisible);
  check("the impact journey starts at a changed (hop 0) symbol", started.ok && started.hop === 0 && started.cls === "changed");

  // Walking forward follows the hit map's own "from" edges, in direct ->
  // transitive -> uncertain order, and every hop's state matches the mark
  // class it belongs to (uncertain hops are shown as guesses, never dressed
  // up as resolved). Start deliberately from a changed symbol that the hit
  // map says has real downstream reach, so the walk does not spend its one
  // "also changed" jump on a sibling with nothing to walk into.
  const walked = await ev(`() => {
    const rich = [...impact.hits.entries()].find(
      ([id, hit]) => hit.hop === 0 && [...impact.hits.values()].some((h) => h.from === id),
    );
    if (!rich) return { ok: false, reason: "no changed symbol in this graph has recorded downstream reach" };
    startJourney("impact", rich[0]);
    const seenCls = [];
    const consistent = [];
    let guard = 0;
    while (guard++ < 40) {
      const groups = [...$("#journey-next").querySelectorAll("h4")].map((h) => h.firstChild.textContent);
      const pick = ["Direct impact", "Transitive impact", "Uncertain impact"].find((g) => groups.includes(g));
      if (!pick) break;
      const heading = [...$("#journey-next").querySelectorAll("h4")].find((h) => h.firstChild.textContent === pick);
      const button = heading.nextElementSibling.querySelector("button");
      if (!button) break;
      button.click();
      const step = journey.stack[journey.stack.length - 1];
      const hit = impact.hits.get(step.id);
      seenCls.push(hit ? hit.cls : "?");
      if (hit) {
        const expectedState = hit.cls === "uncertain" ? "candidate" : "resolved";
        consistent.push(step.via.state === expectedState);
      }
    }
    return { ok: true, seenCls, allConsistent: consistent.length > 0 && consistent.every(Boolean), steps: journey.stack.length };
  }`);
  check("a changed symbol with recorded reach exists to walk", walked.ok, walked.reason);
  check("the journey takes more than one step through the hit map", walked.steps > 1, `${walked.steps} steps, classes: ${(walked.seenCls || []).join(", ")}`);
  check("every hop's certainty tag matches its mark class", walked.allConsistent, (walked.seenCls || []).join(", "));

  // Inspector copy for a marked symbol states the mark comes from comparing
  // revisions, not a runtime guarantee.
  const copy = await ev(`() => {
    const markedId = [...symbols.values()].find((n) => n.mark)?.id;
    if (!markedId) return { ok: false };
    focusOn(markedId);
    const rows = [...$("#detail-fields").querySelectorAll("dd")].map((dd) => dd.textContent);
    const markRow = rows.find((r) => /comparing two revisions/.test(r));
    return { ok: true, markRow, mentionsGuarantee: !!markRow && /not a runtime guarantee/.test(markRow) };
  }`);
  check("inspector copy states marks come from comparing revisions", copy.ok && !!copy.markRow);
  check("inspector copy states a mark is not a runtime guarantee", copy.mentionsGuarantee);

  // The overview "Only symbols with a recorded mark" filter lists only
  // symbols that carry a mark, reusing the search/matches machinery.
  const filtered = await ev(`() => {
    endJourney();
    const box = document.getElementById("marks-only");
    box.checked = true;
    box.dispatchEvent(new Event("change"));
    const rows = [...$("#matches").querySelectorAll("button[role=option]")];
    const names = rows.map((b) => b.querySelector(".name").textContent);
    const allMarked = rows.every((b) => !!b.querySelector(".mark"));
    box.checked = false;
    box.dispatchEvent(new Event("change"));
    const clearedHidden = $("#matches").hidden;
    return { shown: names.length, allMarked, clearedHidden };
  }`);
  check("the marks-only filter lists at least one marked symbol", filtered.shown > 0, `${filtered.shown} shown`);
  check("every row in the marks-only filter carries a mark badge", filtered.allMarked);
  check("unchecking the filter with no query closes the list again", filtered.clearedHidden);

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
