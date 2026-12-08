"use strict";
/* Draw version 1 of the graph JSON as a tree of the repository.

   CONTAINS edges become the tree. Folders (taken from file paths), modules,
   classes, functions and methods are nodes that open into their members in
   the next column, growing left to right from one root. CALLS, IMPORTS and
   INHERITS edges are lifted to the nearest node on screen and drawn as
   colored curves pointing from the dependent to the dependency.

   "Simulate a change" walks those edges backwards, the way the Python impact
   analysis does: resolved edges give direct and transitive reach, a candidate
   edge makes the rest of that path uncertain. The reach plays as a wave. A
   connection is structural. It does not mean the code is broken. */

const KINDS = ["module", "class", "function", "method"];
const LINK_KINDS = ["CALLS", "IMPORTS", "INHERITS"];
const MARKS = ["changed", "direct", "transitive", "uncertain"];
const RANK = { changed: 0, direct: 1, transitive: 2, uncertain: 3 };
const COLOR = {
  package: "#9aa8ff",
  module: "#b79cff",
  core: "#b79cff",
  class: "#4fd1c5",
  function: "#8be38b",
  method: "#f3c76b",
  CALLS: "#6cb8ff",
  IMPORTS: "#f0a65a",
  INHERITS: "#f28db8",
  changed: "#ff5d5d",
  direct: "#ff9b42",
  transitive: "#ffd166",
  uncertain: "#b58cff",
  ink: "#e9eef6",
  mist: "#8c9bb4",
  sheet: "#0e1726",
  entry: "#ffc24b",
  root: "#e9eef6",
  more: "#8c9bb4",
};
const FACE = '"Familjen Grotesk", system-ui, sans-serif';
const COUNT_FONT = `600 11px ${FACE}`;
const SPEED = { CALLS: 72, IMPORTS: 50, INHERITS: 38 };
const ROOT = "@root";
const ROW = 34;
const NODE_H = 24;
const COL_GAP = 64;
const SHOW_STEP = 40;
const MOVE = 0.38;
const VERB = { CALLS: "calls", IMPORTS: "imports", INHERITS: "inherits from" };
const VERB_BASE = { CALLS: "call", IMPORTS: "import", INHERITS: "inherit from" };
// Quick filter presets. Each one is a complete checkbox state, so whether a
// preset is "active" is derived from the current filters (see detectPreset)
// rather than stored — a manual checkbox change cannot leave it out of step.
const STATES = ["resolved", "candidate", "unresolved"];
const PRESETS = {
  calls: { label: "Calls only", kinds: ["CALLS"], states: STATES },
  imports: { label: "Imports only", kinds: ["IMPORTS"], states: STATES },
  resolved: { label: "Resolved only", kinds: LINK_KINDS, states: ["resolved"] },
};
const REL = [
  { label: "Callers", kind: "CALLS", dir: "in" },
  { label: "Callees", kind: "CALLS", dir: "out" },
  { label: "Imported by", kind: "IMPORTS", dir: "in" },
  { label: "Imports", kind: "IMPORTS", dir: "out" },
  { label: "Subclasses", kind: "INHERITS", dir: "in" },
  { label: "Bases", kind: "INHERITS", dir: "out" },
];
const WAVE_STEP = 0.75;
const OPEN_CAP = 160;

const $ = (selector) => document.querySelector(selector);
const canvas = $("#stage");
const ctx = canvas.getContext("2d");
const note = $("#note");
const sheet = $("#sheet");
const search = $("#search");
const matches = $("#matches");
const inspector = $("#inspector");
const tooltip = $("#tooltip");
const menu = $("#menu");
const wave = $("#wave");
const live = $("#live");
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const now = () => performance.now() / 1000;

let W = 0;
let H = 0;
let DPR = 1;
let vignette = null;
let generation = 0;
let fileLabel = "";

let symbols = new Map();
let links = [];
let outIndex = new Map();
let inIndex = new Map();
// The dependency-edge model is built lazily: the overview needs only the node
// tree, so edge indexing is kept off the first-paint path and built on the
// first interaction that needs it (or an idle tick after load), whichever is
// first. pendingGraph holds the raw nodes and edges until then.
let linksReady = false;
let pendingGraph = null;
let tree = null;
let subtreeCache = new Map();
let nameIndex = new Map();
let sourceEnabled = false;
let repoName = "";
const sourceCache = new Map();
let sourceTicket = 0;

let expanded = new Set();
let shown = new Map();
let rep = new Map();
let bodies = new Map();
let order = [];
let treeLinks = [];
let edges = [];
let edgesByBody = new Map();
let linkEdge = new Map();
let leaving = [];
let effects = [];

let selected = "";
let hovered = "";
let hoveredEdge = null;
let pickedEdge = null;
let focusBodies = null;
let focusEdges = null;
let stubs = [];
let direction = "both";
let depth = 1;
let motionOn = !reduceMotion.matches;
let filters = { kinds: new Set(LINK_KINDS), states: new Set(["resolved", "candidate", "unresolved"]) };

let impact = null;
let bodyHits = new Map();
let impactEdges = new Map();
let trails = [];

let journey = null;
let journeyHopButtons = [];

const cam = { x: 0, y: 0, k: 1, tx: 0, ty: 0, tk: 1, follow: "", followUntil: 0, fit: null };
const widths = new Map();
const rgbCache = new Map();

/* ---------- Loading ---------- */

window.addEventListener("resize", resize);
resize();
requestAnimationFrame(frame);
if (window.matchMedia("(min-width: 1200px)").matches) {
  document.body.classList.remove("lens-closed");
  $("#toggle-lens").setAttribute("aria-pressed", "true");
}
if (document.fonts) {
  document.fonts.ready.then(() => {
    widths.clear();
    if (tree) {
      recompute();
    }
  });
}

$("#file").addEventListener("change", (event) => {
  const file = event.target.files && event.target.files[0];
  event.target.value = "";
  if (file) {
    readFile(file);
  }
});
$("#open-graph").addEventListener("click", () => $("#file").click());
window.addEventListener("dragover", (event) => {
  event.preventDefault();
  document.body.classList.add("drop");
});
window.addEventListener("dragleave", () => document.body.classList.remove("drop"));
window.addEventListener("drop", (event) => {
  event.preventDefault();
  document.body.classList.remove("drop");
  const file = event.dataTransfer && event.dataTransfer.files[0];
  if (file) {
    readFile(file);
  }
});

fetch("/capabilities.json")
  .then((response) => (response.ok ? response.json() : null))
  .then((caps) => {
    sourceEnabled = Boolean(caps && caps.source);
    repoName = caps && typeof caps.repository === "string" ? caps.repository : "";
    if (tree) {
      renderContext();
      if (sourceEnabled && selected) {
        showDetail(selected);
      }
    }
  })
  .catch(() => {});

fetch("/graph.json")
  .then(async (response) => {
    if (generation !== 0 || !response.ok) {
      return;
    }
    try {
      load(await response.json(), "graph.json", 0);
    } catch {
      if (generation === 0) {
        showMessage("This file is not graph JSON.", true);
      }
    }
  })
  .catch(() => {});

function readFile(file) {
  generation += 1;
  const ticket = generation;
  const reader = new FileReader();
  reader.onload = () => {
    if (ticket !== generation) {
      return;
    }
    try {
      load(JSON.parse(String(reader.result)), file.name, ticket);
    } catch {
      showMessage("This file is not graph JSON.", true);
    }
  };
  reader.readAsText(file);
}

function load(payload, fileName, ticket) {
  if (ticket !== generation) {
    return;
  }
  const graph = readGraph(payload);
  if (typeof graph === "string") {
    showMessage(graph, true);
    return;
  }
  if (graph.nodes.length === 0) {
    showMessage("This graph has no symbols to draw.", true);
    return;
  }
  const parents = parentsOf(graph.nodes, graph.edges);
  symbols = new Map(graph.nodes.map((node) => [node.id, node]));
  nameIndex = buildNameIndex(graph.nodes);
  sourceCache.clear();
  pendingGraph = { nodes: graph.nodes, edges: graph.edges };
  links = [];
  outIndex = new Map();
  inIndex = new Map();
  linksReady = false;
  tree = buildTree(graph.nodes, parents);
  subtreeCache = new Map();
  fileLabel = fileName;
  resetView();
  autoOpen();
  cam.x = cam.tx = 0;
  cam.y = cam.ty = 0;
  cam.k = cam.tk = 1;
  cam.fit = { until: now() + 1.2, ids: null, zoomIn: true };

  updateCounts();
  note.textContent = fileName;
  note.classList.remove("failed");
  sheet.hidden = true;
  const entryCount = graph.nodes.filter((node) => node.is_entrypoint).length;
  const entryButton = $("#entry");
  entryButton.disabled = entryCount === 0;
  entryButton.title = entryCount === 0
    ? "No entry point recorded — nothing runs under a __main__ guard here"
    : `Go to ${entryCount} entry ${entryCount === 1 ? "point" : "points"} — where the program starts (S)`;
  $("#dock").hidden = false;
  search.disabled = false;
  search.value = "";
  marksOnly = false;
  marksOnlyBox.checked = false;
  const graphHasMarks = graph.nodes.some((node) => node.mark);
  $("#mark-filter").hidden = !graphHasMarks;
  closeMatches();
  showRequest(graph.request);
  hideInspector();
  wave.hidden = true;
  renderContext();
  announce(`${fileName} open. ${graph.nodes.length} symbols.`);
  if (graphHasMarks) {
    window.setTimeout(() => {
      if (tree && ticket === generation) {
        playRecorded();
      }
    }, 1600);
  }
  scheduleHydrate(ticket);
}

// Build the dependency-edge model now if it has not been built yet. Cheap and
// idempotent, so interaction handlers call it freely before touching edges.
function ensureLinks() {
  if (linksReady || !pendingGraph) {
    return;
  }
  links = dependencyLinks(pendingGraph.nodes, pendingGraph.edges);
  indexLinks();
  linksReady = true;
  updateCounts();
}

// Build the edge model on an idle tick after first paint, then fold the edges
// into the current view. An interaction may call ensureLinks sooner.
function scheduleHydrate(ticket) {
  const run = () => {
    if (ticket !== generation || linksReady) {
      return;
    }
    ensureLinks();
    if (tree) {
      rebuildEdges();
      if (impact) {
        mapImpact();
      }
    }
  };
  if (typeof window.requestIdleCallback === "function") {
    window.requestIdleCallback(run, { timeout: 600 });
  } else {
    window.setTimeout(run, 0);
  }
}

function updateCounts() {
  const files = [...symbols.values()].filter((node) => node.kind === "module").length;
  const fileText = `${files.toLocaleString()} ${files === 1 ? "file" : "files"}`;
  const relationships = linksReady ? `, ${links.length.toLocaleString()} relationships` : "";
  $("#counts").innerHTML = "";
  const big = document.createElement("strong");
  big.textContent = symbols.size.toLocaleString();
  $("#counts").append(big, `symbols in ${fileText}${relationships}`);
}

function resetView() {
  expanded = new Set();
  shown = new Map();
  bodies = new Map();
  rep = new Map();
  order = [];
  treeLinks = [];
  leaving = [];
  effects = [];
  selected = "";
  hovered = "";
  hoveredEdge = null;
  pickedEdge = null;
  focusBodies = null;
  focusEdges = null;
  stubs = [];
  impact = null;
  bodyHits = new Map();
  impactEdges = new Map();
  trails = [];
  endJourney();
}

function buildNameIndex(nodes) {
  const index = new Map();
  for (const node of nodes) {
    const qualified = typeof node.qualified_name === "string" ? node.qualified_name : "";
    const bare = qualified.includes(".") ? qualified.slice(qualified.lastIndexOf(".") + 1) : qualified;
    if (!bare) {
      continue;
    }
    const seen = index.get(bare);
    if (seen) {
      seen.push(node.id);
    } else {
      index.set(bare, [node.id]);
    }
  }
  return index;
}

function showMessage(text, failed) {
  tree = null;
  symbols = new Map();
  nameIndex = new Map();
  sourceCache.clear();
  links = [];
  resetView();
  edges = [];
  note.textContent = text;
  note.classList.toggle("failed", failed);
  sheet.hidden = false;
  sheet.classList.toggle("failed", failed);
  $("#sheet-text").textContent = text;
  $("#sheet-hint").hidden = failed;
  $("#dock").hidden = true;
  search.disabled = true;
  closeMatches();
  hideInspector();
  wave.hidden = true;
  showRequest(null);
  renderContext();
}

/* ---------- Hierarchy ---------- */

function buildTree(nodes, parents) {
  const items = new Map();
  items.set("", { id: "", kind: "root", name: "Repository", path: "", parent: null, children: [], size: 0 });
  const ensure = (dir) => {
    if (!dir) {
      return "";
    }
    const id = `pkg:${dir}`;
    if (!items.has(id)) {
      const cut = dir.lastIndexOf("/");
      const parent = ensure(cut > 0 ? dir.slice(0, cut) : "");
      items.set(id, { id, kind: "package", name: dir.slice(cut + 1), path: dir, parent, children: [], size: 0 });
    }
    return id;
  };
  for (const node of nodes) {
    items.set(node.id, { id: node.id, kind: node.kind, name: displayName(node), path: node.path, parent: "", children: [], size: 0, symbol: node });
  }
  for (const node of nodes) {
    const item = items.get(node.id);
    if (parents.has(node.id)) {
      item.parent = parents.get(node.id);
    } else if (node.path.includes("/")) {
      item.parent = ensure(node.path.slice(0, node.path.lastIndexOf("/")));
    }
  }
  for (const item of items.values()) {
    if (item.id !== "") {
      items.get(item.parent).children.push(item.id);
    }
  }
  const merge = (id) => {
    const item = items.get(id);
    while (item.kind === "package" && item.children.length === 1 && items.get(item.children[0]).kind === "package") {
      const only = items.get(item.children[0]);
      item.name = `${item.name}/${only.name}`;
      item.path = only.path;
      item.children = only.children;
      for (const child of item.children) {
        items.get(child).parent = id;
      }
      items.delete(only.id);
    }
    for (const child of item.children) {
      merge(child);
    }
  };
  merge("");
  const order = { package: 0, module: 1, class: 2, function: 3, method: 4 };
  const size = (id) => {
    const item = items.get(id);
    let total = item.symbol ? 1 : 0;
    for (const child of item.children) {
      total += size(child);
    }
    item.children.sort((a, b) => {
      const left = items.get(a);
      const right = items.get(b);
      return (
        order[left.kind] - order[right.kind] ||
        ((left.symbol && left.symbol.start_line) ?? 0) - ((right.symbol && right.symbol.start_line) ?? 0) ||
        left.name.localeCompare(right.name)
      );
    });
    item.size = total;
    return total;
  };
  size("");
  return items;
}

function canExpand(id) {
  const item = tree && tree.get(id);
  return Boolean(item && item.children.length > 0);
}

function isWithin(id, ancestor) {
  let cursor = id;
  while (cursor !== null && cursor !== undefined) {
    if (cursor === ancestor) {
      return true;
    }
    if (cursor === "") {
      return false;
    }
    const item = tree.get(cursor);
    cursor = item ? item.parent : null;
  }
  return false;
}

function ancestorsOf(id) {
  const out = [];
  let item = tree.get(id);
  while (item && item.parent) {
    out.unshift(item.parent);
    item = tree.get(item.parent);
  }
  return out;
}

function subtree(id) {
  if (subtreeCache.has(id)) {
    return subtreeCache.get(id);
  }
  const out = new Set();
  const walk = (current) => {
    const item = tree.get(current);
    if (item.symbol) {
      out.add(current);
    }
    for (const child of item.children) {
      walk(child);
    }
  };
  walk(id);
  subtreeCache.set(id, out);
  return out;
}

function nameOf(id) {
  const item = tree && tree.get(id);
  return item ? item.name : id;
}

/* ---------- Visible state ---------- */

/* The repository is a tree that grows left to right from one root. An open
   node lists its members in the next column. A closed node stands in for
   everything inside it, so CALLS, IMPORTS and INHERITS links that touch a
   hidden member are drawn to the nearest node still on screen. */

function nodeFont(kind) {
  if (kind === "root") {
    return `600 14px ${FACE}`;
  }
  if (kind === "package") {
    return `600 13px ${FACE}`;
  }
  if (kind === "module") {
    return `600 12.5px ${FACE}`;
  }
  return `400 12px ${FACE}`;
}

// Rebuild what is on screen. The node that `anchor` maps to keeps its place,
// so the tree reflows around whatever the user just opened or closed.
function recompute(anchor) {
  const pinned = bodies.get(anchor !== undefined ? rep.get(anchor) ?? ROOT : ROOT);
  const pin = pinned ? { id: pinned.id, x: pinned.tx, y: pinned.ty } : null;
  const visible = [];
  rep = new Map();
  treeLinks = [];
  const hide = (children, target) => {
    for (const child of children) {
      rep.set(child, target);
      hide(tree.get(child).children, target);
    }
  };
  const visit = (treeId, level, parent) => {
    const id = treeId === "" ? ROOT : treeId;
    const item = tree.get(treeId);
    visible.push({ id, treeId, level, parent, kind: treeId === "" ? "root" : item.kind, hidden: 0 });
    rep.set(treeId, id);
    if (parent) {
      treeLinks.push([parent, id]);
    }
    if (treeId !== "" && !expanded.has(treeId)) {
      hide(item.children, id);
      return;
    }
    const limit = shown.get(treeId) ?? SHOW_STEP;
    for (const child of item.children.slice(0, limit)) {
      visit(child, level + 1, id);
    }
    if (item.children.length > limit) {
      const more = `more:${treeId}`;
      const hidden = item.children.length - limit;
      visible.push({ id: more, treeId, level: level + 1, parent: id, kind: "more", hidden });
      treeLinks.push([id, more]);
      hide(item.children.slice(limit), more);
    }
  };
  visit("", 0, null);

  const keep = new Set(visible.map((entry) => entry.id));
  for (const [id, body] of bodies) {
    if (!keep.has(id)) {
      if (!reduceMotion.matches) {
        leaving.push({ body, t0: now(), to: rep.get(body.treeId) ?? ROOT });
      }
      bodies.delete(id);
    }
  }
  const fresh = new Set();
  for (const entry of visible) {
    let body = bodies.get(entry.id);
    if (!body) {
      body = { id: entry.id, treeId: entry.treeId, kind: entry.kind, x: 0, y: 0, fx: 0, fy: 0, tx: 0, ty: 0, t0: null, w: 80, glow: 1, seed: Math.random() };
      bodies.set(entry.id, body);
      fresh.add(entry.id);
    }
    body.level = entry.level;
    body.parent = entry.parent;
    body.hidden = entry.hidden;
  }
  layoutTree(visible);
  const moved = pin && bodies.get(pin.id);
  const root = bodies.get(ROOT);
  const dx = moved ? pin.x - moved.tx : -root.tx;
  const dy = moved ? pin.y - moved.ty : -root.ty;
  for (const body of bodies.values()) {
    body.tx += dx;
    body.ty += dy;
  }
  const t = now();
  for (const entry of visible) {
    const body = bodies.get(entry.id);
    if (fresh.has(entry.id)) {
      const from = entry.parent ? bodies.get(entry.parent) : null;
      body.x = from ? from.x : body.tx;
      body.y = from ? from.y : body.ty;
    }
    if (reduceMotion.matches) {
      body.x = body.tx;
      body.y = body.ty;
      body.t0 = null;
    } else {
      body.fx = body.x;
      body.fy = body.y;
      body.t0 = t;
    }
  }
  order = visible.map((entry) => entry.id);
  rebuildEdges();
  if (impact) {
    mapImpact();
  }
  refreshFocus();
}

// Columns are as wide as their widest node. A parent sits level with the
// middle of its children; a closed node takes one row.
function layoutTree(visible) {
  const columns = [];
  const kids = new Map();
  for (const entry of visible) {
    const body = bodies.get(entry.id);
    body.name = labelFor(entry);
    body.toggle = entry.kind === "root" || entry.kind === "more" || !canExpand(entry.treeId)
      ? null
      : expanded.has(entry.treeId) ? "open" : "closed";
    body.count = body.toggle ? String(tree.get(entry.treeId).children.length) : "";
    body.toggleW = body.toggle ? measure(body.count, COUNT_FONT) + 26 : 0;
    body.w = Math.ceil(measure(body.name, nodeFont(body.kind)) + 34 + body.toggleW);
    columns[entry.level] = Math.max(columns[entry.level] ?? 0, body.w);
    if (entry.parent) {
      const list = kids.get(entry.parent) ?? [];
      list.push(entry.id);
      kids.set(entry.parent, list);
    }
  }
  const left = [0];
  for (let level = 1; level < columns.length; level += 1) {
    left[level] = left[level - 1] + columns[level - 1] + COL_GAP;
  }
  let row = 0;
  const place = (id) => {
    const body = bodies.get(id);
    body.tx = left[body.level];
    const list = kids.get(id);
    if (!list) {
      body.ty = row * ROW;
      row += 1;
      return;
    }
    for (const child of list) {
      place(child);
    }
    body.ty = (bodies.get(list[0]).ty + bodies.get(list[list.length - 1]).ty) / 2;
  };
  place(ROOT);
}

function labelFor(entry) {
  if (entry.kind === "root") {
    return "Repository";
  }
  if (entry.kind === "more") {
    return `${entry.hidden} more`;
  }
  const name = tree.get(entry.treeId).name;
  return name.length > 48 ? `${name.slice(0, 46)}…` : name;
}

function isNode(body) {
  return body.kind !== "root" && body.kind !== "more";
}

function bodyFor(id) {
  const key = rep.get(id);
  return key ? bodies.get(key) : null;
}

function rebuildEdges() {
  const map = new Map();
  linkEdge = new Map();
  for (const link of links) {
    if (!link.target || !accepts(link)) {
      continue;
    }
    const a = rep.get(link.source);
    const b = rep.get(link.target);
    if (!a || !b || a === b) {
      continue;
    }
    const key = `${a}>${b}>${link.kind}`;
    let edge = map.get(key);
    if (!edge) {
      edge = { key, a, b, kind: link.kind, count: 0, resolved: 0, links: [], seed: Math.random(), glow: 0, g: null };
      map.set(key, edge);
    }
    edge.count += 1;
    if (link.state === "resolved") {
      edge.resolved += 1;
    }
    edge.links.push(link);
    linkEdge.set(link.id, key);
  }
  for (const old of edges) {
    const edge = map.get(old.key);
    if (edge) {
      edge.glow = old.glow;
      edge.seed = old.seed;
    }
  }
  edges = [...map.values()];
  edgesByBody = new Map();
  for (const edge of edges) {
    for (const end of [edge.a, edge.b]) {
      const list = edgesByBody.get(end) ?? [];
      list.push(edge);
      edgesByBody.set(end, list);
    }
  }
  if (pickedEdge) {
    pickedEdge = map.get(pickedEdge.key) ?? null;
  }
}

function accepts(link) {
  return filters.kinds.has(link.kind) && filters.states.has(link.state);
}

/* ---------- Opening and closing ---------- */

function expand(id, quiet) {
  if (!canExpand(id) || expanded.has(id)) {
    return;
  }
  ensureLinks();
  expanded.add(id);
  recompute(id);
  if (!quiet) {
    keepInView(id, true);
    announce(`${nameOf(id)} open. ${tree.get(id).children.length} members.`);
  }
}

function collapse(id) {
  if (!expanded.has(id)) {
    return;
  }
  for (const open of [...expanded]) {
    if (isWithin(open, id)) {
      expanded.delete(open);
    }
  }
  recompute(id);
  announce(`${nameOf(id)} closed.`);
}

function toggle(id) {
  if (expanded.has(id)) {
    collapse(id);
  } else {
    expand(id);
  }
}

function showMore(treeId) {
  const children = tree.get(treeId).children;
  const limit = shown.get(treeId) ?? SHOW_STEP;
  shown.set(treeId, limit + SHOW_STEP);
  recompute(children[limit - 1]);
  announce(`Showing ${Math.min(children.length, limit + SHOW_STEP)} of ${children.length} in ${nameOf(treeId)}.`);
}

function openAll(id) {
  const stack = [id];
  let added = 0;
  while (stack.length > 0 && added < 400) {
    const current = stack.pop();
    if (canExpand(current)) {
      expanded.add(current);
      added += tree.get(current).children.length;
      stack.push(...tree.get(current).children);
    }
  }
  recompute(id);
  keepInView(id, true);
  announce(`${nameOf(id)} opened all the way down.`);
}

function expandLevel() {
  if (!tree) {
    return;
  }
  const closed = [...bodies.values()].filter((body) => isNode(body) && canExpand(body.treeId) && !expanded.has(body.treeId));
  if (closed.length === 0) {
    return;
  }
  for (const body of closed) {
    expanded.add(body.treeId);
  }
  recompute(selected || undefined);
  cam.fit = { until: now() + 1, ids: null, zoomIn: false };
  announce(`Opened ${closed.length} ${closed.length === 1 ? "node" : "nodes"} one level.`);
}

function collapseAll() {
  if (!tree) {
    return;
  }
  expanded = new Set();
  shown = new Map();
  recompute();
  cam.fit = { until: now() + 1, ids: null, zoomIn: true };
  announce("Closed everything back to the top level.");
}

// Open every closed ancestor of `id` and page far enough through long
// member lists that `id` itself is on screen. True when anything changed.
function openPath(id) {
  let changed = false;
  let child = id;
  for (const ancestor of [...ancestorsOf(id).reverse(), ""]) {
    if (ancestor !== "" && !expanded.has(ancestor)) {
      expanded.add(ancestor);
      changed = true;
    }
    const index = tree.get(ancestor).children.indexOf(child);
    if (index >= (shown.get(ancestor) ?? SHOW_STEP)) {
      shown.set(ancestor, Math.ceil((index + 1) / SHOW_STEP) * SHOW_STEP);
      changed = true;
    }
    child = ancestor;
  }
  return changed;
}

function reveal(id) {
  if (!tree || !tree.has(id)) {
    return;
  }
  if (openPath(id)) {
    recompute(id);
  }
}

function revealMany(ids) {
  let changed = false;
  for (const id of ids) {
    if (tree.has(id) && openPath(id)) {
      changed = true;
    }
  }
  if (changed) {
    recompute(selected || undefined);
  }
  return changed;
}

// Move the camera only when the node (and, if asked, its members) would be
// off screen. Never zoom out so far that names become unreadable.
function keepInView(id, withChildren) {
  const body = bodyFor(id);
  if (!body) {
    return;
  }
  const ids = new Set([body.id]);
  if (withChildren) {
    for (const [from, to] of treeLinks) {
      if (from === body.id) {
        ids.add(to);
      }
    }
  }
  const box = bounds(ids);
  if (!box) {
    return;
  }
  const free = freeArea();
  const a = toScreen(box.x1, box.y1);
  const b = toScreen(box.x2, box.y2);
  if (a.x < free.x1 || b.x > free.x2 || a.y < free.y1 || b.y > free.y2) {
    cam.fit = { until: now() + 0.9, ids, zoomIn: false, floor: 0.55 };
  }
}

// Start with the folder structure open, files closed: a map of the repository
// small enough to read, which the user then opens where they need.
function autoOpen() {
  recompute();
  const queue = [...tree.get("").children];
  while (queue.length > 0 && bodies.size < 24) {
    const id = queue.shift();
    const item = tree.get(id);
    if (item.kind !== "package" || item.children.length === 0 || bodies.size + Math.min(item.children.length, SHOW_STEP) > 32) {
      continue;
    }
    expanded.add(id);
    recompute();
    queue.push(...item.children);
  }
}

/* ---------- Entry points ---------- */

function entryPointIds() {
  return [...symbols.values()].filter((node) => node.is_entrypoint).map((node) => node.id);
}

function goToEntryPoints() {
  if (!tree) {
    return;
  }
  const ids = entryPointIds();
  if (ids.length === 0) {
    announce("No entry point is recorded in this graph.");
    return;
  }
  // A function the __main__ guard calls is the place to start; fall back to
  // the entry module when only a module is flagged.
  const functions = ids.filter((id) => (symbols.get(id)?.kind ?? "module") !== "module");
  const primary = functions[0] ?? ids[0];
  // Bring every entry file into view (each carries the gold marker) without
  // opening them all, then open and center only the primary entry point.
  const files = ids.map((id) => (symbols.get(id)?.kind === "module" ? id : tree.get(id)?.parent)).filter(Boolean);
  revealMany(files);
  focusOn(primary);
  announce(`${ids.length} entry ${ids.length === 1 ? "point" : "points"}. Starting at ${nameOf(primary)}.`);
}

/* ---------- Selection and focus ---------- */

function focusOn(id) {
  if (!tree || !tree.has(id)) {
    return;
  }
  reveal(id);
  select(id);
  centerOn(id);
}

function centerOn(id) {
  const body = bodyFor(id);
  if (body) {
    cam.follow = body.id;
    cam.followUntil = now() + 1.4;
    cam.fit = null;
    cam.tk = Math.max(cam.tk, 0.9);
  }
}

function select(id) {
  ensureLinks();
  selected = id;
  pickedEdge = null;
  refreshFocus();
  showDetail(id);
  renderContext();
  announce(`${nameOf(id)} selected.`);
}

function clearSelection() {
  selected = "";
  pickedEdge = null;
  refreshFocus();
  if (impact) {
    showImpactOnly();
  } else {
    hideInspector();
  }
  renderContext();
}

function anchorBody() {
  if (hovered) {
    return hovered;
  }
  if (!selected) {
    return "";
  }
  const body = bodyFor(selected);
  return body ? body.id : "";
}

function refreshFocus() {
  focusBodies = null;
  focusEdges = null;
  stubs = [];
  if (pickedEdge && !hovered) {
    focusBodies = new Set([pickedEdge.a, pickedEdge.b]);
    focusEdges = new Set([pickedEdge.key]);
    return;
  }
  const anchor = anchorBody();
  if (!anchor) {
    return;
  }
  const hovering = anchor === hovered;
  if (!hovering && anchor === selected && expanded.has(selected)) {
    focusBodies = new Set([...bodies.values()].filter((body) => isWithin(body.treeId, selected)).map((body) => body.id));
    focusEdges = new Set(edges.filter((edge) => focusBodies.has(edge.a) || focusBodies.has(edge.b)).map((edge) => edge.key));
    for (const edge of edges) {
      if (focusEdges.has(edge.key)) {
        focusBodies.add(edge.a);
        focusBodies.add(edge.b);
      }
    }
    return;
  }
  const way = hovering ? "both" : direction;
  const steps = hovering ? 1 : depth;
  focusBodies = new Set([anchor]);
  focusEdges = new Set();
  let frontier = [anchor];
  for (let step = 0; step < steps; step += 1) {
    const next = [];
    for (const id of frontier) {
      for (const edge of edgesByBody.get(id) ?? []) {
        let other = "";
        if ((way === "out" || way === "both") && edge.a === id) {
          other = edge.b;
        } else if ((way === "in" || way === "both") && edge.b === id) {
          other = edge.a;
        }
        if (!other) {
          continue;
        }
        focusEdges.add(edge.key);
        if (!focusBodies.has(other)) {
          focusBodies.add(other);
          next.push(other);
        }
      }
    }
    frontier = next;
  }
  if (!hovering && filters.states.has("unresolved")) {
    const body = bodies.get(anchor);
    const own = body && isNode(body) ? [...subtree(body.treeId)] : [];
    const seen = new Set();
    for (const id of own) {
      for (const link of outIndex.get(id) ?? []) {
        if (link.target || !filters.kinds.has(link.kind) || !link.detail || seen.has(link.detail)) {
          continue;
        }
        seen.add(link.detail);
        stubs.push({ text: link.detail, kind: link.kind });
        if (stubs.length >= 9) {
          break;
        }
      }
      if (stubs.length >= 9) {
        break;
      }
    }
  }
}

/* ---------- Impact ---------- */

function changeSet(id) {
  const item = tree.get(id);
  if (!item) {
    return new Set();
  }
  return new Set(subtree(id));
}

function computeImpact(changed) {
  ensureLinks();
  const hits = new Map();
  for (const id of changed) {
    hits.set(id, { cls: "changed", hop: 0, from: null, link: null });
  }
  let queue = [...changed];
  while (queue.length) {
    const current = queue.shift();
    const here = hits.get(current);
    for (const link of inIndex.get(current) ?? []) {
      if (!filters.kinds.has(link.kind) || link.state !== "resolved" || hits.has(link.source)) {
        continue;
      }
      hits.set(link.source, { cls: here.hop === 0 ? "direct" : "transitive", hop: here.hop + 1, from: current, link });
      queue.push(link.source);
    }
  }
  queue = [...hits.keys()];
  while (queue.length) {
    const current = queue.shift();
    const here = hits.get(current);
    for (const link of inIndex.get(current) ?? []) {
      if (!filters.kinds.has(link.kind) || hits.has(link.source)) {
        continue;
      }
      if (link.state === "resolved" && here.cls !== "uncertain") {
        continue;
      }
      hits.set(link.source, { cls: "uncertain", hop: here.hop + 1, from: current, link });
      queue.push(link.source);
    }
  }
  return hits;
}

function simulate(id) {
  if (!tree || !id || !tree.has(id)) {
    return;
  }
  const changed = changeSet(id);
  if (changed.size === 0) {
    return;
  }
  const hits = computeImpact(changed);
  startImpact({ origin: id, changed, hits, recorded: false });
}

function playRecorded() {
  ensureLinks();
  const changed = new Set([...symbols.values()].filter((node) => node.mark === "changed").map((node) => node.id));
  const walked = computeImpact(changed);
  const hits = new Map();
  for (const node of symbols.values()) {
    if (!node.mark) {
      continue;
    }
    const path = walked.get(node.id);
    hits.set(node.id, {
      cls: node.mark,
      hop: path ? path.hop : RANK[node.mark],
      from: path ? path.from : null,
      link: path ? path.link : null,
    });
  }
  startImpact({ origin: "", changed, hits, recorded: true });
}

function startImpact(run) {
  impact = { ...run, start: now() + 0.3, lit: new Set() };
  impact.maxHop = Math.max(0, ...[...run.hits.values()].map((hit) => hit.hop));
  mapImpact();
  const origins = [...bodyHits.entries()].filter(([, hit]) => hit.hop === 0).map(([id]) => bodies.get(id)).filter(Boolean);
  for (const body of origins) {
    for (let ring = 0; ring < 3; ring += 1) {
      pulse(body.id, COLOR.changed, ring * 0.2, 1.1, 22, 2.5);
    }
  }
  const involved = new Set(bodyHits.keys());
  if (involved.size > 1) {
    cam.fit = { until: now() + 1.2, ids: involved, zoomIn: false };
  }
  paintWave();
  if (selected) {
    showDetail(selected);
  } else {
    showImpactOnly();
  }
  const counts = tally();
  announce(`Change reaches ${counts.direct + counts.transitive + counts.uncertain} symbols.`);
}

function mapImpact() {
  bodyHits = new Map();
  impactEdges = new Map();
  const pairs = new Map();
  for (const [id, hit] of impact.hits) {
    const key = rep.get(id);
    if (!key || !bodies.has(key)) {
      continue;
    }
    const current = bodyHits.get(key);
    if (!current) {
      bodyHits.set(key, { cls: hit.cls, hop: hit.hop, n: 1 });
    } else {
      current.n += 1;
      if (hit.hop < current.hop) {
        current.hop = hit.hop;
      }
      if (RANK[hit.cls] < RANK[current.cls]) {
        current.cls = hit.cls;
      }
    }
    if (hit.link) {
      const edgeKey = linkEdge.get(hit.link.id);
      if (edgeKey) {
        const old = impactEdges.get(edgeKey);
        if (!old || hit.hop < old.hop) {
          impactEdges.set(edgeKey, { hop: hit.hop, cls: hit.cls });
        }
      }
    }
    if (hit.from) {
      const from = rep.get(hit.from);
      if (from && from !== key) {
        const pair = `${from}>${key}`;
        const old = pairs.get(pair);
        if (!old || hit.hop < old.hop) {
          pairs.set(pair, { from, to: key, hop: hit.hop, cls: hit.cls });
        }
      }
    }
  }
  trails = [...pairs.values()];
}

function waveHop() {
  if (!impact) {
    return -1;
  }
  if (!motionOn) {
    return Infinity;
  }
  return (now() - impact.start) / WAVE_STEP;
}

function updateImpact() {
  if (!impact) {
    return;
  }
  const hop = waveHop();
  for (const [id, hit] of bodyHits) {
    if (hop >= hit.hop && !impact.lit.has(id)) {
      impact.lit.add(id);
      if (bodies.has(id)) {
        pulse(id, COLOR[hit.cls]);
      }
    }
  }
}

function clearImpact() {
  impact = null;
  bodyHits = new Map();
  impactEdges = new Map();
  trails = [];
  wave.hidden = true;
  if (selected) {
    showDetail(selected);
  } else {
    hideInspector();
  }
}

function tally() {
  const counts = { changed: 0, direct: 0, transitive: 0, uncertain: 0 };
  if (impact) {
    for (const hit of impact.hits.values()) {
      counts[hit.cls] += 1;
    }
  }
  return counts;
}

function paintWave() {
  if (!impact) {
    wave.hidden = true;
    return;
  }
  const counts = tally();
  const reached = counts.direct + counts.transitive + counts.uncertain;
  const text = $("#wave-text");
  text.replaceChildren();
  const subject = impact.recorded ? "The recorded change" : `Changing ${nameOf(impact.origin)}`;
  const strong = document.createElement("b");
  strong.textContent = subject;
  text.append(strong, reached === 0 ? " reaches nothing recorded" : ` reaches ${reached} ${reached === 1 ? "symbol" : "symbols"}`);
  for (const cls of ["direct", "transitive", "uncertain"]) {
    if (counts[cls] === 0) {
      continue;
    }
    const pill = document.createElement("span");
    pill.className = "pill";
    pill.style.setProperty("--c", COLOR[cls]);
    const dot = document.createElement("i");
    pill.append(dot, `${counts[cls]} ${cls}`);
    text.append(pill);
  }
  $("#wave-open").hidden = reached === 0;
  wave.hidden = false;
}

function openAffected() {
  if (!impact) {
    return;
  }
  const order = [...impact.hits.entries()].sort((a, b) => a[1].hop - b[1].hop).map(([id]) => id);
  revealMany(order.slice(0, OPEN_CAP));
  impact.start = now() + 0.4;
  impact.lit = new Set();
  cam.fit = { until: now() + 3, ids: null, zoomIn: true, hits: true };
  if (order.length > OPEN_CAP) {
    announce(`Opened the nearest ${OPEN_CAP} of ${order.length} affected symbols.`);
  }
}

function whySentence(id) {
  if (!impact) {
    return null;
  }
  const parts = [];
  let cursor = id;
  const seen = new Set();
  while (cursor && !seen.has(cursor)) {
    seen.add(cursor);
    const hit = impact.hits.get(cursor);
    if (!hit) {
      break;
    }
    parts.push({ name: nameOf(cursor), hit });
    cursor = hit.from;
  }
  return parts;
}

/* ---------- Motion ---------- */

// After a change every node slides to its new place once, then holds still.
function animate() {
  const t = now();
  for (const body of bodies.values()) {
    if (body.t0 === null) {
      continue;
    }
    const p = clamp((t - body.t0) / MOVE, 0, 1);
    const e = 1 - Math.pow(1 - p, 3);
    body.x = body.fx + (body.tx - body.fx) * e;
    body.y = body.fy + (body.ty - body.fy) * e;
    if (p >= 1) {
      body.t0 = null;
    }
  }
}

/* ---------- Camera ---------- */

function updateCamera(dt) {
  const t = now();
  if (cam.fit && t < cam.fit.until) {
    const box = bounds(cam.fit.hits ? new Set(bodyHits.keys()) : cam.fit.ids);
    if (box) {
      const free = freeArea();
      let k = clamp(Math.min((free.x2 - free.x1 - 60) / Math.max(box.w, 1), (free.y2 - free.y1 - 40) / Math.max(box.h, 1)), 0.05, 1.4);
      k = cam.fit.zoomIn ? k : Math.min(cam.tk, k);
      if (cam.fit.floor) {
        k = Math.max(k, Math.min(cam.fit.floor, cam.tk));
      }
      cam.tk = k;
      cam.tx = (box.x1 + box.x2) / 2 - ((free.x1 + free.x2) / 2 - W / 2) / cam.tk;
      cam.ty = (box.y1 + box.y2) / 2 - ((free.y1 + free.y2) / 2 - H / 2) / cam.tk;
    }
  } else if (cam.fit) {
    cam.fit = null;
  }
  if (cam.follow && t < cam.followUntil) {
    const body = bodies.get(cam.follow);
    if (body) {
      const free = freeArea();
      cam.tx = body.tx + body.w / 2 - ((free.x1 + free.x2) / 2 - W / 2) / cam.tk;
      cam.ty = body.ty - ((free.y1 + free.y2) / 2 - H / 2) / cam.tk;
    }
  } else {
    cam.follow = "";
  }
  const ease = reduceMotion.matches ? 1 : 1 - Math.pow(0.0015, dt);
  cam.x += (cam.tx - cam.x) * ease;
  cam.y += (cam.ty - cam.y) * ease;
  cam.k += (cam.tk - cam.k) * ease;
}

// Bounds use where nodes are going, not where they are mid-slide, so a fit
// started during a reflow lands on the final layout.
function bounds(ids) {
  let x1 = Infinity;
  let y1 = Infinity;
  let x2 = -Infinity;
  let y2 = -Infinity;
  for (const body of bodies.values()) {
    if (ids && !ids.has(body.id)) {
      continue;
    }
    x1 = Math.min(x1, body.tx - 16);
    y1 = Math.min(y1, body.ty - NODE_H / 2 - 12);
    x2 = Math.max(x2, body.tx + body.w + 16);
    y2 = Math.max(y2, body.ty + NODE_H / 2 + 12);
  }
  if (x1 === Infinity) {
    return null;
  }
  return { x1, y1, x2, y2, w: x2 - x1, h: y2 - y1 };
}

/* The part of the window that no floating panel covers. */
function freeArea() {
  const area = { x1: 0, y1: 72, x2: W, y2: H - 80 };
  if (W > 900) {
    const journeyPanel = $("#journey");
    const leftPanel = journey && !journeyPanel.hidden ? journeyPanel : $("#lens");
    if (visiblePanel(leftPanel)) {
      area.x1 = leftPanel.getBoundingClientRect().right;
    }
    if (!inspector.hidden) {
      area.x2 = inspector.getBoundingClientRect().left;
    }
    if (!wave.hidden) {
      area.y1 = wave.getBoundingClientRect().bottom;
    }
  }
  return area;
}

function fitAll() {
  cam.fit = { until: now() + 0.9, ids: null, zoomIn: true };
}

function zoomAt(sx, sy, factor) {
  const world = toWorld(sx, sy);
  const k = clamp(cam.k * factor, 0.04, 4);
  cam.k = cam.tk = k;
  cam.x = cam.tx = world.x - (sx - W / 2) / k;
  cam.y = cam.ty = world.y - (sy - H / 2) / k;
  cam.fit = null;
  cam.follow = "";
}

function toWorld(sx, sy) {
  return { x: (sx - W / 2) / cam.k + cam.x, y: (sy - H / 2) / cam.k + cam.y };
}

function toScreen(x, y) {
  return { x: (x - cam.x) * cam.k + W / 2, y: (y - cam.y) * cam.k + H / 2 };
}

function viewRect(margin) {
  const a = toWorld(-margin, -margin);
  const b = toWorld(W + margin, H + margin);
  return { x1: a.x, y1: a.y, x2: b.x, y2: b.y };
}

/* ---------- Frame ---------- */

let lastFrame = performance.now();
let shownZoom = "";

function frame(time) {
  const dt = Math.min(0.05, (time - lastFrame) / 1000);
  lastFrame = time;
  if (tree) {
    animate();
    updateCamera(dt);
    updateImpact();
    updateEmphasis(dt);
  }
  render();
  placeGrips();
  requestAnimationFrame(frame);
}

/* ---------- Resizable panels ---------- */

const lens = $("#lens");
const lensGrip = $("#lens-grip");
const inspectorGrip = $("#inspector-grip");

function visiblePanel(panel) {
  return !panel.hidden && getComputedStyle(panel).display !== "none";
}

function placeGrips() {
  placeGrip(lensGrip, lens, "right");
  placeGrip(inspectorGrip, inspector, "left");
}

function placeGrip(grip, panel, edge) {
  if (!visiblePanel(panel)) {
    grip.hidden = true;
    return;
  }
  const box = panel.getBoundingClientRect();
  grip.hidden = false;
  grip.style.top = `${box.top}px`;
  grip.style.height = `${box.height}px`;
  grip.style.left = `${(edge === "right" ? box.right : box.left) - 5}px`;
}

function restorePanelWidths() {
  const saved = (key) => {
    const value = Number(localStorage.getItem(key));
    return Number.isFinite(value) && value > 0 ? value : null;
  };
  const lensW = saved("cg-lens-w");
  const inspectorW = saved("cg-inspector-w");
  if (lensW) {
    document.documentElement.style.setProperty("--lens-w", `${lensW}px`);
  }
  if (inspectorW) {
    document.documentElement.style.setProperty("--inspector-w", `${inspectorW}px`);
  }
}

function dragWidth(grip, edge, variable, storeKey, min, max) {
  grip.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    grip.setPointerCapture(event.pointerId);
    grip.classList.add("dragging");
    document.body.classList.add("resizing");
    const move = (moveEvent) => {
      const raw = edge === "right"
        ? moveEvent.clientX - 12
        : window.innerWidth - 12 - moveEvent.clientX;
      const width = Math.round(Math.max(min, Math.min(max, raw)));
      document.documentElement.style.setProperty(variable, `${width}px`);
      localStorage.setItem(storeKey, String(width));
    };
    const up = () => {
      grip.classList.remove("dragging");
      document.body.classList.remove("resizing");
      grip.releasePointerCapture(event.pointerId);
      grip.removeEventListener("pointermove", move);
      grip.removeEventListener("pointerup", up);
    };
    grip.addEventListener("pointermove", move);
    grip.addEventListener("pointerup", up);
  });
}

restorePanelWidths();
dragWidth(lensGrip, "right", "--lens-w", "cg-lens-w", 180, 520);
dragWidth(inspectorGrip, "left", "--inspector-w", "cg-inspector-w", 260, 680);

function updateEmphasis(dt) {
  const ease = 1 - Math.pow(0.004, dt);
  const hop = waveHop();
  const impactLead = impact && !hovered && !pickedEdge;
  for (const body of bodies.values()) {
    let target = 1;
    if (focusBodies && !impactLead) {
      target = focusBodies.has(body.id) ? 1 : 0.22;
    } else if (impactLead) {
      const hit = bodyHits.get(body.id);
      target = hit && hop >= hit.hop ? 1 : 0.25;
      if (focusBodies && focusBodies.has(body.id)) {
        target = Math.max(target, 0.75);
      }
    }
    body.glow += (target - body.glow) * ease;
  }
  for (const edge of edges) {
    let target = 0.09;
    if (edge === hoveredEdge || edge === pickedEdge) {
      target = 1;
    } else if (focusEdges && !impactLead) {
      target = focusEdges.has(edge.key) ? 0.95 : 0.03;
    } else if (impactLead) {
      const hit = impactEdges.get(edge.key);
      target = hit && hop >= hit.hop - 0.1 ? 0.9 : 0.04;
    }
    edge.glow += (target - edge.glow) * ease;
  }
}

function render() {
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  drawBackdrop();
  if (!tree) {
    return;
  }
  const k = cam.k;
  ctx.setTransform(DPR * k, 0, 0, DPR * k, DPR * (W / 2 - cam.x * k), DPR * (H / 2 - cam.y * k));
  drawTreeLinks();
  drawEdges();
  drawParticles();
  drawTrails();
  drawLeaving();
  drawNodes();
  drawEffects();
  drawStubs();
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  const zoom = `${Math.round(cam.k * 100)}%`;
  if (zoom !== shownZoom) {
    shownZoom = zoom;
    $("#zoom-level").textContent = zoom;
  }
}

function drawBackdrop() {
  ctx.fillStyle = COLOR.sheet;
  ctx.fillRect(0, 0, W, H);
  let step = 44 * cam.k;
  while (step < 22) {
    step *= 2;
  }
  while (step > 88) {
    step /= 2;
  }
  const ox = (((W / 2 - cam.x * cam.k) % step) + step) % step;
  const oy = (((H / 2 - cam.y * cam.k) % step) + step) % step;
  ctx.fillStyle = "rgba(150, 172, 214, 0.06)";
  for (let x = ox; x < W; x += step) {
    for (let y = oy; y < H; y += step) {
      ctx.fillRect(x - 0.75, y - 0.75, 1.5, 1.5);
    }
  }
  if (vignette) {
    ctx.fillStyle = vignette;
    ctx.fillRect(0, 0, W, H);
  }
}

// The branches: a parent's right edge to each member's left edge.
function drawTreeLinks() {
  ctx.beginPath();
  for (const [from, to] of treeLinks) {
    const p = bodies.get(from);
    const q = bodies.get(to);
    if (!p || !q) {
      continue;
    }
    const sx = p.x + p.w;
    const ex = q.x;
    const mid = sx + Math.max(12, (ex - sx) / 2);
    ctx.moveTo(sx, p.y);
    ctx.bezierCurveTo(mid, p.y, mid, q.y, ex, q.y);
  }
  ctx.lineWidth = 1.2 / cam.k;
  ctx.strokeStyle = "rgba(150, 172, 214, 0.34)";
  ctx.stroke();
}

const KIND_OFFSET = { CALLS: 0, IMPORTS: -5, INHERITS: 5 };

// A relationship curve between two nodes. Nodes in different columns join
// side to side; nodes in the same column loop out to the right.
function relGeometry(p, q, kind) {
  const o = KIND_OFFSET[kind] ?? 0;
  const pl = p.x;
  const pr = p.x + p.w;
  const ql = q.x;
  const qr = q.x + q.w;
  const sy = p.y + o;
  const ey = q.y + o;
  if (ql > pr + 8) {
    const span = (ql - pr) / 2;
    return { sx: pr, sy, c1x: pr + span, c1y: sy, c2x: ql - span, c2y: ey, ex: ql, ey };
  }
  if (qr < pl - 8) {
    const span = (pl - qr) / 2;
    return { sx: pl, sy, c1x: pl - span, c1y: sy, c2x: qr + span, c2y: ey, ex: qr, ey };
  }
  const out = 34 + Math.min(240, Math.abs(ey - sy) * 0.3) * (kind === "CALLS" ? 1 : kind === "IMPORTS" ? 1.25 : 1.5);
  const edge = Math.max(pr, qr);
  return { sx: pr, sy, c1x: edge + out, c1y: sy, c2x: edge + out, c2y: ey, ex: qr, ey };
}

function bez(g, t) {
  const u = 1 - t;
  const a = u * u * u;
  const b = 3 * u * u * t;
  const c = 3 * u * t * t;
  const d = t * t * t;
  return {
    x: a * g.sx + b * g.c1x + c * g.c2x + d * g.ex,
    y: a * g.sy + b * g.c1y + c * g.c2y + d * g.ey,
  };
}

function drawEdges() {
  const k = cam.k;
  const hop = waveHop();
  for (const edge of edges) {
    const p = bodies.get(edge.a);
    const q = bodies.get(edge.b);
    if (!p || !q) {
      edge.g = null;
      continue;
    }
    const g = relGeometry(p, q, edge.kind);
    edge.g = g;
    if (edge.glow < 0.02) {
      continue;
    }
    const lit = impact && !hovered ? impactEdges.get(edge.key) : null;
    const color = lit && hop >= lit.hop - 0.1 ? COLOR[lit.cls] : COLOR[edge.kind];
    const width = (1 + Math.log2(edge.count) * 0.5) * (edge.glow > 0.6 ? 1.4 : 1);
    ctx.beginPath();
    ctx.moveTo(g.sx, g.sy);
    ctx.bezierCurveTo(g.c1x, g.c1y, g.c2x, g.c2y, g.ex, g.ey);
    ctx.lineWidth = width / k;
    ctx.strokeStyle = tint(color, edge.glow * 0.85);
    ctx.setLineDash(edge.resolved === 0 ? [6 / k, 5 / k] : []);
    ctx.stroke();
    ctx.setLineDash([]);
    if (edge.glow > 0.25) {
      const angle = Math.atan2(g.ey - g.c2y, g.ex - g.c2x);
      const size = (5 + width) / k;
      ctx.beginPath();
      ctx.moveTo(g.ex, g.ey);
      ctx.lineTo(g.ex - Math.cos(angle - 0.45) * size, g.ey - Math.sin(angle - 0.45) * size);
      ctx.lineTo(g.ex - Math.cos(angle + 0.45) * size, g.ey - Math.sin(angle + 0.45) * size);
      ctx.closePath();
      ctx.fillStyle = tint(color, edge.glow * 0.95);
      ctx.fill();
    }
  }
}

// Moving dots only on the relationships you are looking at, to show which
// way they point. Everything else stays still.
function drawParticles() {
  if (!motionOn) {
    return;
  }
  const k = cam.k;
  const t = now();
  ctx.globalCompositeOperation = "lighter";
  for (const edge of edges) {
    if (!edge.g || edge.glow < 0.6) {
      continue;
    }
    const g = edge.g;
    const len = Math.max(1, Math.hypot(g.ex - g.sx, g.ey - g.sy) + Math.abs(g.c1x - g.sx));
    const n = Math.min(3, 1 + Math.floor(Math.log2(edge.count)));
    ctx.fillStyle = tint(COLOR[edge.kind], 0.9 * edge.glow);
    ctx.beginPath();
    for (let i = 0; i < n; i += 1) {
      const at = bez(g, ((t * SPEED[edge.kind]) / len + i / n + edge.seed) % 1);
      ctx.moveTo(at.x + 2.4 / k, at.y);
      ctx.arc(at.x, at.y, 2.4 / k, 0, Math.PI * 2);
    }
    ctx.fill();
  }
  ctx.globalCompositeOperation = "source-over";
}

// Unresolved names the selected node reaches for, listed to its right.
function drawStubs() {
  if (stubs.length === 0) {
    return;
  }
  const body = bodies.get(anchorBody());
  if (!body || treeLinks.some(([from]) => from === body.id)) {
    return;
  }
  const k = cam.k;
  const x0 = body.x + body.w;
  const x1 = x0 + 46;
  const gap = 20;
  const top = body.y - ((stubs.length - 1) * gap) / 2;
  ctx.font = `400 11px ${FACE}`;
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.lineWidth = 1 / k;
  stubs.forEach((stub, index) => {
    const y = top + index * gap;
    ctx.setLineDash([2 / k, 3 / k]);
    ctx.beginPath();
    ctx.moveTo(x0, body.y);
    ctx.bezierCurveTo(x0 + 23, body.y, x0 + 23, y, x1, y);
    ctx.strokeStyle = tint(COLOR[stub.kind], 0.55);
    ctx.stroke();
    ctx.setLineDash([]);
    if (k * 11 >= 5) {
      ctx.fillStyle = COLOR.mist;
      ctx.fillText(`${stub.text} ?`, x1 + 4, y);
    }
  });
}

function drawTrails() {
  if (!impact || !motionOn) {
    return;
  }
  const hop = waveHop();
  const k = cam.k;
  ctx.globalCompositeOperation = "lighter";
  for (const trail of trails) {
    if (hop < trail.hop - 1 || hop > trail.hop + 0.35) {
      continue;
    }
    const from = bodies.get(trail.from);
    const to = bodies.get(trail.to);
    if (!from || !to) {
      continue;
    }
    const progress = clamp(hop - (trail.hop - 1), 0, 1);
    const head = easeInOut(progress);
    const fadeOut = hop > trail.hop ? 1 - (hop - trail.hop) / 0.35 : 1;
    const g = relGeometry(from, to, "CALLS");
    const color = COLOR[trail.cls];
    ctx.beginPath();
    ctx.moveTo(g.sx, g.sy);
    const steps = 24;
    for (let i = 1; i <= steps; i += 1) {
      const at = bez(g, (i / steps) * head);
      ctx.lineTo(at.x, at.y);
    }
    ctx.lineWidth = 2.4 / k;
    ctx.strokeStyle = tint(color, 0.5 * fadeOut);
    ctx.stroke();
    const at = bez(g, head);
    ctx.beginPath();
    ctx.arc(at.x, at.y, 4.5 / k, 0, Math.PI * 2);
    ctx.fillStyle = tint("#ffffff", 0.85 * fadeOut);
    ctx.fill();
  }
  ctx.globalCompositeOperation = "source-over";
}

function pulse(id, color, delay = 0, dur = 0.8, spread = 14, width = 2) {
  if (!motionOn) {
    return;
  }
  effects.push({ id, color, t0: now() + delay, dur, spread, width });
}

function drawEffects() {
  const t = now();
  const k = cam.k;
  effects = effects.filter((effect) => t < effect.t0 + effect.dur);
  for (const effect of effects) {
    const body = bodies.get(effect.id);
    if (t < effect.t0 || !body) {
      continue;
    }
    const p = (t - effect.t0) / effect.dur;
    const grow = (1 - Math.pow(1 - p, 3)) * effect.spread;
    roundRect(body.x - grow, body.y - NODE_H / 2 - grow, body.w + grow * 2, NODE_H + grow * 2, 7 + grow);
    ctx.lineWidth = (effect.width * (1 - p * 0.6)) / k;
    ctx.strokeStyle = tint(effect.color, 0.7 * (1 - p));
    ctx.stroke();
  }
}

// Closed members slide back into the node that now stands for them.
function drawLeaving() {
  const t = now();
  leaving = leaving.filter((ghost) => t - ghost.t0 < MOVE);
  for (const ghost of leaving) {
    const p = easeInOut((t - ghost.t0) / MOVE);
    const target = bodies.get(ghost.to);
    const b = ghost.body;
    const x = target ? b.x + (target.tx - b.x) * p : b.x;
    const y = target ? b.y + (target.ty - b.y) * p : b.y;
    const color = COLOR[b.kind] ?? COLOR.mist;
    ctx.globalAlpha = 1 - p;
    roundRect(x, y - NODE_H / 2, b.w, NODE_H, 7);
    ctx.fillStyle = mix(COLOR.sheet, color, 0.16);
    ctx.fill();
    ctx.lineWidth = 1 / cam.k;
    ctx.strokeStyle = tint(color, 0.5);
    ctx.stroke();
    ctx.globalAlpha = 1;
  }
}

function drawNodes() {
  const k = cam.k;
  const hop = waveHop();
  const view = viewRect(80);
  const showText = k * 12 >= 5;
  const chosen = selected ? bodyFor(selected)?.id ?? "" : "";
  for (const body of bodies.values()) {
    if (body.x > view.x2 || body.x + body.w < view.x1 || body.y - NODE_H > view.y2 || body.y + NODE_H < view.y1) {
      continue;
    }
    const hit = bodyHits.get(body.id);
    const lit = hit && hop >= hit.hop;
    const accent = lit ? COLOR[hit.cls] : COLOR[body.kind] ?? COLOR.mist;
    const entry = isNode(body) && symbols.get(body.treeId)?.is_entrypoint;
    const isChosen = body.id === chosen;
    const isHovered = body.id === hovered;
    const x = body.x;
    const top = body.y - NODE_H / 2;
    ctx.globalAlpha = 0.3 + 0.7 * body.glow;
    roundRect(x, top, body.w, NODE_H, 7);
    ctx.fillStyle = mix(COLOR.sheet, accent, lit ? 0.36 : body.kind === "more" ? 0.05 : isHovered ? 0.26 : 0.15);
    ctx.fill();
    ctx.lineWidth = (isChosen ? 2 : 1) / k;
    ctx.strokeStyle = isChosen ? COLOR.ink : entry ? tint(COLOR.entry, 0.95) : tint(accent, isHovered ? 0.95 : 0.5);
    ctx.setLineDash(body.kind === "more" ? [4 / k, 3 / k] : []);
    ctx.stroke();
    ctx.setLineDash([]);

    const mx = x + 13;
    if (entry) {
      ctx.beginPath();
      ctx.moveTo(mx - 3.5, body.y - 4.5);
      ctx.lineTo(mx - 3.5, body.y + 4.5);
      ctx.lineTo(mx + 4.5, body.y);
      ctx.closePath();
      ctx.fillStyle = COLOR.entry;
      ctx.fill();
    } else if (body.kind !== "more") {
      ctx.beginPath();
      if (body.kind === "package" || body.kind === "root") {
        roundRect(mx - 4, body.y - 4, 8, 8, 2);
      } else {
        ctx.arc(mx, body.y, 3.8, 0, Math.PI * 2);
      }
      ctx.fillStyle = accent;
      ctx.fill();
    }

    if (showText) {
      ctx.textBaseline = "middle";
      ctx.textAlign = "left";
      ctx.font = nodeFont(body.kind);
      ctx.fillStyle = body.kind === "more" ? COLOR.mist : COLOR.ink;
      ctx.fillText(body.name, x + 24, body.y + 0.5);
      if (body.toggle) {
        const right = x + body.w;
        ctx.textAlign = "right";
        ctx.font = COUNT_FONT;
        ctx.fillStyle = COLOR.mist;
        ctx.fillText(body.count, right - 22, body.y + 0.5);
        ctx.beginPath();
        if (body.toggle === "closed") {
          ctx.moveTo(right - 14, body.y - 4);
          ctx.lineTo(right - 14, body.y + 4);
          ctx.lineTo(right - 8, body.y);
        } else {
          ctx.moveTo(right - 15, body.y - 2.5);
          ctx.lineTo(right - 7, body.y - 2.5);
          ctx.lineTo(right - 11, body.y + 3.5);
        }
        ctx.closePath();
        ctx.fillStyle = body.toggle === "closed" ? COLOR.ink : COLOR.mist;
        ctx.fill();
      }
      if (lit && hit.n > 1) {
        const label = String(hit.n);
        ctx.font = `600 10px ${FACE}`;
        const w = measure(label, ctx.font) + 10;
        roundRect(x + body.w - w / 2, top - 8, w, 15, 7.5);
        ctx.fillStyle = COLOR[hit.cls];
        ctx.fill();
        ctx.textAlign = "center";
        ctx.fillStyle = "#1a1206";
        ctx.fillText(label, x + body.w, top - 0.5);
      }
    }
    ctx.globalAlpha = 1;
  }
}

/* ---------- Pointer ---------- */

let press = null;
let pinch = null;
let lastClick = null;
const pointers = new Map();

canvas.addEventListener("pointerdown", (event) => {
  if (!tree) {
    return;
  }
  canvas.setPointerCapture(event.pointerId);
  pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  menu.hidden = true;
  closeMatches();
  if (pointers.size === 2) {
    const [a, b] = [...pointers.values()];
    pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), k: cam.k };
    press = null;
    return;
  }
  if (event.button !== 0) {
    return;
  }
  press = { sx: event.clientX, sy: event.clientY, x0: cam.x, y0: cam.y, moved: false };
});

canvas.addEventListener("pointermove", (event) => {
  if (!tree) {
    return;
  }
  if (pointers.has(event.pointerId)) {
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  }
  if (pinch && pointers.size === 2) {
    const [a, b] = [...pointers.values()];
    const d = Math.hypot(a.x - b.x, a.y - b.y);
    zoomAt((a.x + b.x) / 2, (a.y + b.y) / 2, (pinch.k * (d / pinch.d)) / cam.k);
    return;
  }
  if (press) {
    const dx = event.clientX - press.sx;
    const dy = event.clientY - press.sy;
    if (!press.moved && Math.hypot(dx, dy) > 4) {
      press.moved = true;
      canvas.classList.add("dragging");
      tooltip.hidden = true;
    }
    if (press.moved) {
      cam.x = cam.tx = press.x0 - dx / cam.k;
      cam.y = cam.ty = press.y0 - dy / cam.k;
      cam.fit = null;
      cam.follow = "";
    }
    return;
  }
  hover(event.clientX, event.clientY);
});

canvas.addEventListener("pointerup", (event) => {
  pointers.delete(event.pointerId);
  if (pointers.size < 2) {
    pinch = null;
  }
  canvas.classList.remove("dragging");
  if (!press) {
    return;
  }
  const done = press;
  press = null;
  if (!done.moved) {
    click(event.clientX, event.clientY);
  }
});

canvas.addEventListener("pointercancel", (event) => {
  pointers.delete(event.pointerId);
  pinch = null;
  press = null;
});

canvas.addEventListener("pointerleave", () => {
  if (hovered || hoveredEdge) {
    hovered = "";
    hoveredEdge = null;
    refreshFocus();
  }
  tooltip.hidden = true;
});

canvas.addEventListener(
  "wheel",
  (event) => {
    if (!tree) {
      return;
    }
    event.preventDefault();
    const scale = event.deltaMode === 1 ? 16 : 1;
    zoomAt(event.clientX, event.clientY, Math.exp(-event.deltaY * scale * (event.ctrlKey ? 0.01 : 0.0016)));
  },
  { passive: false },
);

canvas.addEventListener("contextmenu", (event) => {
  event.preventDefault();
  if (!tree) {
    return;
  }
  const target = targetAt(event.clientX, event.clientY);
  if (target.type === "body" && isNode(target.body)) {
    openMenu(target, event.clientX, event.clientY);
  }
});

function targetAt(sx, sy) {
  const body = bodyAt(sx, sy);
  if (body) {
    const world = toWorld(sx, sy);
    const onToggle = Boolean(body.toggle) && world.x >= body.x + body.w - body.toggleW;
    return { type: "body", body, id: body.treeId, onToggle };
  }
  const edge = edgeAt(sx, sy);
  if (edge) {
    return { type: "edge", edge };
  }
  return { type: "none" };
}

function bodyAt(sx, sy) {
  const world = toWorld(sx, sy);
  const pad = 3 / cam.k;
  for (const body of bodies.values()) {
    if (world.x >= body.x - pad && world.x <= body.x + body.w + pad && Math.abs(world.y - body.y) <= NODE_H / 2 + pad) {
      return body;
    }
  }
  return null;
}

function edgeAt(sx, sy) {
  const world = toWorld(sx, sy);
  let best = null;
  let bestD = 6 / cam.k;
  for (const edge of edges) {
    if (!edge.g || edge.glow < 0.1) {
      continue;
    }
    for (let i = 0; i <= 20; i += 1) {
      const at = bez(edge.g, i / 20);
      const d = Math.hypot(at.x - world.x, at.y - world.y);
      if (d < bestD) {
        bestD = d;
        best = edge;
      }
    }
  }
  return best;
}

function hover(sx, sy) {
  const target = targetAt(sx, sy);
  const node = target.type === "body" && isNode(target.body) ? target.body : null;
  const id = node ? node.id : "";
  const edge = target.type === "edge" ? target.edge : null;
  canvas.classList.toggle("over", target.type !== "none");
  if (id !== hovered || edge !== hoveredEdge) {
    hovered = id;
    hoveredEdge = edge;
    refreshFocus();
  }
  if (target.type === "body") {
    const body = target.body;
    if (body.kind === "more") {
      showTooltip(`${body.hidden} more in ${nameOf(body.treeId)}`, ["Click to show the next ones."], sx, sy);
      return;
    }
    if (body.kind === "root") {
      showTooltip("Repository", ["The tree starts here. Click an arrow to open a folder or file."], sx, sy);
      return;
    }
    const item = tree.get(body.treeId);
    const lines = [[item.kind === "package" ? "folder" : item.kind, item.path].filter(Boolean).join(" in ")];
    if (item.children.length > 0) {
      const action = expanded.has(body.treeId) ? "Click the arrow to close it." : "Click the arrow to open it.";
      lines.push(`${item.size - (item.symbol ? 1 : 0)} symbols inside. ${action}`);
    }
    const count = (edgesByBody.get(body.id) ?? []).length;
    if (count > 0) {
      lines.push(`${count} ${count === 1 ? "relationship" : "relationships"} with what is on screen.`);
    }
    const hit = bodyHits.get(body.id);
    if (hit && waveHop() >= hit.hop) {
      lines.push(hit.cls === "changed" ? "Changed" : `${hit.cls} impact, ${hit.hop} ${hit.hop === 1 ? "step" : "steps"} from the change`);
    }
    showTooltip(item.name, lines, sx, sy);
  } else if (target.type === "edge") {
    const e = target.edge;
    showTooltip(`${bodies.get(e.a).name} ${VERB[e.kind]} ${bodies.get(e.b).name}`, [
      `${e.count} recorded ${e.count === 1 ? "edge" : "edges"}${e.resolved < e.count ? `, ${e.count - e.resolved} candidate` : ""}. Click for evidence.`,
    ], sx, sy);
  } else {
    tooltip.hidden = true;
  }
}

function click(sx, sy) {
  const target = targetAt(sx, sy);
  const key = target.type === "body" ? target.body.id : target.type === "edge" ? target.edge.key : "none";
  const t = now();
  const double = lastClick && lastClick.key === key && t - lastClick.t < 0.34;
  lastClick = double ? null : { key, t };
  if (target.type === "body") {
    const body = target.body;
    if (body.kind === "more") {
      showMore(body.treeId);
    } else if (body.kind === "root") {
      if (double) {
        fitAll();
      } else {
        clearSelection();
      }
    } else if (target.onToggle) {
      toggle(body.treeId);
    } else if (double) {
      if (canExpand(body.treeId)) {
        toggle(body.treeId);
      }
    } else {
      select(body.treeId);
    }
    return;
  }
  if (target.type === "edge") {
    showEdge(target.edge);
  } else if (double) {
    fitAll();
  } else {
    clearSelection();
  }
}

function showTooltip(title, lines, sx, sy) {
  tooltip.replaceChildren();
  const head = document.createElement("b");
  head.textContent = title;
  tooltip.append(head);
  for (const line of lines) {
    if (!line) {
      continue;
    }
    const span = document.createElement("span");
    span.textContent = line;
    tooltip.append(span);
  }
  tooltip.hidden = false;
  const w = tooltip.offsetWidth;
  const h = tooltip.offsetHeight;
  tooltip.style.left = `${Math.min(sx + 16, W - w - 8)}px`;
  tooltip.style.top = `${Math.min(sy + 16, H - h - 8)}px`;
}

function openMenu(target, sx, sy) {
  menu.replaceChildren();
  const add = (label, run) => {
    const button = document.createElement("button");
    button.type = "button";
    button.setAttribute("role", "menuitem");
    button.textContent = label;
    button.addEventListener("click", () => {
      menu.hidden = true;
      run();
    });
    menu.append(button);
  };
  const id = target.id;
  if (canExpand(id)) {
    add(expanded.has(id) ? "Close" : "Open", () => toggle(id));
    add("Open everything inside", () => openAll(id));
  }
  add("Simulate a change here", () => {
    select(id);
    simulate(id);
  });
  if ((edgesByBody.get(target.body.id) ?? []).length > 0) {
    add("Open its neighbors", () => openNeighbors(id));
  }
  const parent = tree.get(id).parent;
  if (parent) {
    add(`Close ${tree.get(parent).name}`, () => {
      collapse(parent);
      select(parent);
    });
  }
  add("Center here", () => focusOn(id));
  menu.hidden = false;
  const w = menu.offsetWidth;
  const h = menu.offsetHeight;
  menu.style.left = `${Math.min(sx, W - w - 8)}px`;
  menu.style.top = `${Math.min(sy, H - h - 8)}px`;
  menu.querySelector("button")?.focus();
}

function openNeighbors(id) {
  const own = subtree(id);
  const others = new Set();
  for (const symbolId of own) {
    for (const link of [...(outIndex.get(symbolId) ?? []), ...(inIndex.get(symbolId) ?? [])]) {
      if (!link.target || !accepts(link)) {
        continue;
      }
      const other = link.source === symbolId ? link.target : link.source;
      if (!own.has(other)) {
        others.add(other);
      }
    }
  }
  revealMany([...others].slice(0, OPEN_CAP));
  select(id);
  window.setTimeout(() => {
    if (focusBodies) {
      cam.fit = { until: now() + 1.2, ids: new Set(focusBodies), zoomIn: false, floor: 0.45 };
    }
  }, 350);
}

/* ---------- Keyboard tree navigation ---------- */

function navigable() {
  return order.filter((id) => id !== ROOT && !id.startsWith("more:"));
}

function pickRow(id) {
  select(id);
  keepInView(id, false);
}

function stepRow(step) {
  const list = navigable();
  if (list.length === 0) {
    return;
  }
  const current = selected ? bodyFor(selected)?.id : null;
  const index = list.indexOf(current);
  const next = index === -1 ? (step > 0 ? 0 : list.length - 1) : clamp(index + step, 0, list.length - 1);
  pickRow(list[next]);
}

function stepIn() {
  if (!selected) {
    stepRow(1);
    return;
  }
  if (canExpand(selected) && !expanded.has(selected)) {
    expand(selected);
    return;
  }
  const first = treeLinks.find(([from, to]) => from === selected && !to.startsWith("more:"));
  if (first) {
    pickRow(first[1]);
  }
}

function stepOut() {
  if (!selected) {
    return;
  }
  if (expanded.has(selected)) {
    collapse(selected);
    return;
  }
  const parent = tree.get(selected)?.parent;
  if (parent) {
    pickRow(parent);
  }
}

/* ---------- Inspector ---------- */

function showDetail(id) {
  const item = tree.get(id);
  if (!item) {
    return;
  }
  inspector.hidden = false;
  const crumbs = $("#crumbs");
  crumbs.replaceChildren();
  for (const ancestor of ancestorsOf(id)) {
    if (ancestor === "") {
      continue;
    }
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = tree.get(ancestor).name;
    button.setAttribute("aria-label", `Go to ${tree.get(ancestor).name}`);
    button.addEventListener("click", () => focusOn(ancestor));
    if (crumbs.childElementCount > 0) {
      crumbs.append("/");
    }
    crumbs.append(button);
  }
  crumbs.hidden = crumbs.childElementCount === 0;
  $("#detail-title").textContent = item.name;
  const kind = $("#detail-kind");
  kind.replaceChildren();
  const swatch = document.createElement("i");
  swatch.className = "swatch";
  swatch.setAttribute("aria-hidden", "true");
  swatch.style.background = COLOR[item.kind];
  kind.append(swatch, item.kind === "package" ? "package folder" : item.kind);
  const node = item.symbol;
  if (node && node.mark) {
    kind.append(`, recorded as ${node.mark}`);
  }
  const rows = [];
  if (node) {
    rows.push(["Qualified name", node.qualified_name]);
    rows.push(["File", node.path]);
    rows.push(["Lines", lineSpan(node)]);
    if (node.mark) {
      rows.push(["Mark", `${node.mark} — from comparing two revisions, not a runtime guarantee anything breaks`]);
    }
  } else {
    rows.push(["Folder", item.path]);
  }
  if (item.children.length > 0) {
    rows.push(["Inside", `${item.size - (node ? 1 : 0)} symbols`]);
  }
  fillFields(rows);
  showRecorded(node);
  $("#edge-say").hidden = true;

  const actions = $("#actions");
  actions.replaceChildren();
  const action = (label, run, primary) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    if (primary) {
      button.className = "primary";
    }
    button.addEventListener("click", run);
    actions.append(button);
  };
  action("Simulate a change", () => simulate(id), true);
  if (canExpand(id)) {
    if (expanded.has(id)) {
      action("Close", () => {
        collapse(id);
        showDetail(id);
      });
    } else {
      action("Open", () => {
        reveal(id);
        expand(id);
        showDetail(id);
      });
    }
  }
  action("Open its neighbors", () => openNeighbors(id));
  action("Center", () => focusOn(id));
  if (node && (node.kind === "function" || node.kind === "method")) {
    action("Follow the calls", () => startJourney("follow-calls", id));
  }
  if (node && node.kind === "class") {
    action("Explore this class", () => startJourney("class", id));
  }
  if (node && node.kind === "module") {
    action("Tour this module", () => startJourney("module", id));
  }
  action("Who depends on this", () => startJourney("dependents", id));

  showSource(node);
  $("#neighborhood").hidden = false;
  fillRelations(id);
  fillImpact();
}

/* ---------- Source pane ---------- */

const PY_KEYWORDS = new Set(
  ("False None True and as assert async await break class continue def del elif else " +
    "except finally for from global if import in is lambda nonlocal not or pass raise " +
    "return try while with yield match case self cls")
    .split(" ")
);

function showSource(node) {
  const panel = $("#source");
  const noteEl = $("#source-note");
  sourceTicket += 1;
  if (!node) {
    panel.hidden = true;
    noteEl.hidden = true;
    return;
  }
  if (!node.path) {
    panel.hidden = true;
    noteEl.hidden = false;
    noteEl.textContent = "This graph file has no file path for this symbol.";
    return;
  }
  if (!sourceEnabled) {
    panel.hidden = true;
    noteEl.hidden = false;
    const span = lineSpan(node) ? ` at lines ${lineSpan(node)}` : "";
    noteEl.textContent =
      `Source text is not in this graph file. It was recorded in ${node.path}${span}. ` +
      "Reopen the viewer with --root to read it here.";
    return;
  }
  noteEl.hidden = true;
  panel.hidden = false;
  loadSource(node, sourceTicket);
}

async function loadSource(node, ticket) {
  $("#source-path").textContent = node.path;
  $("#source-lines").textContent = lineSpan(node) ? `lines ${lineSpan(node)}` : "";
  const status = $("#source-status");
  const code = $("#source-code");
  const cached = sourceCache.get(node.path);
  if (cached !== undefined) {
    renderSource(cached, node);
    return;
  }
  status.hidden = false;
  status.textContent = "Reading…";
  code.replaceChildren();
  try {
    const response = await fetch(`/source?path=${encodeURIComponent(node.path)}`);
    if (!response.ok) {
      throw new Error("missing");
    }
    const data = await response.json();
    sourceCache.set(node.path, data.text);
    if (ticket === sourceTicket) {
      renderSource(data.text, node);
    }
  } catch {
    if (ticket === sourceTicket) {
      code.replaceChildren();
      status.hidden = false;
      status.textContent = `Could not read ${node.path} on this machine.`;
    }
  }
}

function renderSource(text, node) {
  const code = $("#source-code");
  const scroll = $("#source-scroll");
  $("#source-status").hidden = true;
  code.replaceChildren();
  const start = Number.isInteger(node.start_line) ? node.start_line : null;
  const end = Number.isInteger(node.end_line) ? node.end_line : start;
  const highlight = pythonHighlighter();
  let firstHot = null;
  const lines = text.split("\n");
  lines.forEach((line, i) => {
    const lineNo = i + 1;
    const row = document.createElement("div");
    row.className = "row";
    if (start !== null && lineNo >= start && lineNo <= (end ?? start)) {
      row.classList.add("hot");
      if (!firstHot) {
        firstHot = row;
      }
    }
    const no = document.createElement("span");
    no.className = "no";
    no.textContent = String(lineNo);
    const body = document.createElement("span");
    body.className = "code";
    highlight(line, body, node);
    row.append(no, body);
    code.append(row);
  });
  if (firstHot) {
    const offset = firstHot.getBoundingClientRect().top - code.getBoundingClientRect().top;
    scroll.scrollTop = Math.max(0, offset - scroll.clientHeight / 2 + firstHot.offsetHeight / 2);
  } else {
    scroll.scrollTop = 0;
  }
}

function pythonHighlighter() {
  let triple = null;
  return (line, container, node) => {
    triple = tokenizeLine(line, container, triple, node);
  };
}

function tokenizeLine(line, container, triple, node) {
  const n = line.length;
  const plain = (cls, start, stop) => {
    if (stop <= start) {
      return;
    }
    const span = document.createElement("span");
    if (cls) {
      span.className = `tok-${cls}`;
    }
    span.textContent = line.slice(start, stop);
    container.append(span);
  };
  const link = (text) => {
    const span = document.createElement("span");
    span.className = "tok-link";
    span.textContent = text;
    span.setAttribute("role", "link");
    span.tabIndex = 0;
    const go = () => goToName(text, node);
    span.addEventListener("click", go);
    span.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        go();
      }
    });
    container.append(span);
  };

  let i = 0;
  if (triple) {
    const close = line.indexOf(triple);
    if (close === -1) {
      plain("str", 0, n);
      return triple;
    }
    plain("str", 0, close + 3);
    i = close + 3;
    triple = null;
  }

  let lastWord = "";
  while (i < n) {
    const ch = line[i];
    if (ch === "#") {
      plain("com", i, n);
      break;
    }
    if (ch === '"' || ch === "'") {
      if (line.slice(i, i + 3) === ch + ch + ch) {
        const delim = ch + ch + ch;
        const close = line.indexOf(delim, i + 3);
        if (close === -1) {
          plain("str", i, n);
          return delim;
        }
        plain("str", i, close + 3);
        i = close + 3;
        continue;
      }
      let j = i + 1;
      while (j < n) {
        if (line[j] === "\\") {
          j += 2;
          continue;
        }
        if (line[j] === ch) {
          j += 1;
          break;
        }
        j += 1;
      }
      plain("str", i, j);
      i = j;
      continue;
    }
    if (ch === "@" && line.slice(0, i).trim() === "") {
      let j = i + 1;
      while (j < n && /[A-Za-z0-9_.]/.test(line[j])) {
        j += 1;
      }
      plain("dec", i, j);
      i = j;
      continue;
    }
    if (ch >= "0" && ch <= "9") {
      let j = i + 1;
      while (j < n && /[0-9a-fA-FxXoObBeEjJ_.]/.test(line[j])) {
        j += 1;
      }
      plain("num", i, j);
      i = j;
      continue;
    }
    if (/[A-Za-z_]/.test(ch)) {
      let j = i + 1;
      while (j < n && /[A-Za-z0-9_]/.test(line[j])) {
        j += 1;
      }
      const word = line.slice(i, j);
      if (PY_KEYWORDS.has(word)) {
        plain("kw", i, j);
        lastWord = word;
      } else if (lastWord === "def" || lastWord === "class") {
        plain("def", i, j);
        lastWord = "";
      } else if (nameIndex.has(word)) {
        link(word);
        lastWord = "";
      } else {
        plain("", i, j);
        lastWord = "";
      }
      i = j;
      continue;
    }
    plain("", i, i + 1);
    i += 1;
  }
  return triple;
}

function goToName(name, fromNode) {
  const ids = nameIndex.get(name);
  if (!ids || ids.length === 0 || !tree) {
    return;
  }
  let best = ids.find((id) => tree.has(id));
  if (ids.length > 1 && fromNode && fromNode.path) {
    const sameFile = ids.find((id) => {
      const other = symbols.get(id);
      return tree.has(id) && other && other.path === fromNode.path && id !== fromNode.id;
    });
    if (sameFile) {
      best = sameFile;
    }
  }
  if (best) {
    focusOn(best);
  }
}

// Signature and docstring are recorded verbatim from the AST; show each row
// only when the node actually carries that text, and never invent either.
function showRecorded(node) {
  const signature = node && typeof node.signature === "string" ? node.signature : "";
  const doc = node && typeof node.doc === "string" ? node.doc : "";
  const sigWrap = $("#recorded-signature");
  const docWrap = $("#recorded-doc");
  if (signature) {
    $("#recorded-signature-text").textContent = signature;
  }
  sigWrap.hidden = !signature;
  if (doc) {
    $("#recorded-doc-text").textContent = doc;
  }
  docWrap.hidden = !doc;
  $("#recorded").hidden = !signature && !doc;
}

function fillFields(rows) {
  const fields = $("#detail-fields");
  fields.replaceChildren();
  for (const [term, value] of rows) {
    if (!value) {
      continue;
    }
    const dt = document.createElement("dt");
    dt.textContent = term;
    const dd = document.createElement("dd");
    dd.textContent = value;
    fields.append(dt, dd);
  }
}

function fillRelations(id) {
  const box = $("#relations");
  box.replaceChildren();
  const own = subtree(id);
  const container = tree.get(id).children.length > 0;
  for (const rel of REL) {
    if (!filters.kinds.has(rel.kind)) {
      continue;
    }
    const found = new Map();
    for (const symbolId of own) {
      const pool = rel.dir === "out" ? outIndex.get(symbolId) : inIndex.get(symbolId);
      for (const link of pool ?? []) {
        if (link.kind !== rel.kind || !link.target || !filters.states.has(link.state)) {
          continue;
        }
        const other = rel.dir === "out" ? link.target : link.source;
        if (own.has(other)) {
          continue;
        }
        const old = found.get(other);
        if (!old || link.state === "resolved") {
          found.set(other, link.state);
        }
      }
    }
    if (found.size === 0) {
      continue;
    }
    box.append(relationGroup(rel.label, COLOR[rel.kind], [...found.entries()].map(([other, state]) => ({ id: other, state }))));
  }
  if (filters.states.has("unresolved")) {
    const names = new Set();
    for (const symbolId of own) {
      for (const link of outIndex.get(symbolId) ?? []) {
        if (!link.target && link.detail && filters.kinds.has(link.kind)) {
          names.add(link.detail);
        }
      }
    }
    if (names.size > 0) {
      const group = document.createElement("div");
      group.className = "group";
      const head = document.createElement("h3");
      head.append("Unresolved names");
      const small = document.createElement("small");
      small.textContent = String(names.size);
      head.append(small);
      const chips = document.createElement("div");
      chips.className = "chips";
      const sorted = [...names].sort();
      for (const name of sorted.slice(0, 18)) {
        const span = document.createElement("button");
        span.type = "button";
        span.disabled = true;
        span.dataset.state = "unresolved";
        span.textContent = name;
        chips.append(span);
      }
      if (sorted.length > 18) {
        const more = document.createElement("span");
        more.className = "more";
        more.textContent = `${sorted.length - 18} more`;
        chips.append(more);
      }
      group.append(head, chips);
      box.append(group);
    }
  }
  if (box.childElementCount === 0) {
    const empty = document.createElement("p");
    empty.style.cssText = "margin:0 0 12px;font-size:12px;color:var(--mist)";
    empty.textContent = "No recorded relationship leaves or enters this with the current filters.";
    box.append(empty);
  } else if (container) {
    const lead = document.createElement("p");
    lead.style.cssText = "margin:0 0 8px;font-size:12px;color:var(--mist)";
    lead.textContent = "Counted across everything inside, to symbols outside it.";
    box.prepend(lead);
  }
}

function relationGroup(label, color, items) {
  const group = document.createElement("div");
  group.className = "group";
  const head = document.createElement("h3");
  const swatch = document.createElement("i");
  swatch.className = "swatch";
  swatch.style.background = color;
  const small = document.createElement("small");
  small.textContent = String(items.length);
  head.append(swatch, label, small);
  const chips = document.createElement("div");
  chips.className = "chips";
  const seen = new Map();
  for (const entry of items) {
    seen.set(nameOf(entry.id), (seen.get(nameOf(entry.id)) ?? 0) + 1);
  }
  const chipName = (id) => {
    const parent = tree.get(id)?.parent;
    return seen.get(nameOf(id)) > 1 && parent ? `${nameOf(parent)}.${nameOf(id)}` : nameOf(id);
  };
  items.sort((a, b) => chipName(a.id).localeCompare(chipName(b.id)));
  for (const entry of items.slice(0, 16)) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.state = entry.state;
    button.textContent = chipName(entry.id);
    button.title = symbols.get(entry.id)?.qualified_name || nameOf(entry.id);
    button.addEventListener("click", () => focusOn(entry.id));
    chips.append(button);
  }
  if (items.length > 16) {
    const more = document.createElement("span");
    more.className = "more";
    more.textContent = `${items.length - 16} more`;
    chips.append(more);
  }
  group.append(head, chips);
  return group;
}

/* A clicked relationship is a rollup of one or more recorded edges that share
   the same two on-screen nodes and kind. A single edge shows the symbols it
   connects and one factual sentence; a rollup says plainly how many edges it
   stands for and lists them, so it never reads as one source-level edge. The
   source is always the dependent and the target the dependency, for calls,
   imports and inheritance alike. Nothing here is invented: every field and
   every sentence is built from the recorded edge and its evidence. */

const EVIDENCE_CAP = 40;

function qualifiedOf(id) {
  const node = symbols.get(id);
  return (node && node.qualified_name) || nameOf(id);
}

function kindOf(id) {
  return symbols.get(id)?.kind ?? tree.get(id)?.kind ?? "";
}

function edgeLocation(evidence) {
  if (!evidence || !evidence.path) {
    return "";
  }
  return evidence.line !== null && evidence.line !== undefined
    ? `${evidence.path}:${evidence.line}`
    : evidence.path;
}

// One sentence stating exactly what a single recorded edge records. Candidate
// edges are phrased as unverified so a guess is never read as a fact.
function singleEdgeSentence(link) {
  const src = qualifiedOf(link.source);
  const tgt = qualifiedOf(link.target);
  const at = edgeLocation(link.evidence) ? ` at ${edgeLocation(link.evidence)}` : "";
  if (link.state === "candidate") {
    return `${src} may ${VERB_BASE[link.kind]} ${tgt} (candidate ${link.kind}, not verified)${at}.`;
  }
  return `${src} ${VERB[link.kind]} ${tgt} (resolved ${link.kind})${at}.`;
}

function rollupSentence(edge, fromName, toName) {
  const candidate = edge.count - edge.resolved;
  const breakdown = candidate > 0 ? `${edge.resolved} resolved, ${candidate} candidate` : `${edge.resolved} resolved`;
  return `This line summarises ${edge.count} recorded ${edge.kind} edges from ${fromName} to ${toName} — ${breakdown}. It is not a single edge.`;
}

function contributingEdges(edge) {
  const group = document.createElement("div");
  group.className = "group";
  const head = document.createElement("h3");
  head.append("Contributing edges");
  const small = document.createElement("small");
  small.textContent = String(edge.count);
  head.append(small);
  const list = document.createElement("ul");
  list.className = "evidence";
  for (const link of edge.links.slice(0, EVIDENCE_CAP)) {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = `${qualifiedOf(link.source)} ${VERB[link.kind]} ${qualifiedOf(link.target)}${link.state === "candidate" ? " (candidate)" : ""}`;
    button.title = "Go to the source symbol";
    button.setAttribute("aria-label", `Go to ${qualifiedOf(link.source)}`);
    button.addEventListener("click", () => focusOn(link.source));
    const where = document.createElement("span");
    const loc = edgeLocation(link.evidence);
    where.textContent = ` ${loc}${link.evidence.method ? `, ${link.evidence.method}` : ""}`;
    li.append(button, where);
    list.append(li);
  }
  if (edge.links.length > EVIDENCE_CAP) {
    const li = document.createElement("li");
    li.textContent = `${edge.links.length - EVIDENCE_CAP} more not shown`;
    list.append(li);
  }
  group.append(head, list);
  return group;
}

function showEdge(edge) {
  pickedEdge = edge;
  selected = "";
  refreshFocus();
  inspector.hidden = false;
  $("#crumbs").replaceChildren();

  const rollup = edge.count > 1;
  const fromName = nameOf(bodies.get(edge.a).treeId);
  const toName = nameOf(bodies.get(edge.b).treeId);
  $("#detail-title").textContent = `${fromName} ${VERB[edge.kind]} ${toName}`;

  const kind = $("#detail-kind");
  kind.replaceChildren();
  const stroke = document.createElement("i");
  stroke.className = "stroke";
  stroke.setAttribute("aria-hidden", "true");
  stroke.style.borderColor = COLOR[edge.kind];
  if (edge.resolved === 0) {
    stroke.style.borderTopStyle = "dashed";
  }
  const state = rollup
    ? `${edge.resolved} resolved, ${edge.count - edge.resolved} candidate`
    : edge.links[0].state;
  kind.append(stroke, rollup ? `${edge.kind} · summarises ${edge.count} edges · ${state}` : `${edge.kind} · one recorded edge · ${state}`);

  const say = $("#edge-say");
  const candidate = edge.count - edge.resolved;
  say.textContent = rollup ? rollupSentence(edge, fromName, toName) : singleEdgeSentence(edge.links[0]);
  say.hidden = false;

  if (rollup) {
    fillFields([
      ["Relationship", edge.kind],
      ["Direction", "dependent → dependency"],
      ["Summarises", `${edge.count} edges`],
      ["Resolved", String(edge.resolved)],
      ["Candidate", String(candidate)],
    ]);
  } else {
    const link = edge.links[0];
    fillFields([
      ["Source", `${kindOf(link.source)} ${qualifiedOf(link.source)}`.trim()],
      ["Target", `${kindOf(link.target)} ${qualifiedOf(link.target)}`.trim()],
      ["Relationship", edge.kind],
      ["Direction", "dependent → dependency"],
      ["State", link.state],
      ["Evidence", edgeLocation(link.evidence)],
      ["Method", link.evidence.method],
    ]);
  }
  showRecorded(null);

  const actions = $("#actions");
  actions.replaceChildren();
  const both = document.createElement("button");
  both.type = "button";
  both.textContent = "Open both ends";
  both.addEventListener("click", () => {
    const ends = new Set();
    for (const link of edge.links.slice(0, OPEN_CAP)) {
      ends.add(link.source);
      ends.add(link.target);
    }
    revealMany([...ends]);
    cam.fit = { until: now() + 1.2, ids: null, zoomIn: false };
  });
  actions.append(both);

  $("#source-note").hidden = true;
  $("#source").hidden = true;
  $("#neighborhood").hidden = true;

  const box = $("#relations");
  box.replaceChildren();
  if (rollup) {
    box.append(contributingEdges(edge));
  }
  fillImpact();
  renderContext();
}

function showImpactOnly() {
  inspector.hidden = false;
  $("#crumbs").replaceChildren();
  $("#detail-title").textContent = impact.recorded ? "Recorded impact" : `Impact of ${nameOf(impact.origin)}`;
  $("#detail-kind").replaceChildren();
  fillFields([]);
  showRecorded(null);
  $("#edge-say").hidden = true;
  $("#actions").replaceChildren();
  $("#source-note").hidden = true;
  $("#neighborhood").hidden = true;
  $("#relations").replaceChildren();
  fillImpact(true);
}

function fillImpact(bare) {
  const box = $("#impact");
  box.replaceChildren();
  if (!impact) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  const head = document.createElement("h3");
  head.textContent = impact.recorded ? "Recorded impact" : `If ${nameOf(impact.origin)} changes`;
  const lead = document.createElement("p");
  lead.textContent = "Reach follows recorded calls, imports and inheritance backwards. A connection is structural. It does not mean the code is broken.";
  const counts = tally();
  const grid = document.createElement("div");
  grid.className = "tally";
  for (const cls of MARKS) {
    const cell = document.createElement("div");
    cell.style.setProperty("--c", COLOR[cls]);
    const strong = document.createElement("strong");
    strong.textContent = String(counts[cls]);
    cell.append(strong, cls);
    grid.append(cell);
  }
  const why = document.createElement("p");
  why.id = "why";
  why.hidden = true;
  if (bare) {
    box.append(lead, grid, why);
    box.style.borderTop = "0";
  } else {
    box.append(head, lead, grid, why);
    box.style.borderTop = "";
  }
  if (selected && impact.hits.has(selected)) {
    paintWhy(why, selected);
  }
  const reached = [...impact.hits.entries()].filter(([, hit]) => hit.cls !== "changed").sort((a, b) => a[1].hop - b[1].hop || RANK[a[1].cls] - RANK[b[1].cls]);
  if (reached.length === 0) {
    const none = document.createElement("p");
    none.textContent = "Nothing in this graph depends on it through a recorded edge. That is no known impact in this model, not proof of safety.";
    box.append(none);
    return;
  }
  const list = document.createElement("ul");
  list.className = "reach";
  for (const [id, hit] of reached.slice(0, 60)) {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    const dot = document.createElement("i");
    dot.className = "swatch";
    dot.setAttribute("aria-hidden", "true");
    dot.style.background = COLOR[hit.cls];
    const name = document.createElement("span");
    name.className = "name";
    name.textContent = nameOf(id);
    const small = document.createElement("small");
    small.textContent = `${hit.cls}, ${hit.hop} ${hit.hop === 1 ? "step" : "steps"}`;
    button.append(dot, name, small);
    button.addEventListener("click", () => focusOn(id));
    li.append(button);
    list.append(li);
  }
  box.append(list);
  if (reached.length > 60) {
    const more = document.createElement("p");
    more.textContent = `${reached.length - 60} more are lit on the map.`;
    box.append(more);
  }
}

function paintWhy(box, id) {
  const chain = whySentence(id);
  if (!chain || chain.length === 0) {
    return;
  }
  box.replaceChildren();
  if (chain[0].hit.cls === "changed") {
    const b = document.createElement("b");
    b.textContent = chain[0].name;
    box.append(b, " is part of the change.");
    box.hidden = false;
    return;
  }
  chain.forEach((part, index) => {
    const b = document.createElement("b");
    b.textContent = part.name;
    if (index > 0) {
      const prev = chain[index - 1].hit;
      const verb = prev.link ? VERB[prev.link.kind] : "reaches";
      box.append(index === 1 ? ` ${verb} ` : `, which ${verb} `, b);
      if (prev.link && prev.link.state === "candidate") {
        box.append(" (a candidate match)");
      }
    } else {
      box.append(b);
    }
  });
  box.append(chain[chain.length - 1].hit.cls === "changed" ? ", which changed." : ".");
  box.hidden = false;
}

function hideInspector() {
  inspector.hidden = true;
}

/* ---------- Search ---------- */

let searchHits = [];
let searchIndex = -1;
let searchTimer = 0;
let marksOnly = false;

const marksOnlyBox = $("#marks-only");
marksOnlyBox.addEventListener("change", () => {
  marksOnly = marksOnlyBox.checked;
  applySearch(search.value);
});

search.addEventListener("input", () => {
  window.clearTimeout(searchTimer);
  searchTimer = window.setTimeout(() => applySearch(search.value), 90);
});
search.addEventListener("focus", () => {
  if (search.value.trim()) {
    applySearch(search.value);
  }
});
search.addEventListener("keydown", (event) => {
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    moveSearch(event.key === "ArrowDown" ? 1 : -1);
  } else if (event.key === "Enter") {
    window.clearTimeout(searchTimer);
    applySearch(search.value);
    if (searchHits.length > 0) {
      event.preventDefault();
      pickHit(searchHits[Math.max(searchIndex, 0)].id);
    }
  } else if (event.key === "Escape") {
    search.value = "";
    applySearch("");
    search.blur();
  }
});

function applySearch(query) {
  matches.replaceChildren();
  searchHits = [];
  searchIndex = -1;
  search.removeAttribute("aria-activedescendant");
  const text = query.trim().toLowerCase();
  if (!tree || (text === "" && !marksOnly)) {
    closeMatches();
    return;
  }
  for (const item of tree.values()) {
    if (item.id === "") {
      continue;
    }
    const mark = item.symbol && item.symbol.mark;
    if (marksOnly && !mark) {
      continue;
    }
    const name = item.name.toLowerCase();
    const qualified = (item.symbol && item.symbol.qualified_name.toLowerCase()) || item.path.toLowerCase();
    let score = -1;
    if (text === "") {
      score = 0;
    } else if (name === text) {
      score = 0;
    } else if (name.startsWith(text)) {
      score = 1;
    } else if (name.includes(text)) {
      score = 2;
    } else if (qualified.includes(text)) {
      score = 3;
    }
    if (score >= 0) {
      searchHits.push({ id: item.id, score, item });
    }
  }
  searchHits.sort((a, b) => {
    if (marksOnly) {
      const rankOf = (hit) => (hit.item.symbol && hit.item.symbol.mark ? RANK[hit.item.symbol.mark] : MARKS.length);
      const byRank = rankOf(a) - rankOf(b);
      if (byRank !== 0) {
        return byRank;
      }
    }
    return a.score - b.score || a.item.name.length - b.item.name.length || a.item.name.localeCompare(b.item.name);
  });
  searchHits.slice(0, 12).forEach((hit, index) => {
    const li = document.createElement("li");
    li.setAttribute("role", "presentation");
    const button = document.createElement("button");
    button.type = "button";
    button.id = `match-${index}`;
    button.setAttribute("role", "option");
    button.setAttribute("aria-selected", "false");
    const dot = document.createElement("i");
    dot.className = "dot";
    dot.setAttribute("aria-hidden", "true");
    dot.style.background = COLOR[hit.item.kind];
    const name = document.createElement("span");
    name.className = "name";
    name.textContent = `${hit.item.name}`;
    const path = document.createElement("span");
    path.className = "path";
    path.textContent = `${hit.item.kind} in ${hit.item.path || "the repository"}`;
    button.append(dot, name, path);
    const mark = hit.item.symbol && hit.item.symbol.mark;
    if (mark) {
      const badge = document.createElement("span");
      badge.className = "mark";
      badge.style.color = COLOR[mark];
      badge.textContent = mark;
      button.append(badge);
      button.setAttribute("aria-label", `${hit.item.name}, ${hit.item.kind} in ${hit.item.path || "the repository"}, marked ${mark}`);
    }
    button.addEventListener("click", () => pickHit(hit.id));
    li.append(button);
    matches.append(li);
  });
  if (searchHits.length === 0 || searchHits.length > 12) {
    const status = document.createElement("li");
    status.setAttribute("role", "presentation");
    status.textContent =
      searchHits.length === 0
        ? text === "" && marksOnly
          ? "Nothing in this graph is marked."
          : "No symbol has that name."
        : text === ""
          ? `12 of ${searchHits.length} marked symbols.`
          : `12 of ${searchHits.length}. Keep typing to narrow.`;
    matches.append(status);
  }
  openMatches();
}

// Open or close the results listbox, keeping the combobox's ARIA state and the
// active-descendant pointer in step. Closing clears the keyboard cursor.
function openMatches() {
  matches.hidden = false;
  search.setAttribute("aria-expanded", "true");
}

function closeMatches() {
  matches.hidden = true;
  search.setAttribute("aria-expanded", "false");
  search.removeAttribute("aria-activedescendant");
}

function moveSearch(step) {
  if (searchHits.length === 0) {
    return;
  }
  const buttons = matches.querySelectorAll("button");
  searchIndex = clamp(searchIndex + step, 0, buttons.length - 1);
  buttons.forEach((button, index) => {
    const active = index === searchIndex;
    button.classList.toggle("active", active);
    button.setAttribute("aria-selected", String(active));
  });
  const active = buttons[searchIndex];
  if (active) {
    search.setAttribute("aria-activedescendant", active.id);
    active.scrollIntoView({ block: "nearest" });
  }
}

function pickHit(id) {
  closeMatches();
  search.blur();
  focusOn(id);
}

/* ---------- Guided journeys ---------- */

/* A journey is a step-by-step walk over recorded relationships. Every hop it
   offers comes from an edge or CONTAINS link that is actually in the loaded
   graph: resolved edges and structure are facts; candidate edges are shown as
   guesses and never dressed up as verified. When a walk cannot continue the
   panel says why and offers journeys the data does support. */

const JOURNEY_TYPES = {
  startup: {
    title: "Application startup",
    lead: "Begin where the program runs, then follow one recorded call at a time.",
    hops: (id) => callHops(id, "out"),
    empty: "Nothing this entry point calls could be resolved to a definition in this graph.",
  },
  "follow-calls": {
    title: "Follow the calls",
    lead: "Step forward through the functions this one calls. This is call structure, not data flow.",
    hops: (id) => callHops(id, "out"),
    empty: "No resolved call leaves here.",
  },
  dependents: {
    title: "Who depends on this",
    lead: "Walk back through code that calls or imports this. Structural dependence — not a prediction that anything breaks.",
    hops: (id) => dependentHops(id),
    empty: "Nothing recorded in this graph calls or imports this.",
  },
  module: {
    title: "Understand a module",
    lead: "See what a file contains, then what it imports and who leans on it.",
    hops: (id) => moduleHops(id),
    empty: "This file has no contained symbols and no recorded imports or callers.",
  },
  class: {
    title: "Explore a class",
    lead: "Walk a class: its bases, subclasses, methods, and the code that calls them.",
    hops: (id) => classHops(id),
    empty: "This class has no recorded bases, subclasses, methods or callers.",
  },
  impact: {
    title: "Understand this change",
    lead: "Start at what changed, then follow recorded callers and importers outward. Marks come from comparing two revisions — not a runtime guarantee anything breaks.",
    hops: (id) => impactHops(id),
    empty: "Nothing recorded in this graph calls or imports this.",
  },
};

const HOP_LIMIT = 24;

// Aggregate one kind of edge over everything inside `id`, to or from symbols
// outside it. Dedupe by the other end, preferring a resolved edge over a
// candidate. Unresolved call/import names are returned separately: they are
// recorded facts the walk cannot follow, because no definition was matched.
function gatherLinks(id, kind, dir) {
  const own = subtree(id);
  const hits = new Map();
  const unresolved = new Set();
  for (const symbolId of own) {
    const pool = dir === "out" ? outIndex.get(symbolId) : inIndex.get(symbolId);
    for (const link of pool ?? []) {
      if (link.kind !== kind) {
        continue;
      }
      if (!link.target) {
        if (dir === "out" && link.detail) {
          unresolved.add(link.detail);
        }
        continue;
      }
      const other = dir === "out" ? link.target : link.source;
      if (own.has(other)) {
        continue;
      }
      const prev = hits.get(other);
      if (!prev || (link.state === "resolved" && prev.state !== "resolved")) {
        hits.set(other, { state: link.state, evidence: link.evidence });
      }
    }
  }
  return { hits, unresolved };
}

function linkHops(id, kind, dir, relation) {
  const { hits, unresolved } = gatherLinks(id, kind, dir);
  const hops = [...hits.entries()]
    .filter(([other]) => tree.has(other))
    .map(([other, info]) => ({ id: other, relation, kind, state: info.state, evidence: info.evidence }));
  hops.sort((a, b) => (a.state === b.state ? nameOf(a.id).localeCompare(nameOf(b.id)) : a.state === "resolved" ? -1 : 1));
  return { hops, unresolved: [...unresolved] };
}

function structureHops(id, kinds, relation) {
  const item = tree.get(id);
  const hops = [];
  for (const childId of item.children) {
    const child = tree.get(childId);
    if (!child.symbol || !kinds.includes(child.kind)) {
      continue;
    }
    hops.push({
      id: childId,
      relation,
      kind: "CONTAINS",
      state: "structure",
      evidence: { path: child.symbol.path, line: child.symbol.start_line, method: "" },
    });
  }
  return hops;
}

function callHops(id, dir) {
  const got = linkHops(id, "CALLS", dir, dir === "out" ? "calls" : "called by");
  return {
    groups: [{ label: dir === "out" ? "Calls" : "Called by", hops: got.hops }],
    unresolved: got.unresolved,
  };
}

function dependentHops(id) {
  const calls = linkHops(id, "CALLS", "in", "called by");
  const imports = linkHops(id, "IMPORTS", "in", "imported by");
  return {
    groups: [
      { label: "Called by", hops: calls.hops },
      { label: "Imported by", hops: imports.hops },
    ],
    unresolved: [],
  };
}

function moduleHops(id) {
  const contains = structureHops(id, ["class", "function"], "defines");
  const imports = linkHops(id, "IMPORTS", "out", "imports");
  const importedBy = linkHops(id, "IMPORTS", "in", "imported by");
  const calledBy = linkHops(id, "CALLS", "in", "called by");
  return {
    groups: [
      { label: "Defines", hops: contains },
      { label: "Imports", hops: imports.hops },
      { label: "Imported by", hops: importedBy.hops },
      { label: "Called by", hops: calledBy.hops },
    ],
    unresolved: imports.unresolved,
  };
}

function classHops(id) {
  const bases = linkHops(id, "INHERITS", "out", "inherits from");
  const subs = linkHops(id, "INHERITS", "in", "subclassed by");
  const methods = structureHops(id, ["method", "function"], "defines method");
  const callers = linkHops(id, "CALLS", "in", "calls a method here");
  return {
    groups: [
      { label: "Bases", hops: bases.hops },
      { label: "Subclasses", hops: subs.hops },
      { label: "Methods", hops: methods },
      { label: "Callers of its methods", hops: callers.hops },
    ],
    unresolved: [],
  };
}

// Walk the active impact run (from playRecorded or simulate) one hop at a
// time, in the same direct → transitive → uncertain order the wave paints.
// Reuses impact.hits rather than recomputing it, so the journey always
// matches what is lit up on screen.
function impactHops(id) {
  if (!impact) {
    return { groups: [], unresolved: [] };
  }
  const also = [];
  const here = impact.hits.get(id);
  // Only offer the other change sites at the very first step. Showing them
  // at every changed node the walk later lands on would let two changed
  // symbols bounce back and forth between each other's "also changed" list
  // forever, instead of making progress outward.
  const atStart = Boolean(journey) && journey.stack.length === 1 && journey.stack[0].id === id;
  if (atStart && here && here.hop === 0) {
    for (const [otherId, hit] of impact.hits) {
      if (hit.hop === 0 && otherId !== id && tree.has(otherId)) {
        also.push({ id: otherId, relation: "also changed in this revision", kind: "CONTAINS", state: "structure", evidence: null });
      }
    }
  }
  const direct = [];
  const transitive = [];
  const uncertain = [];
  const byCls = { direct, transitive, uncertain };
  for (const [otherId, hit] of impact.hits) {
    if (hit.from !== id || !tree.has(otherId) || !byCls[hit.cls]) {
      continue;
    }
    byCls[hit.cls].push({
      id: otherId,
      relation: `${hit.cls} impact`,
      kind: hit.link ? hit.link.kind : "CONTAINS",
      state: hit.cls === "uncertain" ? "candidate" : hit.link ? hit.link.state : "resolved",
      evidence: hit.link ? hit.link.evidence : null,
    });
  }
  for (const group of [also, direct, transitive, uncertain]) {
    group.sort((a, b) => nameOf(a.id).localeCompare(nameOf(b.id)));
  }
  return {
    groups: [
      { label: "Also changed", hops: also },
      { label: "Direct impact", hops: direct },
      { label: "Transitive impact", hops: transitive },
      { label: "Uncertain impact", hops: uncertain },
    ],
    unresolved: [],
  };
}

function journeyStartNode(type, startId) {
  if (type === "impact") {
    if (!impact) {
      return null;
    }
    if (startId && tree.has(startId) && impact.hits.get(startId)?.hop === 0) {
      return startId;
    }
    const origins = [...impact.hits.entries()]
      .filter(([originId, hit]) => hit.hop === 0 && tree.has(originId))
      .map(([originId]) => originId)
      .sort((a, b) => nameOf(a).localeCompare(nameOf(b)));
    return origins[0] ?? null;
  }
  if (type === "startup") {
    const ids = entryPointIds();
    if (ids.length === 0) {
      return null;
    }
    const functions = ids.filter((id) => (symbols.get(id)?.kind ?? "module") !== "module");
    return functions[0] ?? ids[0];
  }
  return startId && tree.has(startId) ? startId : null;
}

function startJourney(type, startId) {
  if (!tree || !JOURNEY_TYPES[type]) {
    return;
  }
  ensureLinks();
  const start = journeyStartNode(type, startId);
  if (!start) {
    journeyChooser(type === "startup" ? "No entry point is recorded in this graph." : "Select a symbol first, then start this journey.");
    return;
  }
  journey = { type, stack: [], forward: [] };
  document.body.classList.add("journey-on");
  $("#guide").setAttribute("aria-pressed", "true");
  journeyStep(start, null);
  announce(`${JOURNEY_TYPES[type].title} journey started at ${nameOf(start)}.`);
}

function journeyStep(id, via) {
  journey.stack.push({ id, via });
  journey.forward = [];
  focusOn(id);
  renderJourney();
}

function journeyAdvance(hop) {
  journeyStep(hop.id, { relation: hop.relation, kind: hop.kind, state: hop.state, evidence: hop.evidence });
}

function journeyBack() {
  if (!journey || journey.stack.length <= 1) {
    return;
  }
  journey.forward.push(journey.stack.pop());
  const current = journey.stack[journey.stack.length - 1];
  focusOn(current.id);
  renderJourney();
}

function journeyForward() {
  if (!journey || journey.forward.length === 0) {
    return;
  }
  journey.stack.push(journey.forward.pop());
  focusOn(journey.stack[journey.stack.length - 1].id);
  renderJourney();
}

function journeyJumpTo(index) {
  if (!journey) {
    return;
  }
  while (journey.stack.length > index + 1) {
    journey.forward.push(journey.stack.pop());
  }
  focusOn(journey.stack[journey.stack.length - 1].id);
  renderJourney();
}

function endJourney() {
  journey = null;
  journeyHopButtons = [];
  const panel = $("#journey");
  if (panel) {
    panel.hidden = true;
  }
  document.body.classList.remove("journey-on");
  const guide = $("#guide");
  if (guide) {
    guide.setAttribute("aria-pressed", "false");
  }
  if (tree) {
    renderContext();
  }
}

function journeyPick(n) {
  if (journey && journeyHopButtons[n]) {
    journeyHopButtons[n].click();
  }
}

function openGuide() {
  if (!tree) {
    return;
  }
  ensureLinks();
  if (journey || !$("#journey").hidden) {
    endJourney();
    return;
  }
  if (entryPointIds().length > 0) {
    startJourney("startup");
  } else {
    journeyChooser();
  }
}

/* ---------- Journey rendering ---------- */

function renderJourney() {
  const panel = $("#journey");
  if (!journey) {
    endJourney();
    return;
  }
  panel.hidden = false;
  document.body.classList.add("journey-on");
  const def = JOURNEY_TYPES[journey.type];
  $("#journey-title").textContent = def.title;
  $("#journey-lead").textContent = def.lead;

  const trail = $("#journey-trail");
  trail.replaceChildren();
  journey.stack.forEach((step, index) => {
    if (index > 0) {
      const sep = document.createElement("i");
      sep.className = "sep";
      sep.textContent = "›";
      trail.append(sep);
    }
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = nameOf(step.id);
    const current = index === journey.stack.length - 1;
    button.disabled = current;
    if (current) {
      button.setAttribute("aria-current", "step");
    } else {
      button.setAttribute("aria-label", `Back to step ${index + 1}, ${nameOf(step.id)}`);
    }
    button.addEventListener("click", () => journeyJumpTo(index));
    trail.append(button);
  });

  const current = journey.stack[journey.stack.length - 1];
  renderJourneyHere(current);
  renderJourneyNext(def.hops(current.id), def);

  $("#journey-step").textContent = `Step ${journey.stack.length}`;
  $("#journey-back").disabled = journey.stack.length <= 1;
  $("#journey-forward").disabled = journey.forward.length === 0;
}

function renderJourneyHere(step) {
  const box = $("#journey-here");
  box.replaceChildren();
  const item = tree.get(step.id);
  const node = item.symbol;

  const name = document.createElement("div");
  name.className = "name";
  const swatch = document.createElement("i");
  swatch.className = "swatch";
  swatch.setAttribute("aria-hidden", "true");
  swatch.style.background = COLOR[item.kind];
  name.append(swatch, item.name);
  if (node && node.is_entrypoint) {
    name.append(entryBadge());
  }
  box.append(name);

  const meta = document.createElement("p");
  meta.className = "meta";
  const kindLabel = item.kind === "package" ? "folder" : item.kind;
  meta.textContent = node
    ? `${kindLabel} · ${node.path}${lineSpan(node) ? `:${lineSpan(node)}` : ""}`
    : `${kindLabel} · ${item.path || "repository root"}`;
  box.append(meta);

  if (step.via) {
    const via = document.createElement("p");
    via.className = "via";
    const fact = step.via.state !== "candidate";
    const where = step.via.evidence && step.via.evidence.path
      ? ` at ${step.via.evidence.path}${step.via.evidence.line !== null && step.via.evidence.line !== undefined ? `:${step.via.evidence.line}` : ""}`
      : "";
    const certainty = step.via.state === "structure" ? "recorded structure" : fact ? "recorded edge" : "a guess, not verified";
    via.innerHTML = "";
    via.append("Reached by ");
    const b = document.createElement("b");
    b.textContent = step.via.relation;
    via.append(b, ` — ${certainty}${where}.`);
    box.append(via);
  }
}

function renderJourneyNext(data, def) {
  const box = $("#journey-next");
  box.replaceChildren();
  journeyHopButtons = [];
  let shownHops = 0;

  for (const group of data.groups) {
    if (!group.hops || group.hops.length === 0) {
      continue;
    }
    const heading = document.createElement("h4");
    heading.append(group.label);
    const count = document.createElement("small");
    count.textContent = String(group.hops.length);
    heading.append(count);
    box.append(heading);

    const list = document.createElement("div");
    list.className = "hops";
    for (const hop of group.hops.slice(0, HOP_LIMIT)) {
      list.append(buildHopButton(hop, shownHops));
      shownHops += 1;
    }
    if (group.hops.length > HOP_LIMIT) {
      const more = document.createElement("p");
      more.className = "meta";
      more.style.cssText = "margin:0 0 10px;font-size:12px;color:var(--mist)";
      more.textContent = `${group.hops.length - HOP_LIMIT} more not shown — open this node in the graph to see them all.`;
      list.append(more);
    }
    box.append(list);
  }

  if (data.unresolved && data.unresolved.length > 0) {
    const dead = document.createElement("div");
    dead.className = "deadends";
    const names = data.unresolved.slice(0, 12);
    const lead = document.createElement("b");
    lead.textContent = `${data.unresolved.length} name${data.unresolved.length === 1 ? "" : "s"} recorded but not matched to a definition: `;
    dead.append(lead);
    names.forEach((name, i) => {
      if (i > 0) {
        dead.append(", ");
      }
      const code = document.createElement("code");
      code.textContent = name;
      dead.append(code);
    });
    if (data.unresolved.length > names.length) {
      dead.append(`, and ${data.unresolved.length - names.length} more`);
    }
    dead.append(". The walk cannot follow these.");
    box.append(dead);
  }

  if (shownHops === 0) {
    const dead = document.createElement("div");
    dead.className = "deadends";
    const lead = document.createElement("b");
    lead.textContent = "This walk cannot continue. ";
    dead.append(lead, def.empty);
    const alts = journeyAlternatives(journey.stack[journey.stack.length - 1].id);
    if (alts.length > 0) {
      const wrap = document.createElement("div");
      wrap.className = "alts";
      for (const alt of alts) {
        wrap.append(buildStartButton(alt.type, alt.startId, alt.hint));
      }
      dead.append(wrap);
    }
    box.append(dead);
  }
}

function buildHopButton(hop, index) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = hop.state === "candidate" ? "hop guess" : "hop";
  const wrap = document.createElement("span");
  wrap.className = "hop-name";
  if (index < 9) {
    const kbd = document.createElement("kbd");
    kbd.textContent = String(index + 1);
    wrap.append(kbd);
  }
  wrap.append(nameOf(hop.id));
  const rel = document.createElement("small");
  rel.className = "hop-rel";
  rel.textContent = hop.relation;
  wrap.append(rel);
  button.append(wrap, buildHopTag(hop.state));
  button.title = symbols.get(hop.id)?.qualified_name || nameOf(hop.id);
  const certainty = hop.state === "candidate" ? "guess" : hop.state === "structure" ? "structure" : "recorded";
  button.setAttribute("aria-label", `${nameOf(hop.id)}, ${hop.relation}, ${certainty}`);
  button.addEventListener("click", () => journeyAdvance(hop));
  journeyHopButtons.push(button);
  return button;
}

function buildHopTag(state) {
  const tag = document.createElement("span");
  if (state === "candidate") {
    tag.className = "tag guess";
    tag.textContent = "guess";
    tag.title = "One of several possible targets. Not verified.";
  } else {
    tag.className = "tag fact";
    tag.textContent = state === "structure" ? "structure" : "recorded";
    tag.title = state === "structure" ? "A containment fact from the graph." : "A resolved edge from the graph.";
  }
  return tag;
}

function entryBadge() {
  const badge = document.createElement("span");
  badge.className = "tag fact";
  badge.style.cssText = "color:var(--method);border:1px solid rgba(243,199,107,0.45)";
  badge.textContent = "entry point";
  return badge;
}

// Journeys other than the current one that the data supports for `id`.
function journeyAlternatives(id) {
  const node = symbols.get(id);
  const out = [];
  if (journey.type !== "dependents") {
    out.push({ type: "dependents", startId: id, hint: "code that calls or imports this" });
  }
  if (node && (node.kind === "function" || node.kind === "method") && journey.type !== "follow-calls") {
    out.push({ type: "follow-calls", startId: id, hint: "what it calls" });
  }
  if (node && node.kind === "class" && journey.type !== "class") {
    out.push({ type: "class", startId: id, hint: "bases, subclasses and methods" });
  }
  const moduleId = node ? (node.kind === "module" ? id : ancestorsOf(id).reverse().find((a) => tree.get(a)?.kind === "module")) : null;
  if (moduleId && journey.type !== "module") {
    out.push({ type: "module", startId: moduleId, hint: `tour ${nameOf(moduleId)}` });
  }
  if (impact && journey.type !== "impact") {
    out.push({ type: "impact", startId: null, hint: "walk the recorded change" });
  }
  return out;
}

function buildStartButton(type, startId, hint) {
  const def = JOURNEY_TYPES[type];
  const button = document.createElement("button");
  button.type = "button";
  button.className = "journey-start";
  const label = document.createElement("span");
  const title = document.createElement("b");
  title.textContent = def.title;
  const sub = document.createElement("small");
  sub.textContent = hint || def.lead;
  label.append(title, sub);
  const go = document.createElement("span");
  go.textContent = "→";
  go.style.color = "var(--mist)";
  button.append(label, go);
  const enabled = journeyStartNode(type, startId) !== null;
  button.disabled = !enabled;
  if (!enabled) {
    sub.textContent =
      type === "startup"
        ? "no entry point recorded"
        : type === "impact"
          ? "play a recorded or simulated change first"
          : "select a matching symbol first";
  }
  button.addEventListener("click", () => startJourney(type, startId));
  return button;
}

// Open the panel as a menu of journeys when there is no obvious one to start.
function journeyChooser(reason) {
  journey = null;
  journeyHopButtons = [];
  const panel = $("#journey");
  panel.hidden = false;
  document.body.classList.add("journey-on");
  $("#guide").setAttribute("aria-pressed", "true");
  $("#journey-title").textContent = "Guided journeys";
  $("#journey-lead").textContent = reason || "Pick a way to walk the recorded relationships, one step at a time.";
  $("#journey-trail").replaceChildren();
  $("#journey-here").replaceChildren();
  const box = $("#journey-next");
  box.replaceChildren();
  const sel = selected && tree.has(selected) ? selected : "";
  const node = sel ? symbols.get(sel) : null;
  const options = [
    { type: "startup", startId: null, hint: "where the program runs" },
    { type: "follow-calls", startId: node && (node.kind === "function" || node.kind === "method") ? sel : null, hint: node ? `what ${node.name} calls` : "pick a function first" },
    { type: "dependents", startId: sel || null, hint: sel ? `what depends on ${nameOf(sel)}` : "pick a symbol first" },
    { type: "module", startId: node && node.kind === "module" ? sel : null, hint: node && node.kind === "module" ? `tour ${node.name}` : "pick a file first" },
    { type: "class", startId: node && node.kind === "class" ? sel : null, hint: node && node.kind === "class" ? `explore ${node.name}` : "pick a class first" },
    { type: "impact", startId: null, hint: impact ? "walk from what changed" : "play a recorded or simulated change first" },
  ];
  const wrap = document.createElement("div");
  wrap.className = "alts";
  for (const option of options) {
    wrap.append(buildStartButton(option.type, option.startId, option.hint));
  }
  box.append(wrap);
  $("#journey-step").textContent = "";
  $("#journey-back").disabled = true;
  $("#journey-forward").disabled = true;
  renderContext();
}

/* ---------- Context bar ---------- */

/* The always-visible "where am I?" strip. It states the level
   (repository, module, symbol or relationship), the path to the current
   place, any active journey, and the relationship filters in force, so a
   reader — or an agent — can always tell where they are and what they see. */

function renderContext() {
  const bar = $("#where");
  if (!tree) {
    bar.hidden = true;
    document.body.classList.remove("has-context");
    return;
  }
  bar.hidden = false;
  document.body.classList.add("has-context");

  const levelEl = $("#where-level");
  const path = $("#where-path");
  path.replaceChildren();

  const selId = selected && tree.has(selected) ? selected : "";
  let level = "repository";
  let moduleId = null;
  if (pickedEdge) {
    level = "relationship";
  } else if (selId) {
    const item = tree.get(selId);
    if (item.kind === "module") {
      level = "module";
      moduleId = selId;
    } else if (item.kind === "package" || item.kind === "root") {
      level = "repository";
    } else {
      level = "symbol";
      moduleId = [selId, ...ancestorsOf(selId).reverse()].find((id) => tree.get(id)?.kind === "module") ?? null;
    }
  }
  levelEl.className = level;
  levelEl.textContent = { repository: "Repository", module: "Module", symbol: "Symbol", relationship: "Relationship" }[level];

  const sep = () => {
    const s = document.createElement("span");
    s.className = "sep";
    s.textContent = "›";
    return s;
  };
  const seg = (text, onClick, current) => {
    const el = document.createElement(onClick ? "button" : "span");
    el.className = current ? "seg current" : "seg";
    el.textContent = text;
    el.title = text;
    if (current) {
      el.setAttribute("aria-current", "true");
    }
    if (onClick) {
      el.type = "button";
      el.setAttribute("aria-label", `Go to ${text}`);
      el.addEventListener("click", onClick);
    }
    return el;
  };

  const repoLabel = repoName || fileLabel || "Repository";
  path.append(seg(repoLabel, () => { clearSelection(); collapseAll(); }, level === "repository" && !selId));

  if (pickedEdge) {
    path.append(sep());
    const a = nameOf(bodies.get(pickedEdge.a).treeId);
    const b = nameOf(bodies.get(pickedEdge.b).treeId);
    path.append(seg(`${a} ${VERB[pickedEdge.kind]} ${b}`, null, true));
  } else {
    if (moduleId) {
      path.append(sep());
      const here = moduleId === selId;
      path.append(seg(nameOf(moduleId), here ? null : () => focusOn(moduleId), here));
    }
    if (selId && selId !== moduleId && tree.get(selId).kind !== "root") {
      path.append(sep());
      path.append(seg(nameOf(selId), null, true));
    }
  }

  const journeyEl = $("#where-journey");
  if (journey) {
    journeyEl.hidden = false;
    journeyEl.textContent = `· ${JOURNEY_TYPES[journey.type].title}, step ${journey.stack.length}`;
  } else {
    journeyEl.hidden = true;
  }

  renderContextFilters();
  refreshPresetButtons();
}

function renderContextFilters() {
  const el = $("#where-filters");
  el.replaceChildren();
  const pipe = () => {
    const span = document.createElement("span");
    span.className = "pipe";
    span.textContent = "|";
    return span;
  };
  const preset = detectPreset();
  if (preset) {
    const chip = document.createElement("b");
    chip.textContent = PRESETS[preset].label;
    el.append(chip, pipe());
  }
  const kindLabel = { CALLS: "Calls", IMPORTS: "Imports", INHERITS: "Inherits" };
  const kinds = LINK_KINDS.filter((k) => filters.kinds.has(k)).map((k) => kindLabel[k]);
  const states = ["resolved", "candidate", "unresolved"].filter((s) => filters.states.has(s));
  const dir = { both: "both ways", out: "dependencies", in: "dependents" }[direction];
  const parts = [
    kinds.length === 3 ? "all relationships" : kinds.length ? kinds.join(" · ") : "no relationships",
    states.length === 3 ? "all certainty" : states.length ? states.join(" · ") : "none shown",
    `${dir} · ${depth} step${depth === 1 ? "" : "s"}`,
  ];
  parts.forEach((text, index) => {
    if (index > 0) {
      el.append(pipe());
    }
    el.append(text);
  });
}

/* ---------- Controls ---------- */

$("#filters").addEventListener("change", applyFilters);
$("#states").addEventListener("change", applyFilters);
for (const button of document.querySelectorAll("#presets button")) {
  button.addEventListener("click", () => applyPreset(button.dataset.preset));
}
$("#direction").addEventListener("change", (event) => {
  direction = event.target.value;
  refreshFocus();
  renderContext();
});
$("#depth").addEventListener("change", (event) => {
  depth = Number(event.target.value);
  refreshFocus();
  renderContext();
});
$("#toggle-lens").addEventListener("click", () => {
  const phone = window.matchMedia("(max-width: 900px)").matches;
  const open = phone ? document.body.classList.toggle("lens-open") : !document.body.classList.toggle("lens-closed");
  $("#toggle-lens").setAttribute("aria-pressed", String(open));
});
$("#close-inspector").addEventListener("click", () => {
  clearSelection();
});
$("#zoom-in").addEventListener("click", () => zoomBy(1.3));
$("#zoom-out").addEventListener("click", () => zoomBy(1 / 1.3));
$("#fit").addEventListener("click", fitAll);
$("#entry").addEventListener("click", goToEntryPoints);
$("#expand-all").addEventListener("click", expandLevel);
$("#collapse-all").addEventListener("click", collapseAll);
$("#motion").addEventListener("click", toggleMotion);
$("#guide").addEventListener("click", openGuide);
$("#journey-close").addEventListener("click", endJourney);
$("#journey-back").addEventListener("click", journeyBack);
$("#journey-forward").addEventListener("click", journeyForward);
$("#journey-switch").addEventListener("click", () => journeyChooser());
$("#wave-replay").addEventListener("click", () => {
  if (impact) {
    startImpact({ origin: impact.origin, changed: impact.changed, hits: impact.hits, recorded: impact.recorded });
  }
});
$("#wave-open").addEventListener("click", openAffected);
$("#wave-walk").addEventListener("click", () => startJourney("impact", null));
$("#wave-clear").addEventListener("click", clearImpact);
document.addEventListener("click", (event) => {
  if (!menu.hidden && !menu.contains(event.target)) {
    menu.hidden = true;
  }
  if (!matches.hidden && !event.target.closest(".search")) {
    closeMatches();
  }
});

document.addEventListener("keydown", (event) => {
  const typing = event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement;
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    search.focus();
    search.select();
    return;
  }
  if (event.key === "Escape") {
    if (!menu.hidden) {
      menu.hidden = true;
      return;
    }
    if (typing) {
      return;
    }
    if (journey || !$("#journey").hidden) {
      endJourney();
    } else if (selected || pickedEdge) {
      clearSelection();
    } else if (impact) {
      clearImpact();
    }
    return;
  }
  if (typing || !tree || event.metaKey || event.ctrlKey || event.altKey) {
    return;
  }
  const key = event.key;
  if (journey) {
    if (key === "[") {
      event.preventDefault();
      journeyBack();
      return;
    }
    if (key === "]") {
      event.preventDefault();
      journeyForward();
      return;
    }
    if (key >= "1" && key <= "9") {
      event.preventDefault();
      journeyPick(Number(key) - 1);
      return;
    }
  }
  if (key === "/") {
    event.preventDefault();
    search.focus();
  } else if (key === "f" || key === "F") {
    fitAll();
  } else if (key === "s" || key === "S") {
    goToEntryPoints();
  } else if (key === "g" || key === "G") {
    openGuide();
  } else if (key === "+" || key === "=") {
    zoomBy(1.3);
  } else if (key === "-" || key === "_") {
    zoomBy(1 / 1.3);
  } else if (key === "e" || key === "E") {
    if (selected && canExpand(selected) && !expanded.has(selected)) {
      expand(selected);
    } else {
      expandLevel();
    }
  } else if (key === "c" || key === "C") {
    const parent = selected && tree.get(selected)?.parent;
    if (selected && expanded.has(selected)) {
      collapse(selected);
    } else if (parent) {
      collapse(parent);
    } else {
      collapseAll();
    }
  } else if (key === "i" || key === "I") {
    if (selected) {
      simulate(selected);
    }
  } else if (key.startsWith("Arrow") && (event.target === document.body || event.target === canvas)) {
    event.preventDefault();
    if (key === "ArrowDown" || key === "ArrowUp") {
      stepRow(key === "ArrowDown" ? 1 : -1);
    } else if (key === "ArrowRight") {
      stepIn();
    } else if (key === "ArrowLeft") {
      stepOut();
    }
  } else if (key === "Enter" && selected && canExpand(selected) && (event.target === document.body || event.target === canvas)) {
    event.preventDefault();
    toggle(selected);
  } else if (key === " " && event.target === document.body) {
    event.preventDefault();
    toggleMotion();
  }
});

function zoomBy(factor) {
  cam.tk = clamp(cam.tk * factor, 0.04, 4);
  cam.fit = null;
}

function toggleMotion() {
  motionOn = !motionOn;
  $("#motion").setAttribute("aria-pressed", String(motionOn));
}

function applyFilters() {
  filters = {
    kinds: new Set([...document.querySelectorAll('input[name="kind"]:checked')].map((input) => input.value)),
    states: new Set([...document.querySelectorAll('input[name="state"]:checked')].map((input) => input.value)),
  };
  if (!tree) {
    return;
  }
  ensureLinks();
  rebuildEdges();
  if (impact && !impact.recorded) {
    const hits = computeImpact(impact.changed);
    impact = { ...impact, hits, lit: new Set(), start: now() };
    paintWave();
  }
  if (impact) {
    mapImpact();
  }
  refreshFocus();
  if (selected) {
    showDetail(selected);
  } else if (pickedEdge) {
    showEdge(pickedEdge);
  }
  renderContext();
}

// Which preset, if any, the current filters exactly match. Derived so the
// buttons and the context bar stay true even after a manual checkbox change.
function detectPreset() {
  for (const [name, preset] of Object.entries(PRESETS)) {
    const kindsMatch = preset.kinds.length === filters.kinds.size && preset.kinds.every((k) => filters.kinds.has(k));
    const statesMatch = preset.states.length === filters.states.size && preset.states.every((s) => filters.states.has(s));
    if (kindsMatch && statesMatch) {
      return name;
    }
  }
  return null;
}

// Apply a preset by setting the checkboxes it stands for, then running the
// normal filter path. Clicking the active preset clears back to everything.
function applyPreset(name) {
  const preset = PRESETS[name];
  if (!preset) {
    return;
  }
  const target = detectPreset() === name ? { kinds: LINK_KINDS, states: STATES } : preset;
  for (const input of document.querySelectorAll('input[name="kind"]')) {
    input.checked = target.kinds.includes(input.value);
  }
  for (const input of document.querySelectorAll('input[name="state"]')) {
    input.checked = target.states.includes(input.value);
  }
  applyFilters();
}

function refreshPresetButtons() {
  const active = detectPreset();
  for (const button of document.querySelectorAll("#presets button")) {
    button.setAttribute("aria-pressed", String(button.dataset.preset === active));
  }
}

reduceMotion.addEventListener("change", () => {
  motionOn = !reduceMotion.matches;
  $("#motion").setAttribute("aria-pressed", String(motionOn));
});
$("#motion").setAttribute("aria-pressed", String(motionOn));

/* ---------- Helpers ---------- */

function resize() {
  DPR = Math.min(window.devicePixelRatio || 1, 2);
  W = window.innerWidth;
  H = window.innerHeight;
  canvas.width = Math.round(W * DPR);
  canvas.height = Math.round(H * DPR);
  vignette = ctx.createRadialGradient(W / 2, H / 2, Math.min(W, H) * 0.3, W / 2, H / 2, Math.max(W, H) * 0.75);
  vignette.addColorStop(0, "rgba(14, 23, 38, 0)");
  vignette.addColorStop(1, "rgba(6, 11, 20, 0.55)");
}

function announce(text) {
  live.textContent = text;
}

function clamp(value, low, high) {
  return Math.max(low, Math.min(high, value));
}

function easeInOut(p) {
  const t = clamp(p, 0, 1);
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

function rgb(hex) {
  let value = rgbCache.get(hex);
  if (!value) {
    const n = parseInt(hex.slice(1), 16);
    value = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
    rgbCache.set(hex, value);
  }
  return value;
}

function tint(hex, alpha) {
  const [r, g, b] = rgb(hex);
  return `rgba(${r}, ${g}, ${b}, ${clamp(alpha, 0, 1).toFixed(3)})`;
}

function mix(base, top, amount) {
  const a = rgb(base);
  const b = rgb(top);
  const t = clamp(amount, 0, 1);
  return `rgb(${Math.round(a[0] + (b[0] - a[0]) * t)}, ${Math.round(a[1] + (b[1] - a[1]) * t)}, ${Math.round(a[2] + (b[2] - a[2]) * t)})`;
}

function measure(text, font) {
  const key = `${font}|${text}`;
  let width = widths.get(key);
  if (width === undefined) {
    ctx.font = font;
    width = ctx.measureText(text).width;
    widths.set(key, width);
  }
  return width;
}

function roundRect(x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function displayName(node) {
  return node.is_async ? `${node.name} (async)` : node.name;
}

function showRequest(request) {
  const box = $("#request");
  box.replaceChildren();
  if (!request) {
    box.hidden = true;
    return;
  }
  if (request.number !== null) {
    const number = document.createElement("span");
    number.textContent = `#${request.number}`;
    box.append(number);
  }
  if (request.repository) {
    const repository = document.createElement("span");
    repository.textContent = request.repository;
    box.append(repository);
  }
  if (request.url) {
    const href = httpUrl(request.url);
    const link = document.createElement(href ? "a" : "span");
    link.textContent = href ? "Open pull request" : request.url;
    if (href) {
      link.href = href;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
    box.append(link);
  }
  box.hidden = box.childElementCount === 0;
}

function httpUrl(value) {
  if (typeof value !== "string" || value === "") {
    return "";
  }
  try {
    const url = new URL(value);
    if (url.protocol === "http:" || url.protocol === "https:") {
      return url.href;
    }
  } catch {
    return "";
  }
  return "";
}

/* ---------- Reading the file ---------- */

function readRequest(payload) {
  const block = payload.pull_request;
  if (block === null || typeof block !== "object" || Array.isArray(block)) {
    return null;
  }
  const number = Number.isInteger(block.number) ? block.number : null;
  const repository = typeof block.repository === "string" ? block.repository.trim() : "";
  const url = typeof block.url === "string" ? block.url.trim() : "";
  if (number === null && repository === "" && url === "") {
    return null;
  }
  return { number, repository, url };
}

function readMark(value) {
  if (typeof value !== "string") {
    return "";
  }
  const mark = value.trim();
  return MARKS.includes(mark) ? mark : "";
}

function lineSpan(node) {
  if (node.start_line === null) {
    return "";
  }
  const start = String(node.start_line);
  if (node.end_line === null || node.end_line === node.start_line) {
    return start;
  }
  return `${start}–${node.end_line}`;
}

function dependencyLinks(nodes, rawEdges) {
  const ids = new Set(nodes.map((node) => node.id));
  const found = [];
  for (const edge of rawEdges) {
    if (edge === null || typeof edge !== "object" || !LINK_KINDS.includes(edge.kind)) {
      continue;
    }
    if (typeof edge.source_id !== "string" || !ids.has(edge.source_id)) {
      continue;
    }
    const evidence = readEvidence(edge);
    const push = (target) => {
      found.push({
        id: `dep-${found.length}`,
        kind: edge.kind,
        source: edge.source_id,
        target,
        state: evidence.state,
        detail: evidence.detail,
        evidence,
      });
    };
    if (evidence.state === "resolved" && typeof edge.target_id === "string" && ids.has(edge.target_id)) {
      push(edge.target_id);
    } else if (evidence.state === "candidate" && Array.isArray(edge.candidate_ids)) {
      for (const target of edge.candidate_ids) {
        if (typeof target === "string" && ids.has(target)) {
          push(target);
        }
      }
    } else if (evidence.state === "unresolved") {
      push(null);
    }
  }
  return found;
}

function indexLinks() {
  outIndex = new Map();
  inIndex = new Map();
  for (const link of links) {
    const outgoing = outIndex.get(link.source) ?? [];
    outgoing.push(link);
    outIndex.set(link.source, outgoing);
    if (link.target) {
      const incoming = inIndex.get(link.target) ?? [];
      incoming.push(link);
      inIndex.set(link.target, incoming);
    }
  }
}

function readEvidence(edge) {
  const evidence = edge.evidence;
  const blank = { path: "", line: null, method: "", state: "", detail: "" };
  if (evidence === null || typeof evidence !== "object" || Array.isArray(evidence)) {
    return blank;
  }
  return {
    path: typeof evidence.path === "string" ? evidence.path : "",
    line: Number.isInteger(evidence.line) ? evidence.line : null,
    method: typeof evidence.method === "string" ? evidence.method : "",
    state: typeof evidence.state === "string" ? evidence.state : "",
    detail: typeof evidence.detail === "string" ? evidence.detail : "",
  };
}

function readGraph(payload) {
  if (payload === null || typeof payload !== "object" || Array.isArray(payload)) {
    return "This file is not graph JSON.";
  }
  if (payload.version !== 1) {
    return "This file is not version 1 of the graph JSON.";
  }
  if (!Array.isArray(payload.nodes) || !Array.isArray(payload.edges)) {
    return "This file is not graph JSON.";
  }
  const seen = new Set();
  const nodes = [];
  for (const item of payload.nodes) {
    if (item === null || typeof item !== "object" || Array.isArray(item)) {
      return "This file is not graph JSON.";
    }
    if (typeof item.id !== "string" || item.id === "" || seen.has(item.id)) {
      return "This file is not graph JSON.";
    }
    if (!KINDS.includes(item.kind) || typeof item.name !== "string") {
      return "This file is not graph JSON.";
    }
    if ("is_async" in item && typeof item.is_async !== "boolean") {
      return "This file is not graph JSON.";
    }
    seen.add(item.id);
    nodes.push({
      id: item.id,
      kind: item.kind,
      name: item.name,
      is_async: item.is_async === true,
      is_entrypoint: item.is_entrypoint === true,
      qualified_name: typeof item.qualified_name === "string" ? item.qualified_name : "",
      path: typeof item.path === "string" ? item.path : "",
      start_line: Number.isInteger(item.start_line) ? item.start_line : null,
      end_line: Number.isInteger(item.end_line) ? item.end_line : null,
      signature: typeof item.signature === "string" ? item.signature : "",
      doc: typeof item.doc === "string" ? item.doc : "",
      mark: readMark(item.mark),
    });
  }
  return { nodes, edges: payload.edges, request: readRequest(payload) };
}

/* CONTAINS edges give each symbol one parent. A cycle is dropped. */
function parentsOf(nodes, rawEdges) {
  const ids = new Set(nodes.map((node) => node.id));
  const parent = new Map();
  for (const edge of rawEdges) {
    if (edge === null || typeof edge !== "object" || edge.kind !== "CONTAINS") {
      continue;
    }
    const source = edge.source_id;
    const target = edge.target_id;
    if (typeof source !== "string" || typeof target !== "string") {
      continue;
    }
    if (!ids.has(source) || !ids.has(target) || source === target || parent.has(target)) {
      continue;
    }
    parent.set(target, source);
  }
  for (const [child, source] of [...parent]) {
    const seen = new Set([child]);
    let cursor = source;
    while (cursor) {
      if (seen.has(cursor)) {
        parent.delete(child);
        break;
      }
      seen.add(cursor);
      cursor = parent.get(cursor);
    }
  }
  return parent;
}
