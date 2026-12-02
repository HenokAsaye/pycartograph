"use strict";
/* Draw version 1 of the graph JSON as a living map.

   CONTAINS edges become nesting. Packages (taken from file paths), modules,
   classes, functions and methods are bubbles that open into their members.
   CALLS, IMPORTS and INHERITS edges are lifted to the nearest visible bubble
   and drawn as currents. Particles move from the dependent to the dependency.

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
};
const FACE = '"Familjen Grotesk", system-ui, sans-serif';
const BASE_R = { package: 24, module: 16, core: 9, class: 12, function: 8.5, method: 7.5 };
const SPEED = { CALLS: 72, IMPORTS: 50, INHERITS: 38 };
const CURVE = { CALLS: 0.13, IMPORTS: -0.13, INHERITS: 0.24 };
const VERB = { CALLS: "calls", IMPORTS: "imports", INHERITS: "inherits from" };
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
let tree = null;
let subtreeCache = new Map();

let expanded = new Set();
let rep = new Map();
let groupOf = new Map();
let groupParent = new Map();
let groups = [];
let bodies = new Map();
let halos = new Map();
let edges = [];
let edgesByBody = new Map();
let linkEdge = new Map();
let leaving = [];
let effects = [];
let haloTabs = [];
let heat = 0;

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
  document.fonts.ready.then(() => widths.clear());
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
  links = dependencyLinks(graph.nodes, graph.edges);
  indexLinks();
  tree = buildTree(graph.nodes, parents);
  subtreeCache = new Map();
  fileLabel = fileName;
  resetView();
  recompute();
  for (let guard = 0; guard < 8 && bodies.size < 7; guard += 1) {
    const next = [...bodies.values()]
      .filter((body) => body.kind !== "core" && canExpand(body.treeId))
      .sort((a, b) => tree.get(b.treeId).size - tree.get(a.treeId).size)[0];
    if (!next) {
      break;
    }
    expanded.add(next.treeId);
    recompute();
  }
  for (const body of bodies.values()) {
    const angle = Math.random() * Math.PI * 2;
    body.x = Math.cos(angle) * 20 * Math.random();
    body.y = Math.sin(angle) * 20 * Math.random();
    body.vx = Math.cos(angle) * 6;
    body.vy = Math.sin(angle) * 6;
    body.born = now() + Math.random() * 0.25;
  }
  heat = 1;
  cam.x = cam.tx = 0;
  cam.y = cam.ty = 0;
  cam.k = cam.tk = 1;
  cam.fit = { until: now() + 2.4, ids: null, zoomIn: true };

  const files = [...symbols.values()].filter((node) => node.kind === "module").length;
  $("#counts").innerHTML = "";
  const big = document.createElement("strong");
  big.textContent = graph.nodes.length.toLocaleString();
  $("#counts").append(big, `symbols in ${files.toLocaleString()} ${files === 1 ? "file" : "files"}, ${links.length.toLocaleString()} relationships`);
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
  matches.hidden = true;
  showRequest(graph.request);
  hideInspector();
  wave.hidden = true;
  announce(`${fileName} open. ${graph.nodes.length} symbols.`);
  if (graph.nodes.some((node) => node.mark)) {
    window.setTimeout(() => {
      if (tree && ticket === generation) {
        playRecorded();
      }
    }, 1600);
  }
}

function resetView() {
  expanded = new Set();
  bodies = new Map();
  halos = new Map();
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
}

function showMessage(text, failed) {
  tree = null;
  symbols = new Map();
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
  matches.hidden = true;
  hideInspector();
  wave.hidden = true;
  showRequest(null);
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

function radiusOf(id) {
  const item = tree.get(id);
  const base = BASE_R[item.kind] ?? 9;
  if (item.children.length === 0) {
    return base;
  }
  return Math.min(base + Math.sqrt(item.size) * (item.kind === "package" ? 2.6 : 1.9), 78);
}

function nameOf(id) {
  const item = tree && tree.get(id);
  return item ? item.name : id;
}

/* ---------- Visible state ---------- */

function recompute() {
  const visible = [];
  rep = new Map();
  groupOf = new Map();
  groupParent = new Map();
  groups = [];
  const assign = (id, body) => {
    rep.set(id, body);
    for (const child of tree.get(id).children) {
      assign(child, body);
    }
  };
  const walk = (id, level) => {
    for (const child of tree.get(id).children) {
      const item = tree.get(child);
      if (expanded.has(child) && item.children.length > 0) {
        groups.push({ id: child, depth: level });
        groupParent.set(child, id);
        if (item.symbol && ((outIndex.get(child) ?? []).length || (inIndex.get(child) ?? []).length)) {
          const core = `core:${child}`;
          visible.push(core);
          rep.set(child, core);
          groupOf.set(core, child);
        }
        walk(child, level + 1);
      } else {
        visible.push(child);
        groupOf.set(child, id);
        assign(child, child);
      }
    }
  };
  walk("", 0);

  const created = [];
  for (const id of visible) {
    if (!bodies.has(id)) {
      created.push(makeBody(id));
    }
  }
  for (const group of groups) {
    if (!halos.has(group.id)) {
      let old = bodies.get(group.id);
      for (let cursor = group.id; !old && cursor; cursor = tree.get(cursor)?.parent) {
        old = bodies.get(cursor) || halos.get(cursor);
      }
      halos.set(group.id, { x: old ? old.x : 0, y: old ? old.y : 0, r: old ? old.r : 10 });
    }
  }
  const open = new Set(groups.map((group) => group.id));
  for (const id of [...halos.keys()]) {
    if (!open.has(id)) {
      halos.delete(id);
    }
  }
  const keep = new Set(visible);
  for (const [id, body] of bodies) {
    if (!keep.has(id)) {
      if (!body.absorbing) {
        leaving.push({ x: body.x, y: body.y, r: body.r, kind: body.kind, t0: now(), mode: "burst" });
      }
      bodies.delete(id);
    }
  }
  for (const body of created) {
    bodies.set(body.id, body);
  }
  rebuildEdges();
  if (impact) {
    mapImpact();
  }
  refreshFocus();
  heat = Math.max(heat, 0.7);
}

function bodyFor(id) {
  const key = rep.get(id);
  return key ? bodies.get(key) : null;
}

function makeBody(id) {
  const core = id.startsWith("core:");
  const treeId = core ? id.slice(5) : id;
  const item = tree.get(treeId);
  let origin = null;
  let spread = 60;
  let burst = 1;
  for (let cursor = treeId; cursor !== null && cursor !== undefined && cursor !== ""; cursor = tree.get(cursor)?.parent) {
    if (bodies.has(cursor)) {
      origin = bodies.get(cursor);
      spread = origin.r * 0.5;
      burst = 5;
      break;
    }
    if (halos.has(cursor) && cursor !== treeId) {
      origin = halos.get(cursor);
      spread = origin.r * 0.4;
      burst = 3;
      break;
    }
  }
  if (!origin && halos.has(treeId)) {
    origin = halos.get(treeId);
    spread = 0;
    burst = 0;
  }
  const angle = Math.random() * Math.PI * 2;
  const reach = Math.random() * spread;
  const kind = core ? "core" : item.kind;
  const preview = [];
  if (!core) {
    for (const child of item.children.slice(0, 7)) {
      preview.push(tree.get(child).kind);
    }
  }
  return {
    id,
    treeId,
    kind,
    r: core ? BASE_R.core : radiusOf(treeId),
    x: (origin ? origin.x : 0) + Math.cos(angle) * reach,
    y: (origin ? origin.y : 0) + Math.sin(angle) * reach,
    vx: Math.cos(angle) * burst * (0.6 + Math.random()),
    vy: Math.sin(angle) * burst * (0.6 + Math.random()),
    born: now(),
    fixed: false,
    pinned: false,
    glow: 1,
    preview,
    seed: Math.random(),
  };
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
  const body = bodies.get(id);
  expanded.add(id);
  recompute();
  if (body) {
    ripple(body.x, body.y, COLOR[body.kind], body.r, body.r * 3.2, 0.7);
  }
  if (!quiet) {
    cam.fit = { until: now() + 1.1, ids: new Set([...bodies.values()].filter((item) => isWithin(item.treeId, id)).map((item) => item.id)), zoomIn: false };
    announce(`${nameOf(id)} open. ${tree.get(id).children.length} members.`);
  }
}

function collapse(id) {
  if (!expanded.has(id)) {
    return;
  }
  const halo = halos.get(id);
  const center = halo ? { x: halo.x, y: halo.y } : { x: 0, y: 0 };
  for (const body of bodies.values()) {
    if (isWithin(body.treeId, id)) {
      body.absorbing = true;
      leaving.push({ x: body.x, y: body.y, r: body.r, kind: body.kind, t0: now(), mode: "absorb", tx: center.x, ty: center.y });
    }
  }
  for (const open of [...expanded]) {
    if (isWithin(open, id)) {
      expanded.delete(open);
    }
  }
  recompute();
  const body = bodies.get(id);
  if (body) {
    body.x = center.x;
    body.y = center.y;
    body.vx = 0;
    body.vy = 0;
    body.born = now() + 0.12;
  }
  if (halo) {
    ripple(center.x, center.y, COLOR[tree.get(id).kind], halo.r, body ? body.r : 4, 0.5);
  }
  announce(`${nameOf(id)} closed.`);
}

function expandLevel() {
  if (!tree) {
    return;
  }
  const open = [...bodies.values()].filter((body) => body.kind !== "core" && canExpand(body.treeId));
  if (open.length === 0) {
    return;
  }
  for (const body of open) {
    expanded.add(body.treeId);
    ripple(body.x, body.y, COLOR[body.kind], body.r, body.r * 2.6, 0.7);
  }
  recompute();
  cam.fit = { until: now() + 1.6, ids: null, zoomIn: false };
}

function collapseAll() {
  if (!tree) {
    return;
  }
  const top = groups.filter((group) => group.depth === 0).map((group) => group.id);
  for (const id of top) {
    collapse(id);
  }
  cam.fit = { until: now() + 1.4, ids: null, zoomIn: true };
}

function reveal(id) {
  if (!tree || !tree.has(id)) {
    return;
  }
  const closed = ancestorsOf(id).filter((ancestor) => ancestor !== "" && !expanded.has(ancestor));
  if (closed.length === 0) {
    return;
  }
  const from = bodyFor(id);
  for (const ancestor of closed) {
    expanded.add(ancestor);
  }
  recompute();
  if (from) {
    ripple(from.x, from.y, COLOR[from.kind], from.r, from.r * 3, 0.7);
  }
}

function revealMany(ids) {
  let changed = false;
  for (const id of ids) {
    for (const ancestor of ancestorsOf(id)) {
      if (ancestor !== "" && !expanded.has(ancestor)) {
        expanded.add(ancestor);
        changed = true;
      }
    }
  }
  if (changed) {
    recompute();
  }
  return changed;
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
  revealMany(ids);
  select(primary);
  const live = ids.map((id) => bodyFor(id)).filter(Boolean).map((body) => body.id);
  if (live.length) {
    cam.fit = { until: now() + 1.6, ids: new Set(live), zoomIn: true };
  }
  announce(`${ids.length} entry ${ids.length === 1 ? "point" : "points"}. Starting at ${nameOf(primary)}.`);
}

/* ---------- Selection and focus ---------- */

function focusOn(id) {
  if (!tree || !tree.has(id)) {
    return;
  }
  reveal(id);
  select(id);
  const body = bodyFor(id);
  if (body) {
    cam.follow = body.id;
    cam.followUntil = now() + 1.4;
    cam.fit = null;
    cam.tk = Math.min(2.4, Math.max(cam.tk, 18 / body.r));
  } else if (halos.has(id)) {
    const ids = new Set([...bodies.values()].filter((item) => isWithin(item.treeId, id)).map((item) => item.id));
    cam.fit = { until: now() + 1, ids, zoomIn: true };
  }
}

function select(id) {
  selected = id;
  pickedEdge = null;
  refreshFocus();
  showDetail(id);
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
}

function anchorBody() {
  if (hovered) {
    return hovered;
  }
  if (!selected || halos.has(selected)) {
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
    if (selected && halos.has(selected)) {
      focusBodies = new Set([...bodies.values()].filter((body) => isWithin(body.treeId, selected)).map((body) => body.id));
      focusEdges = new Set(edges.filter((edge) => focusBodies.has(edge.a) || focusBodies.has(edge.b)).map((edge) => edge.key));
      for (const edge of edges) {
        if (focusEdges.has(edge.key)) {
          focusBodies.add(edge.a);
          focusBodies.add(edge.b);
        }
      }
    }
    return;
  }
  const hovering = anchor === hovered;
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
    const own = body.kind === "core" ? [body.treeId] : [...subtree(body.treeId)];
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
      effects.push({ x: body.x, y: body.y, color: COLOR.changed, from: body.r, to: body.r * 5, t0: now() + ring * 0.2, dur: 1.1, width: 2.5 });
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
      const body = bodies.get(id);
      if (body && motionOn) {
        effects.push({ x: body.x, y: body.y, color: COLOR[hit.cls], from: body.r, to: body.r * 2.6 + 10, t0: now(), dur: 0.8, width: 2 });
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

/* ---------- Physics ---------- */

function tick() {
  if (heat < 0.004 || bodies.size === 0) {
    return;
  }
  const list = [...bodies.values()];
  const count = list.length;
  const centers = new Map();
  const members = new Map();
  const chainOf = new Map();
  for (const body of list) {
    const chain = [];
    let group = groupOf.get(body.id);
    while (group !== undefined) {
      chain.push(group);
      let center = centers.get(group);
      if (!center) {
        center = { x: 0, y: 0, n: 0 };
        centers.set(group, center);
        members.set(group, []);
      }
      center.x += body.x;
      center.y += body.y;
      center.n += 1;
      members.get(group).push(body);
      if (group === "") {
        break;
      }
      group = groupParent.get(group);
    }
    chainOf.set(body.id, chain);
  }
  for (const center of centers.values()) {
    center.x /= center.n;
    center.y /= center.n;
  }
  const h = heat;
  for (let i = 0; i < count; i += 1) {
    const p = list[i];
    const pg = groupOf.get(p.id);
    for (let j = i + 1; j < count; j += 1) {
      const q = list[j];
      let dx = q.x - p.x;
      let dy = q.y - p.y;
      let d2 = dx * dx + dy * dy;
      if (d2 < 0.01) {
        dx = Math.random() - 0.5;
        dy = Math.random() - 0.5;
        d2 = dx * dx + dy * dy;
      }
      const same = pg === groupOf.get(q.id);
      if (d2 > (same ? 360000 : 6400)) {
        continue;
      }
      const d = Math.sqrt(d2);
      let push = same ? (((p.r + 10) * (q.r + 10) * 1.1) / d2) * h : 0;
      const gap = p.r + q.r + (same ? 10 : 18) - d;
      if (gap > 0) {
        push += gap * 0.35;
      }
      const ux = dx / d;
      const uy = dy / d;
      const pw = q.r / (p.r + q.r);
      const qw = 1 - pw;
      p.vx -= ux * push * pw;
      p.vy -= uy * push * pw;
      q.vx += ux * push * qw;
      q.vy += uy * push * qw;
    }
  }
  for (const edge of edges) {
    const p = bodies.get(edge.a);
    const q = bodies.get(edge.b);
    if (!p || !q) {
      continue;
    }
    const dx = q.x - p.x;
    const dy = q.y - p.y;
    const d = Math.hypot(dx, dy) || 1;
    const same = groupOf.get(p.id) === groupOf.get(q.id);
    const strength = (same ? 0.018 : 0.0025) * Math.min(3, 1 + Math.log2(edge.count)) * h;
    const pull = (d - (p.r + q.r + 70)) * strength;
    p.vx += (dx / d) * pull;
    p.vy += (dy / d) * pull;
    q.vx -= (dx / d) * pull;
    q.vy -= (dy / d) * pull;
  }
  for (const body of list) {
    const chain = chainOf.get(body.id);
    chain.forEach((group, level) => {
      const center = centers.get(group);
      const strength = group === "" ? 0.008 : 0.07 / (level + 1);
      body.vx += (center.x - body.x) * strength * h;
      body.vy += (center.y - body.y) * strength * h;
    });
  }
  separateHalos(members);
  for (const body of list) {
    if (body.fixed || body.pinned) {
      body.vx = 0;
      body.vy = 0;
      continue;
    }
    body.vx *= 0.58;
    body.vy *= 0.58;
    const speed = Math.hypot(body.vx, body.vy);
    if (speed > 40) {
      body.vx *= 40 / speed;
      body.vy *= 40 / speed;
    }
    body.x += body.vx;
    body.y += body.vy;
  }
  heat *= 0.988;
}

function separateHalos(members) {
  const siblings = new Map();
  for (const group of groups) {
    const parent = groupParent.get(group.id);
    const list = siblings.get(parent) ?? [];
    list.push(group.id);
    siblings.set(parent, list);
  }
  for (const [parent, ids] of siblings) {
    for (let i = 0; i < ids.length; i += 1) {
      const a = halos.get(ids[i]);
      for (let j = i + 1; j < ids.length; j += 1) {
        const b = halos.get(ids[j]);
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const d = Math.hypot(dx, dy) || 1;
        const overlap = a.r + b.r + 28 - d;
        if (overlap > 0) {
          const force = Math.min(overlap, 120) * 0.1;
          nudge(members.get(ids[i]), (-dx / d) * force, (-dy / d) * force);
          nudge(members.get(ids[j]), (dx / d) * force, (dy / d) * force);
        }
      }
      for (const body of members.get(parent) ?? []) {
        if (groupOf.get(body.id) !== parent) {
          continue;
        }
        const dx = body.x - a.x;
        const dy = body.y - a.y;
        const d = Math.hypot(dx, dy) || 1;
        const overlap = a.r + body.r + 22 - d;
        if (overlap > 0) {
          const force = Math.min(overlap, 120);
          body.vx += (dx / d) * force * 0.16;
          body.vy += (dy / d) * force * 0.16;
          nudge(members.get(ids[i]), (-dx / d) * force * 0.03, (-dy / d) * force * 0.03);
        }
      }
    }
  }
}

function nudge(list, dx, dy = 0) {
  if (!list) {
    return;
  }
  for (const body of list) {
    body.vx += dx;
    body.vy += dy;
  }
}

function updateHalos() {
  const ordered = [...groups].sort((a, b) => b.depth - a.depth);
  const extent = new Map();
  for (const body of bodies.values()) {
    const group = groupOf.get(body.id);
    const list = extent.get(group) ?? [];
    list.push({ x: body.x, y: body.y, r: body.r });
    extent.set(group, list);
  }
  for (const group of ordered) {
    const list = extent.get(group.id) ?? [];
    const halo = halos.get(group.id);
    if (list.length === 0 || !halo) {
      continue;
    }
    let x = 0;
    let y = 0;
    for (const item of list) {
      x += item.x;
      y += item.y;
    }
    x /= list.length;
    y /= list.length;
    let r = 0;
    for (const item of list) {
      r = Math.max(r, Math.hypot(item.x - x, item.y - y) + item.r);
    }
    r += 16;
    halo.x += (x - halo.x) * 0.3;
    halo.y += (y - halo.y) * 0.3;
    halo.r += (r - halo.r) * 0.25;
    const parent = groupParent.get(group.id);
    const up = extent.get(parent) ?? [];
    up.push({ x: halo.x, y: halo.y, r: halo.r });
    extent.set(parent, up);
  }
}

/* ---------- Camera ---------- */

function updateCamera(dt) {
  const t = now();
  if (cam.fit && t < cam.fit.until) {
    const box = bounds(cam.fit.hits ? new Set(bodyHits.keys()) : cam.fit.ids);
    if (box) {
      const free = freeArea();
      const k = clamp(Math.min((free.x2 - free.x1 - 60) / Math.max(box.w, 1), (free.y2 - free.y1 - 40) / Math.max(box.h, 1)), 0.05, 2.2);
      cam.tk = cam.fit.zoomIn ? k : Math.min(cam.tk, k);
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
      cam.tx = body.x - ((free.x1 + free.x2) / 2 - W / 2) / cam.tk;
      cam.ty = body.y - ((free.y1 + free.y2) / 2 - H / 2) / cam.tk;
    }
  } else {
    cam.follow = "";
  }
  const ease = reduceMotion.matches ? 1 : 1 - Math.pow(0.0015, dt);
  cam.x += (cam.tx - cam.x) * ease;
  cam.y += (cam.ty - cam.y) * ease;
  cam.k += (cam.tk - cam.k) * ease;
}

function bounds(ids) {
  let x1 = Infinity;
  let y1 = Infinity;
  let x2 = -Infinity;
  let y2 = -Infinity;
  const take = (x, y, r) => {
    x1 = Math.min(x1, x - r);
    y1 = Math.min(y1, y - r);
    x2 = Math.max(x2, x + r);
    y2 = Math.max(y2, y + r);
  };
  for (const body of bodies.values()) {
    if (!ids || ids.has(body.id)) {
      take(body.x, body.y, body.r + 30);
    }
  }
  if (!ids) {
    for (const halo of halos.values()) {
      take(halo.x, halo.y, halo.r + 20);
    }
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
    const lens = $("#lens");
    if (lens.offsetParent !== null) {
      area.x1 = lens.getBoundingClientRect().right;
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

/* ---------- Frame ---------- */

let lastFrame = performance.now();
let shownZoom = "";

function frame(time) {
  const dt = Math.min(0.05, (time - lastFrame) / 1000);
  lastFrame = time;
  if (tree) {
    tick();
    updateHalos();
    updateCamera(dt);
    updateImpact();
    updateEmphasis(dt);
  }
  render();
  requestAnimationFrame(frame);
}

function updateEmphasis(dt) {
  const ease = 1 - Math.pow(0.004, dt);
  const hop = waveHop();
  const impactLead = impact && !hovered && !pickedEdge;
  for (const body of bodies.values()) {
    let target = 1;
    if (focusBodies && !impactLead) {
      target = focusBodies.has(body.id) ? 1 : 0.14;
    } else if (impactLead) {
      const hit = bodyHits.get(body.id);
      target = hit && hop >= hit.hop ? 1 : 0.2;
      if (focusBodies && focusBodies.has(body.id)) {
        target = Math.max(target, 0.75);
      }
    }
    body.glow += (target - body.glow) * ease;
  }
  for (const edge of edges) {
    let target = 0.3;
    if (edge === hoveredEdge || edge === pickedEdge) {
      target = 1;
    } else if (focusEdges && !impactLead) {
      target = focusEdges.has(edge.key) ? 0.95 : 0.03;
    } else if (impactLead) {
      const hit = impactEdges.get(edge.key);
      target = hit && hop >= hit.hop - 0.1 ? 0.9 : 0.05;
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
  drawHalos();
  drawEdges();
  drawStubs();
  drawParticles();
  drawTrails();
  drawEffects();
  drawLeaving();
  drawBodies();
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  drawLabels();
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
  ctx.fillStyle = "rgba(150, 172, 214, 0.075)";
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

function drawHalos() {
  const k = cam.k;
  const ordered = [...groups].sort((a, b) => a.depth - b.depth);
  for (const group of ordered) {
    const halo = halos.get(group.id);
    if (!halo || halo.r < 2) {
      continue;
    }
    const kind = tree.get(group.id).kind;
    const color = COLOR[kind];
    const chosen = selected === group.id;
    const dim = focusBodies && !chosen ? 0.55 : 1;
    ctx.beginPath();
    ctx.arc(halo.x, halo.y, halo.r, 0, Math.PI * 2);
    ctx.fillStyle = tint(color, (0.05 + group.depth * 0.012) * dim);
    ctx.fill();
    ctx.lineWidth = (chosen ? 2 : 1.1) / k;
    ctx.strokeStyle = tint(color, (chosen ? 0.85 : 0.34) * dim);
    ctx.stroke();
  }
}

function edgeGeometry(edge) {
  const p = bodies.get(edge.a);
  const q = bodies.get(edge.b);
  if (!p || !q) {
    return null;
  }
  const dx = q.x - p.x;
  const dy = q.y - p.y;
  const d = Math.hypot(dx, dy) || 1;
  const bend = d * CURVE[edge.kind];
  const cx = (p.x + q.x) / 2 - (dy / d) * bend;
  const cy = (p.y + q.y) / 2 + (dx / d) * bend;
  const sd = Math.hypot(cx - p.x, cy - p.y) || 1;
  const ed = Math.hypot(cx - q.x, cy - q.y) || 1;
  const pr = p.r * appear(p);
  const qr = q.r * appear(q);
  const g = {
    sx: p.x + ((cx - p.x) / sd) * pr,
    sy: p.y + ((cy - p.y) / sd) * pr,
    cx,
    cy,
    ex: q.x + ((cx - q.x) / ed) * (qr + 3 / cam.k),
    ey: q.y + ((cy - q.y) / ed) * (qr + 3 / cam.k),
  };
  g.len = Math.max(1, Math.hypot(g.ex - g.sx, g.ey - g.sy) * 1.04);
  edge.g = g;
  return g;
}

function quad(g, t) {
  const u = 1 - t;
  return { x: u * u * g.sx + 2 * u * t * g.cx + t * t * g.ex, y: u * u * g.sy + 2 * u * t * g.cy + t * t * g.ey };
}

function drawEdges() {
  const k = cam.k;
  const hop = waveHop();
  for (const edge of edges) {
    const g = edgeGeometry(edge);
    if (!g || edge.glow < 0.02) {
      continue;
    }
    const lit = impact && !hovered ? impactEdges.get(edge.key) : null;
    const color = lit && hop >= lit.hop - 0.1 ? COLOR[lit.cls] : COLOR[edge.kind];
    const width = (1 + Math.log2(edge.count) * 0.7) * (edge.glow > 0.6 ? 1.35 : 1);
    ctx.beginPath();
    ctx.moveTo(g.sx, g.sy);
    ctx.quadraticCurveTo(g.cx, g.cy, g.ex, g.ey);
    ctx.lineWidth = width / k;
    ctx.strokeStyle = tint(color, edge.glow * 0.75);
    if (edge.resolved === 0) {
      ctx.setLineDash([6 / k, 5 / k]);
      ctx.lineDashOffset = motionOn ? (-now() * 18) / k : 0;
    } else {
      ctx.setLineDash([]);
    }
    ctx.stroke();
    if (edge.glow > 0.25) {
      const angle = Math.atan2(g.ey - g.cy, g.ex - g.cx);
      const size = (5 + width) / k;
      ctx.setLineDash([]);
      ctx.beginPath();
      ctx.moveTo(g.ex, g.ey);
      ctx.lineTo(g.ex - Math.cos(angle - 0.45) * size, g.ey - Math.sin(angle - 0.45) * size);
      ctx.lineTo(g.ex - Math.cos(angle + 0.45) * size, g.ey - Math.sin(angle + 0.45) * size);
      ctx.closePath();
      ctx.fillStyle = tint(color, edge.glow * 0.9);
      ctx.fill();
    }
  }
  ctx.setLineDash([]);
}

function drawParticles() {
  const k = cam.k;
  const t = now();
  let budget = 2600;
  ctx.globalCompositeOperation = "lighter";
  for (const edge of edges) {
    if (!edge.g || edge.glow < 0.18 || budget <= 0) {
      continue;
    }
    const g = edge.g;
    const n = Math.min(4, 1 + Math.floor(Math.log2(edge.count)));
    const speed = SPEED[edge.kind] * (edge.glow > 0.6 ? 1.35 : 1);
    const color = COLOR[edge.kind];
    const flicker = edge.resolved === 0 ? 0.55 + 0.45 * Math.sin(t * 7 + edge.seed * 20) : 1;
    ctx.fillStyle = tint(color, 0.16 * edge.glow * flicker);
    ctx.beginPath();
    const points = [];
    for (let i = 0; i < n; i += 1) {
      const phase = motionOn ? ((t * speed) / g.len + i / n + edge.seed) % 1 : (i + 0.5) / n;
      const at = quad(g, phase);
      const fade = Math.sqrt(Math.sin(Math.PI * phase));
      points.push([at, fade]);
      ctx.moveTo(at.x + (5.5 * fade) / k, at.y);
      ctx.arc(at.x, at.y, (5.5 * fade) / k, 0, Math.PI * 2);
    }
    ctx.fill();
    ctx.fillStyle = tint(color, 0.95 * edge.glow * flicker);
    ctx.beginPath();
    for (const [at, fade] of points) {
      ctx.moveTo(at.x + (2 * fade) / k, at.y);
      ctx.arc(at.x, at.y, (2 * fade + 0.2) / k, 0, Math.PI * 2);
    }
    ctx.fill();
    budget -= n;
  }
  ctx.globalCompositeOperation = "source-over";
}

function drawStubs() {
  if (stubs.length === 0) {
    return;
  }
  const body = bodies.get(anchorBody());
  if (!body) {
    return;
  }
  const k = cam.k;
  const spread = Math.min(Math.PI * 1.3, stubs.length * 0.34);
  const base = Math.atan2(body.y - cam.y, body.x - cam.x) || 0;
  ctx.setLineDash([1.5 / k, 4 / k]);
  ctx.lineWidth = 1.4 / k;
  stubs.forEach((stub, index) => {
    const angle = base - spread / 2 + (stubs.length === 1 ? spread / 2 : (index / (stubs.length - 1)) * spread);
    const inner = body.r + 4 / k;
    const outer = body.r + (58 + (index % 2) * 26) / k;
    stub.x = body.x + Math.cos(angle) * outer;
    stub.y = body.y + Math.sin(angle) * outer;
    stub.angle = angle;
    ctx.beginPath();
    ctx.moveTo(body.x + Math.cos(angle) * inner, body.y + Math.sin(angle) * inner);
    ctx.lineTo(stub.x, stub.y);
    ctx.strokeStyle = tint(COLOR[stub.kind], 0.6);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(stub.x, stub.y, 3 / k, 0, Math.PI * 2);
    ctx.stroke();
  });
  ctx.setLineDash([]);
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
    const mx = (from.x + to.x) / 2 + (to.y - from.y) * 0.12;
    const my = (from.y + to.y) / 2 - (to.x - from.x) * 0.12;
    const g = { sx: from.x, sy: from.y, cx: mx, cy: my, ex: to.x, ey: to.y };
    const color = COLOR[trail.cls];
    ctx.beginPath();
    ctx.moveTo(g.sx, g.sy);
    const steps = 18;
    for (let i = 1; i <= steps; i += 1) {
      const at = quad(g, (i / steps) * head);
      ctx.lineTo(at.x, at.y);
    }
    ctx.lineWidth = 2.4 / k;
    ctx.strokeStyle = tint(color, 0.45 * fadeOut);
    ctx.stroke();
    for (let i = 0; i < 7; i += 1) {
      const at = quad(g, Math.max(0, head - i * 0.025));
      ctx.beginPath();
      ctx.arc(at.x, at.y, ((5 - i * 0.6) * (i === 0 ? 1.4 : 1)) / k, 0, Math.PI * 2);
      ctx.fillStyle = tint(i === 0 ? "#ffffff" : color, (0.85 - i * 0.11) * fadeOut);
      ctx.fill();
    }
  }
  ctx.globalCompositeOperation = "source-over";
}

function drawEffects() {
  const t = now();
  const k = cam.k;
  effects = effects.filter((effect) => t < effect.t0 + effect.dur);
  for (const effect of effects) {
    if (t < effect.t0) {
      continue;
    }
    const p = (t - effect.t0) / effect.dur;
    const e = 1 - Math.pow(1 - p, 3);
    ctx.beginPath();
    ctx.arc(effect.x, effect.y, Math.max(0.5, effect.from + (effect.to - effect.from) * e), 0, Math.PI * 2);
    ctx.lineWidth = (effect.width * (1 - p * 0.6)) / k;
    ctx.strokeStyle = tint(effect.color, 0.7 * (1 - p));
    ctx.stroke();
  }
}

function drawLeaving() {
  const t = now();
  leaving = leaving.filter((ghost) => t - ghost.t0 < 0.45);
  for (const ghost of leaving) {
    const p = easeInOut((t - ghost.t0) / 0.45);
    let x = ghost.x;
    let y = ghost.y;
    let r = ghost.r;
    if (ghost.mode === "absorb") {
      x += (ghost.tx - x) * p;
      y += (ghost.ty - y) * p;
      r *= 1 - p * 0.8;
    } else {
      r *= 1 + p * 0.7;
    }
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fillStyle = tint(COLOR[ghost.kind], 0.22 * (1 - p));
    ctx.fill();
    ctx.lineWidth = 1.4 / cam.k;
    ctx.strokeStyle = tint(COLOR[ghost.kind], 0.8 * (1 - p));
    ctx.stroke();
  }
}

function appear(body) {
  const p = clamp((now() - body.born) / 0.55, 0, 1);
  if (p >= 1) {
    return 1;
  }
  const c = 1.7;
  return 1 + (c + 1) * Math.pow(p - 1, 3) + c * Math.pow(p - 1, 2);
}

function drawBodies() {
  const k = cam.k;
  const t = now();
  const hop = waveHop();
  const anchor = anchorBody();
  const list = [...bodies.values()].sort((a, b) => b.r - a.r);
  for (const body of list) {
    const scale = appear(body);
    if (scale <= 0.01) {
      continue;
    }
    const r = body.r * scale;
    const alpha = body.glow;
    const hit = bodyHits.get(body.id);
    const lit = hit && hop >= hit.hop;
    const color = COLOR[body.kind];
    if (lit) {
      const breathe = motionOn ? 0.5 + 0.5 * Math.sin(t * 2.4 + body.seed * 6) : 0.6;
      ctx.globalCompositeOperation = "lighter";
      ctx.beginPath();
      ctx.arc(body.x, body.y, r + (6 + breathe * 6) / k, 0, Math.PI * 2);
      ctx.fillStyle = tint(COLOR[hit.cls], 0.1 + breathe * 0.1);
      ctx.fill();
      ctx.globalCompositeOperation = "source-over";
    }
    ctx.beginPath();
    ctx.arc(body.x, body.y, r, 0, Math.PI * 2);
    ctx.fillStyle = mix(COLOR.sheet, lit ? COLOR[hit.cls] : color, (lit ? 0.42 : 0.24) * (0.4 + 0.6 * alpha));
    ctx.globalAlpha = 0.35 + 0.65 * alpha;
    ctx.fill();
    ctx.lineWidth = (body.kind === "core" ? 1.2 : 1.6) / k;
    ctx.strokeStyle = tint(lit ? COLOR[hit.cls] : color, 0.9);
    if (body.kind === "core") {
      ctx.setLineDash([3 / k, 3 / k]);
    }
    ctx.stroke();
    ctx.setLineDash([]);
    if (body.preview.length > 0 && r * k > 9) {
      const ring = r * 0.52;
      const dot = Math.max(1.2 / k, r * 0.11);
      body.preview.forEach((kind, index) => {
        const angle = (index / body.preview.length) * Math.PI * 2 - Math.PI / 2;
        ctx.beginPath();
        ctx.arc(body.x + Math.cos(angle) * ring, body.y + Math.sin(angle) * ring, dot, 0, Math.PI * 2);
        ctx.fillStyle = tint(COLOR[kind], 0.85);
        ctx.fill();
      });
      ctx.beginPath();
      ctx.arc(body.x, body.y, r + 3.5 / k, 0, Math.PI * 2);
      ctx.lineWidth = 1 / k;
      ctx.strokeStyle = tint(color, 0.3);
      ctx.stroke();
    } else if (body.preview.length === 0) {
      ctx.beginPath();
      ctx.arc(body.x, body.y, r * 0.32, 0, Math.PI * 2);
      ctx.fillStyle = tint(lit ? COLOR[hit.cls] : color, 0.75);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
    if (body.treeId === selected || (body.id === anchor && body.id !== hovered)) {
      const pulse = motionOn ? Math.sin(t * 3) * 1.5 : 0;
      ctx.beginPath();
      ctx.arc(body.x, body.y, r + (7 + pulse) / k, 0, Math.PI * 2);
      ctx.lineWidth = 2 / k;
      ctx.strokeStyle = "rgba(233, 238, 246, 0.9)";
      ctx.stroke();
    } else if (body.id === hovered) {
      ctx.beginPath();
      ctx.arc(body.x, body.y, r + 5 / k, 0, Math.PI * 2);
      ctx.lineWidth = 1.5 / k;
      ctx.strokeStyle = "rgba(233, 238, 246, 0.55)";
      ctx.stroke();
    }
    if (body.pinned) {
      ctx.beginPath();
      ctx.arc(body.x, body.y - r - 4 / k, 2.5 / k, 0, Math.PI * 2);
      ctx.fillStyle = COLOR.ink;
      ctx.fill();
    }
    if (symbols.get(body.treeId)?.is_entrypoint) {
      ctx.beginPath();
      ctx.arc(body.x, body.y, r + 3 / k, 0, Math.PI * 2);
      ctx.lineWidth = 2 / k;
      ctx.strokeStyle = tint(COLOR.entry, 0.95);
      ctx.stroke();
      const bx = body.x - r * 0.72;
      const by = body.y - r - 7 / k;
      const s = 3.4 / k;
      ctx.beginPath();
      ctx.moveTo(bx - s, by - s);
      ctx.lineTo(bx - s, by + s);
      ctx.lineTo(bx + s, by);
      ctx.closePath();
      ctx.fillStyle = tint(COLOR.entry, 0.95);
      ctx.fill();
    }
  }
}

function drawLabels() {
  const k = cam.k;
  const anchor = anchorBody();
  const hop = waveHop();
  const placed = [];
  haloTabs = [];
  const fits = (rect) => placed.every((box) => rect.x2 < box.x1 || rect.x1 > box.x2 || rect.y2 < box.y1 || rect.y1 > box.y2);

  ctx.textBaseline = "middle";
  ctx.textAlign = "center";
  const ordered = [...groups].sort((a, b) => a.depth - b.depth);
  for (const group of ordered) {
    const halo = halos.get(group.id);
    if (!halo) {
      continue;
    }
    const top = toScreen(halo.x, halo.y - halo.r);
    if (halo.r * k < 14 || top.x < -200 || top.x > W + 200 || top.y < -40 || top.y > H + 40) {
      continue;
    }
    const item = tree.get(group.id);
    const font = `600 12px ${FACE}`;
    const name = item.name.length > 28 ? `${item.name.slice(0, 26)}…` : item.name;
    const width = measure(name, font) + 34;
    const rect = { x1: top.x - width / 2, y1: top.y - 11, x2: top.x + width / 2, y2: top.y + 11 };
    if (selected !== group.id && !fits(rect)) {
      continue;
    }
    placed.push(rect);
    haloTabs.push({ id: group.id, ...rect });
    ctx.globalAlpha = selected === group.id || (!focusBodies && !impact) ? 1 : 0.6;
    roundRect(rect.x1, rect.y1, width, 22, 11);
    ctx.fillStyle = selected === group.id ? mix(COLOR.sheet, COLOR[item.kind], 0.45) : mix(COLOR.sheet, COLOR[item.kind], 0.2);
    ctx.fill();
    ctx.lineWidth = 1;
    ctx.strokeStyle = tint(COLOR[item.kind], 0.6);
    ctx.stroke();
    ctx.font = font;
    ctx.fillStyle = COLOR.ink;
    ctx.textAlign = "left";
    ctx.fillText(name, rect.x1 + 10, top.y + 0.5);
    ctx.fillStyle = COLOR.mist;
    ctx.fillText("−", rect.x2 - 17, top.y + 0.5);
    ctx.textAlign = "center";
    ctx.globalAlpha = 1;
  }

  const candidates = [];
  for (const body of bodies.values()) {
    const at = toScreen(body.x, body.y);
    const rs = body.r * k * appear(body);
    if (at.x < -100 || at.x > W + 100 || at.y < -60 || at.y > H + 60) {
      continue;
    }
    const hit = bodyHits.get(body.id);
    const lit = hit && hop >= hit.hop;
    const special = body.id === hovered || body.treeId === selected || body.id === anchor;
    const focused = focusBodies && focusBodies.has(body.id);
    const container = body.kind === "package" || body.kind === "module";
    const show = special || (body.glow > 0.4 && (rs >= 9 || (container && rs >= 5) || (focused && rs >= 3) || (lit && rs >= 3)));
    if (!show) {
      continue;
    }
    let priority = rs;
    if (container) {
      priority += 20;
    }
    if (focused) {
      priority += 200;
    }
    if (lit) {
      priority += 300;
    }
    if (special) {
      priority += 1000;
    }
    candidates.push({ body, at, rs, priority, special, lit, hit });
  }
  candidates.sort((a, b) => b.priority - a.priority);
  for (const item of candidates.slice(0, 420)) {
    const { body, at, rs } = item;
    const name = body.kind === "core" ? "top-level code" : tree.get(body.treeId).name;
    const font = body.kind === "package" ? `600 14px ${FACE}` : body.kind === "module" ? `600 13px ${FACE}` : `400 12px ${FACE}`;
    const width = measure(name, font);
    const y = at.y + rs + 11;
    const rect = { x1: at.x - width / 2 - 3, y1: y - 8, x2: at.x + width / 2 + 3, y2: y + 8 };
    if (!item.special && !fits(rect)) {
      continue;
    }
    placed.push(rect);
    ctx.font = font;
    ctx.globalAlpha = item.special ? 1 : clamp(body.glow * 1.2, 0, 1);
    ctx.lineWidth = 3.5;
    ctx.lineJoin = "round";
    ctx.strokeStyle = "rgba(14, 23, 38, 0.92)";
    ctx.strokeText(name, at.x, y);
    ctx.fillStyle = item.lit ? COLOR[item.hit.cls] : COLOR.ink;
    ctx.fillText(name, at.x, y);
    const size = body.kind === "core" ? 0 : tree.get(body.treeId).size - (tree.get(body.treeId).symbol ? 1 : 0);
    if (size > 0 && rs > 15) {
      ctx.font = `600 ${Math.min(14, Math.max(10, rs * 0.32))}px ${FACE}`;
      ctx.fillStyle = "rgba(233, 238, 246, 0.85)";
      ctx.fillText(String(size), at.x, at.y + 0.5);
    }
    if (item.hit && item.lit && item.hit.n > 1 && rs > 6) {
      const label = String(item.hit.n);
      ctx.font = `600 11px ${FACE}`;
      const w = measure(label, ctx.font) + 10;
      const bx = at.x + rs * 0.7;
      const by = at.y - rs * 0.7;
      roundRect(bx - w / 2, by - 8, w, 16, 8);
      ctx.fillStyle = COLOR[item.hit.cls];
      ctx.fill();
      ctx.fillStyle = "#1a1206";
      ctx.fillText(label, bx, by + 0.5);
    }
    ctx.globalAlpha = 1;
  }

  for (const stub of stubs) {
    if (stub.x === undefined) {
      continue;
    }
    const at = toScreen(stub.x, stub.y);
    const font = `400 11px ${FACE}`;
    ctx.font = font;
    const text = `${stub.text} ?`;
    const right = Math.cos(stub.angle) >= 0;
    ctx.textAlign = right ? "left" : "right";
    const x = at.x + (right ? 7 : -7);
    ctx.lineWidth = 3;
    ctx.strokeStyle = "rgba(14, 23, 38, 0.92)";
    ctx.strokeText(text, x, at.y);
    ctx.fillStyle = COLOR.mist;
    ctx.fillText(text, x, at.y);
    ctx.textAlign = "center";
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
  matches.hidden = true;
  if (pointers.size === 2) {
    const [a, b] = [...pointers.values()];
    pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), k: cam.k };
    press = null;
    return;
  }
  if (event.button !== 0) {
    return;
  }
  const body = bodyAt(event.clientX, event.clientY);
  press = { sx: event.clientX, sy: event.clientY, x0: cam.x, y0: cam.y, moved: false, body };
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
      if (press.body) {
        press.body.fixed = true;
      }
    }
    if (press.moved) {
      if (press.body) {
        const world = toWorld(event.clientX, event.clientY);
        press.body.x = world.x;
        press.body.y = world.y;
        heat = Math.max(heat, 0.35);
      } else {
        cam.x = cam.tx = press.x0 - dx / cam.k;
        cam.y = cam.ty = press.y0 - dy / cam.k;
        cam.fit = null;
        cam.follow = "";
      }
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
  if (done.moved) {
    if (done.body) {
      done.body.fixed = false;
      done.body.pinned = true;
    }
    return;
  }
  click(event.clientX, event.clientY);
});

canvas.addEventListener("pointercancel", (event) => {
  pointers.delete(event.pointerId);
  pinch = null;
  if (press && press.body) {
    press.body.fixed = false;
  }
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
  if (target.type === "body" || target.type === "halo" || target.type === "tab") {
    openMenu(target, event.clientX, event.clientY);
  }
});

function targetAt(sx, sy) {
  const tab = haloTabs.find((rect) => sx >= rect.x1 && sx <= rect.x2 && sy >= rect.y1 && sy <= rect.y2);
  if (tab) {
    return { type: "tab", id: tab.id, closer: sx > tab.x2 - 26 };
  }
  const body = bodyAt(sx, sy);
  if (body) {
    return { type: "body", body, id: body.kind === "core" ? body.treeId : body.treeId };
  }
  const edge = edgeAt(sx, sy);
  if (edge) {
    return { type: "edge", edge };
  }
  const world = toWorld(sx, sy);
  let best = null;
  for (const group of groups) {
    const halo = halos.get(group.id);
    if (halo && Math.hypot(world.x - halo.x, world.y - halo.y) <= halo.r && (!best || group.depth > best.depth)) {
      best = group;
    }
  }
  if (best) {
    return { type: "halo", id: best.id };
  }
  return { type: "none" };
}

function bodyAt(sx, sy) {
  const world = toWorld(sx, sy);
  let best = null;
  let score = Infinity;
  const tolerance = 4 / cam.k;
  for (const body of bodies.values()) {
    const d = Math.hypot(world.x - body.x, world.y - body.y);
    if (d <= body.r + tolerance) {
      const s = d / body.r + body.r * 0.001;
      if (s < score) {
        score = s;
        best = body;
      }
    }
  }
  return best;
}

function edgeAt(sx, sy) {
  const world = toWorld(sx, sy);
  const tolerance = 6 / cam.k;
  let best = null;
  let bestD = tolerance;
  for (const edge of edges) {
    if (!edge.g || edge.glow < 0.1) {
      continue;
    }
    for (let i = 0; i <= 16; i += 1) {
      const at = quad(edge.g, i / 16);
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
  const id = target.type === "body" ? target.body.id : "";
  const edge = target.type === "edge" ? target.edge : null;
  canvas.classList.toggle("over", target.type === "body" || target.type === "tab" || target.type === "edge");
  if (id !== hovered || edge !== hoveredEdge) {
    hovered = id;
    hoveredEdge = edge;
    refreshFocus();
  }
  if (target.type === "body") {
    const item = tree.get(target.body.treeId);
    const lines = [];
    if (target.body.kind === "core") {
      lines.push("Code at the top level of this module");
    } else {
      lines.push([item.kind, item.path].filter(Boolean).join(" in "));
      if (item.children.length > 0) {
        lines.push(`${item.size - (item.symbol ? 1 : 0)} symbols inside. Double-click to open.`);
      }
    }
    const hit = bodyHits.get(target.body.id);
    if (hit && waveHop() >= hit.hop) {
      lines.push(hit.cls === "changed" ? "Changed" : `${hit.cls} impact, ${hit.hop} ${hit.hop === 1 ? "step" : "steps"} from the change`);
    }
    showTooltip(target.body.kind === "core" ? `${item.name}, top level` : item.name, lines, sx, sy);
  } else if (target.type === "edge") {
    const e = target.edge;
    const verb = VERB[e.kind];
    showTooltip(`${nameOf(bodies.get(e.a).treeId)} ${verb} ${nameOf(bodies.get(e.b).treeId)}`, [
      `${e.count} recorded ${e.count === 1 ? "edge" : "edges"}${e.resolved < e.count ? `, ${e.count - e.resolved} candidate` : ""}. Click for evidence.`,
    ], sx, sy);
  } else if (target.type === "tab") {
    showTooltip(tree.get(target.id).name, ["Click to close this group."], sx, sy);
  } else {
    tooltip.hidden = true;
  }
}

function click(sx, sy) {
  const target = targetAt(sx, sy);
  const key = target.type === "body" ? target.body.id : target.type === "edge" ? target.edge.key : `${target.type}:${target.id ?? ""}`;
  const t = now();
  const double = lastClick && lastClick.key === key && t - lastClick.t < 0.34;
  lastClick = double ? null : { key, t };
  if (double) {
    if (target.type === "body") {
      const body = target.body;
      if (body.kind === "core") {
        collapse(body.treeId);
      } else if (canExpand(body.treeId)) {
        expand(body.treeId);
      } else {
        cam.follow = body.id;
        cam.followUntil = now() + 1;
        cam.tk = Math.min(2.4, Math.max(cam.tk * 1.5, 20 / body.r));
      }
    } else if (target.type === "halo") {
      collapse(target.id);
    } else if (target.type === "none") {
      fitAll();
    }
    return;
  }
  if (target.type === "body") {
    select(target.id);
  } else if (target.type === "tab") {
    if (target.closer) {
      collapse(target.id);
    } else {
      select(target.id);
    }
  } else if (target.type === "halo") {
    select(target.id);
  } else if (target.type === "edge") {
    showEdge(target.edge);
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
  const body = target.body;
  if (target.type === "body" && body.kind !== "core" && canExpand(id)) {
    add("Open", () => expand(id));
  }
  if (target.type !== "body" || body.kind === "core") {
    add("Close", () => collapse(id));
  }
  add("Simulate a change here", () => {
    select(id);
    simulate(id);
  });
  if (target.type === "body" && (edgesByBody.get(body.id) ?? []).length > 0) {
    add("Open its neighbors", () => openNeighbors(id));
  }
  const parent = tree.get(id).parent;
  if (target.type === "body" && parent && expanded.has(parent)) {
    add(`Close ${tree.get(parent).name}`, () => collapse(parent));
  }
  if (target.type === "body") {
    add(body.pinned ? "Unpin" : "Pin in place", () => {
      body.pinned = !body.pinned;
      heat = Math.max(heat, 0.3);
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
      cam.fit = { until: now() + 1.2, ids: new Set(focusBodies), zoomIn: true };
    }
  }, 350);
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
  } else {
    rows.push(["Folder", item.path]);
  }
  if (item.children.length > 0) {
    rows.push(["Inside", `${item.size - (node ? 1 : 0)} symbols`]);
  }
  fillFields(rows);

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

  const sourceNote = $("#source-note");
  sourceNote.hidden = !node;
  if (node) {
    sourceNote.textContent = node.path
      ? `Source text is not in this graph file. It was recorded in ${node.path}${lineSpan(node) ? ` at lines ${lineSpan(node)}` : ""}.`
      : "This graph file has no file path for this symbol.";
  }
  $("#neighborhood").hidden = false;
  fillRelations(id);
  fillImpact();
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

function showEdge(edge) {
  pickedEdge = edge;
  selected = "";
  refreshFocus();
  inspector.hidden = false;
  $("#crumbs").replaceChildren();
  const from = nameOf(bodies.get(edge.a).treeId);
  const to = nameOf(bodies.get(edge.b).treeId);
  $("#detail-title").textContent = `${from} ${VERB[edge.kind]} ${to}`;
  const kind = $("#detail-kind");
  kind.replaceChildren();
  const stroke = document.createElement("i");
  stroke.className = "stroke";
  stroke.style.borderColor = COLOR[edge.kind];
  if (edge.resolved === 0) {
    stroke.style.borderTopStyle = "dashed";
  }
  kind.append(stroke, `${edge.kind}, ${edge.count} recorded ${edge.count === 1 ? "edge" : "edges"}`);
  fillFields([
    ["Resolved", String(edge.resolved)],
    ["Candidate", String(edge.count - edge.resolved)],
  ]);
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
  $("#neighborhood").hidden = true;
  const box = $("#relations");
  box.replaceChildren();
  const head = document.createElement("h3");
  head.textContent = "Evidence";
  const list = document.createElement("ul");
  list.className = "evidence";
  for (const link of edge.links.slice(0, 40)) {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.style.cssText = "all:unset;cursor:pointer;display:block";
    button.textContent = `${nameOf(link.source)} ${VERB[link.kind]} ${nameOf(link.target)}${link.state === "candidate" ? " (candidate)" : ""}`;
    button.addEventListener("click", () => focusOn(link.source));
    const where = document.createElement("span");
    where.textContent = ` ${link.evidence.path}${link.evidence.line !== null ? `:${link.evidence.line}` : ""}${link.evidence.method ? `, ${link.evidence.method}` : ""}`;
    li.append(button, where);
    list.append(li);
  }
  if (edge.links.length > 40) {
    const li = document.createElement("li");
    li.textContent = `${edge.links.length - 40} more`;
    list.append(li);
  }
  box.append(head, list);
  fillImpact();
}

function showImpactOnly() {
  inspector.hidden = false;
  $("#crumbs").replaceChildren();
  $("#detail-title").textContent = impact.recorded ? "Recorded impact" : `Impact of ${nameOf(impact.origin)}`;
  $("#detail-kind").replaceChildren();
  fillFields([]);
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
    dot.style.background = COLOR[hit.cls];
    const name = document.createElement("span");
    name.className = "name";
    name.textContent = nameOf(id);
    const small = document.createElement("small");
    small.textContent = `${hit.hop} ${hit.hop === 1 ? "step" : "steps"}`;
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
  const text = query.trim().toLowerCase();
  if (!tree || text === "") {
    matches.hidden = true;
    return;
  }
  for (const item of tree.values()) {
    if (item.id === "") {
      continue;
    }
    const name = item.name.toLowerCase();
    const qualified = (item.symbol && item.symbol.qualified_name.toLowerCase()) || item.path.toLowerCase();
    let score = -1;
    if (name === text) {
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
  searchHits.sort((a, b) => a.score - b.score || a.item.name.length - b.item.name.length || a.item.name.localeCompare(b.item.name));
  for (const hit of searchHits.slice(0, 12)) {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    const dot = document.createElement("i");
    dot.className = "dot";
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
    }
    button.addEventListener("click", () => pickHit(hit.id));
    li.append(button);
    matches.append(li);
  }
  if (searchHits.length === 0 || searchHits.length > 12) {
    const status = document.createElement("li");
    status.textContent = searchHits.length === 0 ? "No symbol has that name." : `12 of ${searchHits.length}. Keep typing to narrow.`;
    matches.append(status);
  }
  matches.hidden = false;
}

function moveSearch(step) {
  if (searchHits.length === 0) {
    return;
  }
  const buttons = matches.querySelectorAll("button");
  searchIndex = clamp(searchIndex + step, 0, buttons.length - 1);
  buttons.forEach((button, index) => button.classList.toggle("active", index === searchIndex));
  buttons[searchIndex]?.scrollIntoView({ block: "nearest" });
}

function pickHit(id) {
  matches.hidden = true;
  search.blur();
  focusOn(id);
}

/* ---------- Controls ---------- */

$("#filters").addEventListener("change", applyFilters);
$("#states").addEventListener("change", applyFilters);
$("#direction").addEventListener("change", (event) => {
  direction = event.target.value;
  refreshFocus();
});
$("#depth").addEventListener("change", (event) => {
  depth = Number(event.target.value);
  refreshFocus();
});
$("#toggle-lens").addEventListener("click", () => {
  const phone = window.matchMedia("(max-width: 900px)").matches;
  const open = phone ? document.body.classList.toggle("lens-open") : !document.body.classList.toggle("lens-closed");
  $("#toggle-lens").setAttribute("aria-pressed", String(open));
});
$("#close-inspector").addEventListener("click", () => {
  selected = "";
  pickedEdge = null;
  refreshFocus();
  hideInspector();
});
$("#zoom-in").addEventListener("click", () => zoomBy(1.3));
$("#zoom-out").addEventListener("click", () => zoomBy(1 / 1.3));
$("#fit").addEventListener("click", fitAll);
$("#entry").addEventListener("click", goToEntryPoints);
$("#expand-all").addEventListener("click", expandLevel);
$("#collapse-all").addEventListener("click", collapseAll);
$("#shake").addEventListener("click", () => {
  for (const body of bodies.values()) {
    body.pinned = false;
    body.vx += (Math.random() - 0.5) * 14;
    body.vy += (Math.random() - 0.5) * 14;
  }
  heat = 1;
});
$("#motion").addEventListener("click", toggleMotion);
$("#wave-replay").addEventListener("click", () => {
  if (impact) {
    startImpact({ origin: impact.origin, changed: impact.changed, hits: impact.hits, recorded: impact.recorded });
  }
});
$("#wave-open").addEventListener("click", openAffected);
$("#wave-clear").addEventListener("click", clearImpact);
document.addEventListener("click", (event) => {
  if (!menu.hidden && !menu.contains(event.target)) {
    menu.hidden = true;
  }
  if (!matches.hidden && !event.target.closest(".search")) {
    matches.hidden = true;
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
    if (selected || pickedEdge) {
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
  if (key === "/") {
    event.preventDefault();
    search.focus();
  } else if (key === "f" || key === "F") {
    fitAll();
  } else if (key === "s" || key === "S") {
    goToEntryPoints();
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
  heat = Math.max(heat, 0.4);
  if (selected) {
    showDetail(selected);
  } else if (pickedEdge) {
    showEdge(pickedEdge);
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

function ripple(x, y, color, from, to, dur) {
  if (!motionOn) {
    return;
  }
  effects.push({ x, y, color, from, to, t0: now(), dur, width: 1.8 });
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
