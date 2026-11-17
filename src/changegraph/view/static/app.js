/* Draw version 1 of the graph JSON.
   CONTAINS becomes nesting. Selecting a symbol draws the CALLS, IMPORTS,
   and INHERITS edges in its neighborhood. Search finds a name. The legend
   checkboxes hide an edge kind or a state. The side panel shows the fields
   already stored on that symbol or edge. */
const KINDS = ["module", "class", "function", "method"];
const LINK_KINDS = ["CALLS", "IMPORTS", "INHERITS"];
const MARKS = ["changed", "direct", "transitive", "uncertain"];
const note = document.querySelector("#note");
const rail = document.querySelector("#rail");
const stage = document.querySelector("#stage");
const sheet = document.querySelector("#sheet");
const sheetText = document.querySelector("#sheet-text");
const sheetHint = document.querySelector("#sheet-hint");
const requestEl = document.querySelector("#request");
const FACE = '"Familjen Grotesk", sans-serif';
const search = document.querySelector("#search");
const matches = document.querySelector("#matches");
const detailTitle = document.querySelector("#detail-title");
const detailFields = document.querySelector("#detail-fields");
const containsEl = document.querySelector("#contains");
const impactEl = document.querySelector("#impact");
const tooltip = document.querySelector("#tooltip");
const menu = document.querySelector("#menu");
const minimap = document.querySelector("#minimap");
const focusKindEl = document.querySelector("#focus-kind");
const clearFocus = document.querySelector("#clear-focus");
let generation = 0;
let cy = null;
let links = [];
let symbols = new Map();
let parents = new Map();
let outIndex = new Map();
let inIndex = new Map();
let fileLabel = "";
let chosenId = "";
let pickedLink = "";
let searchHits = [];
let searchIndex = -1;
let direction = "out";
let depth = 1;
let focusKind = "";
let impactOn = false;
let layoutName = "cose";
let level = "repository";
let scopeId = "";
let trail = [];
let past = [];
let future = [];
let restoring = false;
let overviewReady = false;
let childIndex = new Map();
let minimapBB = null;
let mapFrame = 0;
let searchTimer = 0;

window.addEventListener("resize", () => {
  if (cy === null) {
    return;
  }
  cy.resize();
  if (chosenId === "") {
    cy.fit(undefined, 48);
  } else {
    const node = cy.getElementById(chosenId);
    if (node.nonempty()) {
      showLinks(node, true);
      return;
    }
  }
  scheduleMap();
});

document.querySelector("#file").addEventListener("change", (event) => {
  const file = event.target.files && event.target.files[0];
  event.target.value = "";
  if (!file) {
    return;
  }
  generation += 1;
  const ticket = generation;
  const reader = new FileReader();
  reader.onload = () => {
    if (ticket !== generation) {
      return;
    }
    try {
      draw(JSON.parse(String(reader.result)), file.name, ticket);
    } catch {
      showMessage("This file is not graph JSON.", true);
    }
  };
  reader.readAsText(file);
});

document.querySelector("#open-graph").addEventListener("click", () => {
  document.querySelector("#file").click();
});

search.addEventListener("input", () => {
  window.clearTimeout(searchTimer);
  searchTimer = window.setTimeout(() => applySearch(search.value), 120);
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
  }
  if (event.key === "Enter") {
    window.clearTimeout(searchTimer);
    applySearch(search.value);
    if (searchHits.length > 0) {
      event.preventDefault();
      const hit = searchHits[Math.max(searchIndex, 0)];
      selectSymbol(hit.id);
    }
  }
  if (event.key === "Escape") {
    search.value = "";
    applySearch("");
  }
});

document.querySelector("#filters").addEventListener("change", refreshChosen);
document.querySelector("#nodes").addEventListener("change", () => {
  applyNodeFilter();
  refreshChosen();
});
document.querySelector("#direction").addEventListener("change", (event) => {
  direction = event.target.value;
  focusKind = "";
  showFocus();
  refreshChosen();
});
document.querySelector("#depth").addEventListener("change", (event) => {
  depth = Number(event.target.value);
  refreshChosen();
});
clearFocus.addEventListener("click", () => {
  focusKind = "";
  showFocus();
  refreshChosen();
});
document.querySelector("#impact-toggle").addEventListener("click", () => {
  impactOn = !impactOn;
  document.querySelector("#impact-toggle").setAttribute("aria-pressed", String(impactOn));
  paintMarks();
  if (chosenId === "") {
    applyImpact();
  }
});
document.querySelector("#toggle-explorer").addEventListener("click", () => {
  const phone = window.matchMedia("(max-width: 800px)").matches;
  const open = phone
    ? document.body.classList.toggle("explorer-open")
    : !document.body.classList.toggle("explorer-closed");
  document.querySelector("#toggle-explorer").setAttribute("aria-pressed", String(open));
  resizeGraph();
});
document.querySelector("#toggle-inspector").addEventListener("click", () => {
  const narrow = window.matchMedia("(max-width: 1100px)").matches;
  const open = narrow
    ? document.body.classList.toggle("inspector-open")
    : !document.body.classList.toggle("inspector-closed");
  document.querySelector("#toggle-inspector").setAttribute("aria-pressed", String(open));
  resizeGraph();
});
document.querySelector("#zoom-in").addEventListener("click", () => zoomBy(1.2));
document.querySelector("#zoom-out").addEventListener("click", () => zoomBy(1 / 1.2));
document.querySelector("#fit").addEventListener("click", () => {
  if (cy) {
    cy.fit(undefined, 48);
    scheduleMap();
  }
});
document.querySelector("#center").addEventListener("click", centerSelection);
document.querySelector("#reset-layout").addEventListener("click", () => runLayout("nested"));
document.querySelector("#layout").addEventListener("change", (event) => runLayout(event.target.value));
document.querySelector("#toggle-map").addEventListener("click", () => {
  const show = minimap.hidden;
  minimap.hidden = !show;
  document.querySelector("#toggle-map").setAttribute("aria-pressed", String(show));
  scheduleMap();
});
document.querySelector("#fullscreen").addEventListener("click", () => {
  const wrap = document.querySelector("#canvas-wrap");
  if (document.fullscreenElement) {
    document.exitFullscreen();
  } else {
    wrap.requestFullscreen();
  }
});
document.querySelector("#show-hidden").addEventListener("click", () => {
  if (cy === null) {
    return;
  }
  cy.nodes().removeClass("user-hidden");
  updateHidden();
  scheduleMap();
});
minimap.addEventListener("click", (event) => {
  if (cy === null || minimapBB === null) {
    return;
  }
  const rect = minimap.getBoundingClientRect();
  const x = (event.clientX - rect.left) / rect.width;
  const y = (event.clientY - rect.top) / rect.height;
  const gx = minimapBB.x1 + x * minimapBB.w;
  const gy = minimapBB.y1 + y * minimapBB.h;
  const z = cy.zoom();
  cy.pan({ x: cy.width() / 2 - gx * z, y: cy.height() / 2 - gy * z });
});
stage.addEventListener("contextmenu", (event) => event.preventDefault());
document.addEventListener("click", (event) => {
  if (!menu.hidden && !menu.contains(event.target)) {
    menu.hidden = true;
  }
});
document.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    search.focus();
    return;
  }
  if (event.key === "Escape") {
    menu.hidden = true;
    tooltip.hidden = true;
    if (document.activeElement === search) {
      return;
    }
    clearSelection();
    return;
  }
  if (event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement) {
    return;
  }
  if (event.key === "f" || event.key === "F") {
    if (cy) {
      cy.fit(undefined, 48);
    }
  }
  if (event.key === "+" || event.key === "=") {
    zoomBy(1.2);
  }
  if (event.key === "-" || event.key === "_") {
    zoomBy(1 / 1.2);
  }
});

fetch("/graph.json")
  .then(async (response) => {
    if (generation !== 0 || !response.ok) {
      return;
    }
    try {
      draw(await response.json(), "graph.json", 0);
    } catch {
      if (generation === 0) {
        showMessage("This file is not graph JSON.", true);
      }
    }
  })
  .catch(() => {});

function showMessage(text, failed) {
  if (cy !== null) {
    cy.destroy();
    cy = null;
    window.cy = null;
  }
  stage.replaceChildren();
  links = [];
  symbols = new Map();
  parents = new Map();
  childIndex = new Map();
  outIndex = new Map();
  inIndex = new Map();
  past = [];
  future = [];
  overviewReady = false;
  level = "repository";
  scopeId = "";
  chosenId = "";
  pickedLink = "";
  search.value = "";
  search.disabled = true;
  searchHits = [];
  matches.hidden = true;
  matches.replaceChildren();
  clearDetail();
  document.querySelector("#tree").replaceChildren();
  setGraphControls(false);
  note.textContent = text;
  note.classList.toggle("failed", failed);
  sheet.hidden = false;
  sheetText.textContent = text;
  sheet.classList.toggle("failed", failed);
  sheetHint.hidden = failed;
  document.querySelector("#open-graph").hidden = failed;
  showRequest(null);
  rail.hidden = true;
  impactEl.hidden = true;
  document.querySelector("#impact-toggle").hidden = true;
  minimap.hidden = true;
  document.body.classList.remove("ready");
}

function draw(payload, fileName, ticket) {
  if (ticket !== generation) {
    return;
  }
  const graph = readGraph(payload);
  if (typeof graph === "string") {
    showMessage(graph, true);
    return;
  }
  parents = parentsOf(graph.nodes, graph.edges);
  symbols = new Map(graph.nodes.map((node) => [node.id, node]));
  links = dependencyLinks(graph.nodes, graph.edges);
  indexLinks();
  fileLabel = fileName;
  chosenId = "";
  pickedLink = "";
  focusKind = "";
  direction = "out";
  depth = 1;
  document.querySelector("#direction").value = "out";
  document.querySelector("#depth").value = "1";
  showFocus();
  search.value = "";
  search.disabled = false;
  searchHits = [];
  matches.hidden = true;
  matches.replaceChildren();
  const elements = ordered(graph.nodes, parents).map((node) => {
    const data = {
      id: node.id,
      label: nodeLabel(node),
      kind: node.kind,
    };
    if (node.mark) {
      data.mark = node.mark;
    }
    return { data, classes: node.kind === "module" ? "" : "out-of-view" };
  });
  if (cy !== null) {
    cy.destroy();
  }
  document.body.classList.add("ready");
  rail.hidden = false;
  void document.querySelector("#workspace").offsetWidth;
  cy = cytoscape({
    container: stage,
    elements,
    wheelSensitivity: 0.2,
    boxSelectionEnabled: true,
    style: graphStyle(),
  });
  window.cy = cy;
  bindGraph();
  indexChildren();
  enterOverview(false);
  const tally = { module: 0, class: 0, function: 0, method: 0 };
  let marked = 0;
  for (const node of graph.nodes) {
    tally[node.kind] += 1;
    if (node.mark) {
      marked += 1;
    }
  }
  const total = graph.nodes.length;
  document.querySelector("#count-total").textContent = total === 1 ? "1 symbol" : `${total} symbols`;
  const nouns = { module: "modules", class: "classes", function: "functions", method: "methods" };
  for (const kind of KINDS) {
    const count = tally[kind];
    document.querySelector(`#count-${kind}`).textContent = `${count} ${count === 1 ? kind : nouns[kind]}`;
  }
  const relationships = links.length;
  document.querySelector("#count-links").textContent =
    relationships === 1 ? "1 relationship" : `${relationships} relationships`;
  buildTree();
  fillImpact();
  document.querySelector("#impact-toggle").hidden = marked === 0;
  clearDetail();
  note.textContent = fileName;
  note.classList.remove("failed");
  sheet.hidden = true;
  document.body.classList.add("ready");
  showRequest(graph.request);
  rail.hidden = false;
  setGraphControls(true);
  minimap.hidden = false;
  scheduleMap();
}

function graphStyle() {
  return [
    {
      selector: "node",
      style: {
        label: "data(label)",
        "font-family": FACE,
        "font-size": 13,
        "text-wrap": "wrap",
        "text-max-width": 140,
        "text-valign": "center",
        "text-halign": "center",
        color: "#e7eef2",
        "background-color": "#1e2631",
        "border-width": 1.5,
        "border-color": "#93a6b4",
        shape: "round-rectangle",
      },
    },
    {
      selector: "node.childless",
      style: { width: "label", height: 52, padding: "8px" },
    },
    { selector: "node.childless[mark]", style: { height: 48 } },
    {
      selector: "node:parent",
      style: {
        padding: "48px",
        "text-valign": "top",
        "text-margin-y": 26,
        "background-opacity": 0.45,
      },
    },
    { selector: "node:parent[mark]", style: { "text-margin-y": 22 } },
    { selector: 'node[kind = "module"]', style: { "background-color": "#2a2140", "border-color": "#c4b5fd", color: "#f3eefe" } },
    { selector: 'node[kind = "class"]', style: { "background-color": "#12302e", "border-color": "#5eead4", color: "#e7fffb" } },
    { selector: 'node[kind = "function"]', style: { "background-color": "#14291c", "border-color": "#86efac", color: "#edfff3" } },
    { selector: 'node[kind = "method"]', style: { "background-color": "#2a2412", "border-color": "#fbbf24", color: "#fff6dc" } },
    { selector: "node.on-path", style: { "border-color": "#7eb6ff", "border-width": 2 } },
    { selector: "node.chosen", style: { "border-width": 3, "border-color": "#f4f7f8" } },
    { selector: "node.hit", style: { "border-width": 3, "border-color": "#7eb6ff" } },
    { selector: "node.pinned", style: { "border-style": "double", "border-width": 4 } },
    { selector: "node.marked", style: { "overlay-opacity": 0.18, "overlay-color": "#e7eef2", "overlay-padding": 4 } },
    { selector: "node.quiet, node.dim, node.impact-quiet", style: { opacity: 0.28 } },
    { selector: "node.near", style: { opacity: 1 } },
    { selector: "node.concealed, node.user-hidden, node.out-of-view", style: { display: "none" } },
    {
      selector: 'node[kind = "ghost"]',
      style: {
        "background-color": "#181e27",
        "border-style": "dashed",
        "border-color": "#93a6b4",
        color: "#c5d4de",
        width: "label",
        height: 32,
        padding: "8px",
      },
    },
    {
      selector: "edge",
      style: {
        width: 1.6,
        "curve-style": "unbundled-bezier",
        "control-point-distances": "data(bend)",
        "control-point-weights": 0.5,
        "target-arrow-shape": "triangle",
        "arrow-scale": 0.8,
        "line-color": "#7eb6ff",
        "target-arrow-color": "#7eb6ff",
        label: "data(caption)",
        "font-family": FACE,
        "font-size": 10,
        color: "#d5e2ea",
        "text-background-color": "#10141a",
        "text-background-opacity": 1,
        "text-background-padding": "2px",
      },
    },
    { selector: 'edge[kind = "IMPORTS"]', style: { "line-color": "#e2b15a", "target-arrow-color": "#e2b15a" } },
    { selector: 'edge[kind = "INHERITS"]', style: { "line-color": "#f0a3c2", "target-arrow-color": "#f0a3c2" } },
    { selector: 'edge[state = "candidate"]', style: { "line-style": "dashed", "line-dash-pattern": [6, 4] } },
    { selector: 'edge[state = "unresolved"]', style: { "line-style": "dotted", "line-dash-pattern": [1, 4] } },
    { selector: "edge.picked", style: { width: 3.5 } },
  ];
}

function bindGraph() {
  cy.on("tap", "node", (event) => {
    menu.hidden = true;
    const node = event.target;
    if (node.data("kind") === "ghost") {
      showEdgeDetail(node.data("linkId"));
      return;
    }
    if (node.data("kind") === "module" && level === "repository") {
      focusModule(node.id());
      return;
    }
    exploreSymbol(node.id(), true);
    openInspector();
  });
  cy.on("dbltap", "node", (event) => {
    const node = event.target;
    if (node.data("kind") === "ghost") {
      return;
    }
    if (node.data("kind") === "module") {
      openModule(node.id(), true);
      return;
    }
    direction = "both";
    depth = 1;
    focusKind = "";
    document.querySelector("#direction").value = "both";
    document.querySelector("#depth").value = "1";
    showFocus();
    exploreSymbol(node.id(), true);
  });
  cy.on("tap", "edge", (event) => {
    const linkId = event.target.data("linkId");
    if (linkId) {
      showEdgeDetail(linkId);
    } else {
      showRollup(event.target);
    }
  });
  cy.on("tap", (event) => {
    if (event.target === cy) {
      clearSelection();
    }
  });
  cy.on("cxttap", "node", (event) => {
    const node = event.target;
    if (node.data("kind") === "ghost") {
      showEdgeDetail(node.data("linkId"));
      return;
    }
    openMenu(node, event.originalEvent);
  });
  cy.on("mouseover", "node", (event) => showTooltip(event.target));
  cy.on("mouseout", "node", () => {
    tooltip.hidden = true;
  });
  cy.on("pan zoom drag", scheduleMap);
  cy.on("select", "node", () => {
    const count = cy.nodes(":selected").filter((node) => node.data("kind") !== "ghost").length;
    if (count > 1) {
      note.textContent = `${count} symbols selected`;
    }
  });
}

function showLinks(node, keepPick, skipFit) {
  const keep = keepPick ? pickedLink : "";
  clearLinks();
  node.addClass("chosen");
  chosenId = node.id();
  reveal(node.id());
  const mine = collect(node.id());
  drawEdges(mine);
  highlightNeighborhood(node, mine);
  const kept = keep !== "" && mine.some((link) => link.id === keep);
  if (kept) {
    markLink(keep);
  } else {
    pickedLink = "";
    showNodeDetail(node.id());
  }
  fillEdgeList(mine);
  markTree(node.id());
  const symbol = symbols.get(node.id());
  const title = symbol ? displayName(symbol) : node.id();
  let summary = mine.length === 1 ? "1 relationship" : `${mine.length} relationships`;
  if (mine.length === 0) {
    summary = "no relationships in this neighborhood";
  }
  note.textContent = `${title}: ${summary}`;
  revealOutside(node);
  if (skipFit) {
    scheduleMap();
    return;
  }
  if (mine.length > 0) {
    let shown = node.union(cy.nodes('[kind = "ghost"]'));
    cy.edges().forEach((edge) => {
      shown = shown.union(edge.source()).union(edge.target());
      shown = shown.union(edge.source().ancestors()).union(edge.target().ancestors());
    });
    cy.fit(shown, 56);
  } else {
    cy.fit(node.union(node.ancestors()), 72);
  }
  scheduleMap();
}

function collect(rootId) {
  const seen = new Set([rootId]);
  let frontier = [rootId];
  const chosen = [];
  const used = new Set();
  for (let level = 0; level < depth; level += 1) {
    const next = [];
    for (const id of frontier) {
      const pool = [];
      if (direction === "out" || direction === "both") {
        pool.push(...(outIndex.get(id) ?? []));
      }
      if (direction === "in" || direction === "both") {
        pool.push(...(inIndex.get(id) ?? []));
      }
      for (const link of pool) {
        if (used.has(link.id) || !accepts(link)) {
          continue;
        }
        if (focusKind && link.kind !== focusKind) {
          continue;
        }
        used.add(link.id);
        chosen.push(link);
        const other = link.source === id ? link.target : link.source;
        if (other && !seen.has(other)) {
          seen.add(other);
          next.push(other);
        }
      }
    }
    frontier = next;
  }
  return chosen;
}

function drawEdges(mine) {
  const groups = new Map();
  for (const link of mine) {
    const bucket = groups.get(link.source) ?? [];
    bucket.push(link);
    groups.set(link.source, bucket);
  }
  cy.batch(() => {
    for (const bucket of groups.values()) {
      bucket.forEach((link, index) => {
        const bend = (index - (bucket.length - 1) / 2) * 50;
        let target = link.target;
        if (link.state === "unresolved") {
          const source = cy.getElementById(link.source);
          if (source.empty()) {
            return;
          }
          target = addGhost(link, source.boundingBox(), bend);
        }
        if (!target || cy.getElementById(target).empty()) {
          return;
        }
        cy.add({
          data: {
            id: `link-${link.id}`,
            linkId: link.id,
            source: link.source,
            target,
            kind: link.kind,
            state: link.state,
            caption: link.kind,
            bend,
          },
        });
      });
    }
  });
}

function addGhost(link, box, bend) {
  const ghost = `ghost-${link.id}`;
  cy.add({
    data: {
      id: ghost,
      linkId: link.id,
      label: link.detail || "(unresolved)",
      kind: "ghost",
    },
  });
  cy.getElementById(ghost).position({
    x: box.x2 + 110,
    y: (box.y1 + box.y2) / 2 + bend,
  });
  return ghost;
}

function highlightNeighborhood(node, mine) {
  cy.nodes().removeClass("near quiet impact-quiet");
  const near = new Set([node.id()]);
  for (const link of mine) {
    near.add(link.source);
    if (link.target) {
      near.add(link.target);
    }
  }
  const keep = new Set(near);
  for (const id of near) {
    let parent = parents.get(id);
    while (parent) {
      keep.add(parent);
      parent = parents.get(parent);
    }
  }
  cy.nodes().forEach((item) => {
    if (item.data("kind") === "ghost") {
      return;
    }
    if (keep.has(item.id())) {
      item.addClass("near");
    } else {
      item.addClass("quiet");
    }
  });
}

function clearSelection() {
  clearLinks();
  chosenId = "";
  pickedLink = "";
  clearDetail();
  markTree("");
  if (cy) {
    cy.nodes().removeClass("quiet near impact-quiet");
    applyImpact();
  }
  note.textContent = fileLabel;
  updateHistoryButtons();
  scheduleMap();
}

function runLayout(name) {
  if (cy === null) {
    return;
  }
  layoutName = name;
  document.querySelector("#layout").value = name;
  const keep = chosenId;
  clearLinks();
  const nodes = cy.nodes().filter((node) => node.data("kind") !== "ghost" && !node.locked() && node.visible());
  try {
    if (name === "nested") {
      layoutNested();
    } else if (name === "cose") {
      nodes.layout({
        name: "cose",
        animate: false,
        padding: 40,
        fit: true,
        randomize: false,
        nodeDimensionsIncludeLabels: true,
        idealEdgeLength: 90,
        nodeRepulsion: 8000,
      }).run();
    } else if (name === "breadthfirst") {
      nodes.layout({
        name: "breadthfirst",
        directed: true,
        padding: 40,
        spacingFactor: 1.2,
        fit: true,
        animate: false,
      }).run();
    } else if (name === "circle") {
      nodes.layout({ name: "circle", padding: 40, fit: true, animate: false, avoidOverlap: true }).run();
    }
  } catch {
    note.textContent = "This layout could not be applied.";
    if (name !== "nested") {
      runLayout("nested");
      return;
    }
  }
  if (keep) {
    const node = cy.getElementById(keep);
    if (node.nonempty()) {
      showLinks(node, true);
      return;
    }
  }
  applyImpact();
  scheduleMap();
}

function layoutNested() {
  const kidsOf = new Map();
  for (const symbol of symbols.values()) {
    const parent = parents.get(symbol.id) ?? "";
    const list = kidsOf.get(parent) ?? [];
    list.push(symbol.id);
    kidsOf.set(parent, list);
  }
  for (const list of kidsOf.values()) {
    list.sort((a, b) => {
      const left = symbols.get(a);
      const right = symbols.get(b);
      return (left.start_line ?? 0) - (right.start_line ?? 0) || left.name.localeCompare(right.name);
    });
  }
  const place = (parentId) => {
    const ids = kidsOf.get(parentId) ?? [];
    for (const id of ids) {
      place(id);
    }
    let x = 0;
    let y = 0;
    let rowHeight = 0;
    const limit = parentId === "" ? 920 : 520;
    for (const id of ids) {
      const node = cy.getElementById(id);
      if (node.empty() || !node.visible() || node.locked()) {
        continue;
      }
      const box = node.boundingBox();
      if (x > 0 && x + box.w > limit) {
        x = 0;
        y += rowHeight + 40;
        rowHeight = 0;
      }
      node.union(node.descendants()).shift({ x: x - box.x1, y: y - box.y1 });
      const placed = node.boundingBox();
      x = placed.x2 + 40;
      rowHeight = Math.max(rowHeight, placed.h);
    }
  };
  place("");
  cy.fit(undefined, 56);
}

function clearLinks() {
  if (cy === null) {
    return;
  }
  cy.batch(() => {
    cy.nodes('[kind = "ghost"]').remove();
    cy.edges().remove();
    cy.nodes().removeClass("chosen near quiet");
  });
}

function selectSymbol(id) {
  matches.hidden = true;
  const symbol = symbols.get(id);
  if (symbol && symbol.kind === "module") {
    openModule(id, true);
    return;
  }
  exploreSymbol(id, true);
}


function indexChildren() {
  childIndex = new Map();
  for (const [child, parent] of parents) {
    const list = childIndex.get(parent) ?? [];
    list.push(child);
    childIndex.set(parent, list);
  }
}

function descendantIds(id) {
  const out = [];
  const walk = (current) => {
    for (const child of childIndex.get(current) ?? []) {
      out.push(child);
      walk(child);
    }
  };
  walk(id);
  return out;
}

function moduleOf(id) {
  let cursor = id;
  const seen = new Set();
  while (cursor && !seen.has(cursor)) {
    seen.add(cursor);
    const node = symbols.get(cursor);
    if (node && node.kind === "module") {
      return cursor;
    }
    cursor = parents.get(cursor);
  }
  return "";
}

function roleSentence(node) {
  const where = node.path ? ` Recorded in ${node.path}` : "";
  const lines = lineSpan(node);
  const at = lines ? ` at lines ${lines}` : "";
  if (node.kind === "module") {
    return `Module ${node.name}. It contains ${descendantIds(node.id).length} recorded symbols.${where}.`;
  }
  const mod = moduleOf(node.id);
  const parentName = mod && mod !== node.id ? ` in module ${symbols.get(mod).name}` : "";
  return `${node.kind} ${displayName(node)}${parentName}.${where}${at}.`;
}

function mappedNodes() {
  return cy.nodes().filter((node) => !node.hasClass("out-of-view") && !node.hasClass("concealed") && !node.hasClass("user-hidden"));
}

function snapshot() {
  const positions = {};
  mappedNodes().forEach((node) => {
    positions[node.id()] = { ...node.position() };
  });
  return {
    level,
    scopeId,
    chosenId,
    hidden: cy.nodes(".out-of-view").map((node) => node.id()),
    positions,
    trail: trail.map((crumb) => ({ ...crumb })),
    place: document.querySelector("#place").textContent,
  };
}

function pushHistory() {
  if (restoring || cy === null) {
    return;
  }
  past.push(snapshot());
  if (past.length > 40) {
    past.shift();
  }
  future = [];
  updateHistoryButtons();
}

function applySnap(snap) {
  restoring = true;
  level = snap.level;
  scopeId = snap.scopeId;
  cy.batch(() => {
    cy.nodes().forEach((node) => {
      if (node.data("kind") === "ghost") {
        return;
      }
      node.toggleClass("out-of-view", snap.hidden.includes(node.id()));
    });
  });
  clearLinks();
  if (level === "repository") {
    drawModuleEdges();
  } else {
    drawScopeEdges();
  }
  for (const [id, pos] of Object.entries(snap.positions)) {
    const node = cy.getElementById(id);
    if (node.nonempty()) {
      node.position(pos);
    }
  }
  chosenId = snap.chosenId || "";
  if (chosenId && level === "symbol" && cy.getElementById(chosenId).nonempty()) {
    showLinks(cy.getElementById(chosenId), false, true);
  } else if (chosenId && cy.getElementById(chosenId).nonempty()) {
    cy.getElementById(chosenId).addClass("chosen");
    showNodeDetail(chosenId);
  } else {
    clearDetail();
  }
  if (snap.trail) {
    setTrail(snap.trail);
  } else {
    paintTrail();
  }
  if (snap.place) {
    setPlace(snap.place);
  }
  restoring = false;
  updateHistoryButtons();
  cy.fit(mappedNodes(), 64);
  scheduleMap();
}

function updateHistoryButtons() {
  document.querySelector("#back").disabled = past.length === 0;
  document.querySelector("#forward").disabled = future.length === 0;
  document.querySelector("#bookmark").disabled = chosenId === "";
}

function enterOverview(record) {
  if (cy === null) {
    return;
  }
  if (record) {
    pushHistory();
  }
  level = "repository";
  scopeId = "";
  chosenId = "";
  cy.nodes().removeClass("out-of-view");
  cy.nodes().forEach((node) => {
    if (node.data("kind") === "ghost") {
      return;
    }
    if (node.data("kind") !== "module") {
      node.addClass("out-of-view");
    }
  });
  clearLinks();
  const rollups = drawModuleEdges();
  const visible = mappedNodes();
  if (!overviewReady) {
    layoutModules();
    overviewReady = true;
  } else {
    cy.fit(visible, 64);
  }
  setTrail([{ id: "", label: "Repository" }]);
  const gap = rollups === 0 ? " No resolved edge connects two modules in this file." : "";
  setPlace(`Repository overview · ${visible.length} modules.${gap}`);
  note.textContent = fileLabel;
  clearDetail();
  updateHistoryButtons();
  scheduleMap();
}

function openModule(id, record, layout = true) {
  const symbol = symbols.get(id);
  if (!symbol || symbol.kind !== "module" || cy === null) {
    return;
  }
  if (record) {
    pushHistory();
  }
  level = "module";
  scopeId = id;
  const keep = new Set(descendantIds(id));
  keep.add(id);
  cy.batch(() => {
    cy.nodes().forEach((node) => {
      if (node.data("kind") === "ghost") {
        return;
      }
      node.toggleClass("out-of-view", !keep.has(node.id()));
    });
  });
  clearLinks();
  if (layout) {
    drawScopeEdges();
    const visible = mappedNodes().filter((node) => node.data("kind") !== "ghost");
    visible.layout({
      name: "cose",
      animate: false,
      fit: true,
      padding: 48,
      randomize: true,
      nodeDimensionsIncludeLabels: true,
      idealEdgeLength: 110,
      nodeRepulsion: 9000,
    }).run();
  }
  chosenId = id;
  cy.getElementById(id).addClass("chosen");
  showNodeDetail(id);
  markTree(id);
  setTrail([
    { id: "", label: "Repository" },
    { id, label: symbol.name },
  ]);
  setPlace(`Module · ${symbol.name}`);
  note.textContent = `${symbol.name}: ${keep.size - 1} symbols`;
  openInspector();
  updateHistoryButtons();
  scheduleMap();
}

function focusModule(id) {
  if (cy === null) {
    return;
  }
  const node = cy.getElementById(id);
  const symbol = symbols.get(id);
  if (node.empty() || !symbol) {
    return;
  }
  clearLinks();
  drawModuleEdges();
  node.addClass("chosen");
  chosenId = id;
  showNodeDetail(id);
  markTree(id);
  setTrail([
    { id: "", label: "Repository" },
    { id, label: symbol.name },
  ]);
  setPlace(`Module · ${symbol.name}`);
  openInspector();
  updateHistoryButtons();
  scheduleMap();
}

function exploreSymbol(id, record) {
  matches.hidden = true;
  if (cy === null) {
    return;
  }
  const symbol = symbols.get(id);
  if (!symbol) {
    return;
  }
  if (symbol.kind === "module") {
    focusModule(id);
    return;
  }
  const mod = moduleOf(id);
  if (mod && (level === "repository" || scopeId !== mod)) {
    openModule(mod, record, false);
    record = false;
  }
  if (record) {
    pushHistory();
  }
  level = "symbol";
  scopeId = mod;
  const node = cy.getElementById(id);
  if (node.empty()) {
    return;
  }
  node.removeClass("out-of-view");
  showLinks(node, false, true);
  const keep = new Set([id]);
  if (mod) {
    keep.add(mod);
  }
  cy.edges().forEach((edge) => {
    keep.add(edge.source().id());
    keep.add(edge.target().id());
  });
  cy.nodes().forEach((item) => {
    if (item.data("kind") === "ghost") {
      return;
    }
    item.toggleClass("out-of-view", !keep.has(item.id()));
  });
  const pos = node.position();
  cy.nodes().removeClass("dim hit");
  const around = mappedNodes().filter((item) => item.id() !== id);
  around.forEach((end, index) => {
    const angle = (index / Math.max(around.length, 1)) * Math.PI * 2 - Math.PI / 2;
    const ring = end.data("kind") === "module" ? 210 : 150 + (index % 3) * 36;
    end.position({
      x: pos.x + Math.cos(angle) * ring,
      y: pos.y + Math.sin(angle) * ring * 0.78,
    });
  });
  cy.fit(mappedNodes(), 88);
  const crumbs = [{ id: "", label: "Repository" }];
  if (mod) {
    crumbs.push({ id: mod, label: symbols.get(mod).name });
  }
  const middle = [];
  let cursor = parents.get(id);
  while (cursor && cursor !== mod) {
    const parent = symbols.get(cursor);
    if (parent) {
      middle.unshift({ id: cursor, label: parent.name });
    }
    cursor = parents.get(cursor);
  }
  crumbs.push(...middle, { id, label: displayName(symbol) });
  setTrail(crumbs);
  setPlace(`${symbol.kind} · ${displayName(symbol)}`);
  openInspector();
  updateHistoryButtons();
}

function revealOutside(anchor) {
  const extras = [];
  cy.edges().forEach((edge) => {
    for (const end of [edge.source(), edge.target()]) {
      if (end.data("kind") !== "ghost" && end.hasClass("out-of-view")) {
        extras.push(end);
      }
    }
  });
  const pos = anchor.position();
  extras.forEach((end, index) => {
    end.removeClass("out-of-view");
    const angle = (index / Math.max(extras.length, 1)) * Math.PI * 2;
    end.position({
      x: pos.x + Math.cos(angle) * 220,
      y: pos.y + Math.sin(angle) * 150,
    });
  });
}

function drawModuleEdges() {
  const counts = new Map();
  for (const link of links) {
    if ((link.kind !== "IMPORTS" && link.kind !== "CALLS") || !link.target || !accepts(link)) {
      continue;
    }
    const from = moduleOf(link.source);
    const to = moduleOf(link.target);
    if (!from || !to || from === to) {
      continue;
    }
    const key = `${from}\n${to}\n${link.kind}`;
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  let index = 0;
  cy.batch(() => {
    for (const [key, count] of counts) {
      const [from, to, kind] = key.split("\n");
      cy.add({
        data: {
          id: `roll-${index}`,
          source: from,
          target: to,
          kind,
          state: "resolved",
          caption: `${kind} ${count}`,
          count,
          bend: 0,
        },
      });
      index += 1;
    }
  });
  return index;
}

function layoutModules() {
  const groups = new Map();
  cy.nodes('[kind = "module"]').forEach((node) => {
    const symbol = symbols.get(node.id());
    const dir = packageOf(symbol && symbol.path ? symbol.path : "");
    const list = groups.get(dir) ?? [];
    list.push(node);
    groups.set(dir, list);
  });
  const product = [...groups.keys()].filter((dir) => dir !== "tests").sort();
  const order = [...product, ...groups.has("tests") ? ["tests"] : []];
  let x = 80;
  let rowY = 80;
  let rowHeight = 0;
  order.forEach((dir, index) => {
    if (dir === "tests") {
      x = 80;
      rowY += rowHeight + 120;
    } else if (index > 0 && index % 4 === 0) {
      x = 80;
      rowY += rowHeight + 80;
      rowHeight = 0;
    }
    const list = groups.get(dir).sort((a, b) => String(a.data("label")).localeCompare(String(b.data("label"))));
    list.forEach((node, item) => {
      node.position({ x, y: rowY + item * 64 });
    });
    rowHeight = Math.max(rowHeight, list.length * 64);
    x += 220;
  });
  const src = cy.nodes('[kind = "module"]').filter((node) => {
    const symbol = symbols.get(node.id());
    return symbol && symbol.path && symbol.path.startsWith("src/");
  });
  cy.fit(src.nonempty() ? src : mappedNodes(), 56);
  if (cy.zoom() > 1) {
    cy.zoom(1);
  }
}

function packageOf(path) {
  const parts = path.split("/").filter(Boolean);
  if (parts[0] === "tests") {
    return "tests";
  }
  if (parts[0] === "src" && parts.length >= 2) {
    return parts.length > 3 ? parts.slice(0, 3).join("/") : parts.slice(0, 2).join("/");
  }
  return parts.length > 1 ? parts.slice(0, -1).join("/") : path || "(no path)";
}

function drawScopeEdges() {
  const visible = new Set(mappedNodes().map((node) => node.id()));
  const mine = links.filter((link) => visible.has(link.source) && link.target && visible.has(link.target) && accepts(link));
  drawEdges(mine);
}

function showRollup(edge) {
  const from = symbols.get(edge.data("source"));
  const to = symbols.get(edge.data("target"));
  const kind = edge.data("kind");
  const count = edge.data("count");
  fillDetail(kind, [
    ["Recorded", `${count} ${kind} edges from ${from ? from.name : "?"} to ${to ? to.name : "?"}`],
    ["What this line is", "A summary of recorded edges between two modules. It is not one relationship."],
    ["From", from ? symbolLabel(from) : ""],
    ["To", to ? symbolLabel(to) : ""],
  ]);
  containsEl.replaceChildren();
  document.querySelector("#actions").replaceChildren();
  openInspector();
}

function setTrail(crumbs) {
  trail = crumbs;
  paintTrail();
}

function paintTrail() {
  const nav = document.querySelector("#trail");
  nav.replaceChildren();
  if (cy) {
    cy.nodes().removeClass("on-path");
  }
  trail.forEach((crumb, index) => {
    if (index > 0) {
      const slash = document.createElement("span");
      slash.textContent = "/";
      nav.append(slash);
    }
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = crumb.label;
    button.classList.toggle("current", index === trail.length - 1);
    button.addEventListener("click", () => goToCrumb(crumb.id));
    nav.append(button);
    if (crumb.id && cy) {
      const node = cy.getElementById(crumb.id);
      if (node.nonempty()) {
        node.addClass("on-path");
      }
    }
  });
}

function setPlace(text) {
  document.querySelector("#place").textContent = text;
}

function goToCrumb(id) {
  if (!id) {
    enterOverview(true);
    return;
  }
  const symbol = symbols.get(id);
  if (!symbol) {
    return;
  }
  if (symbol.kind === "module") {
    openModule(id, true);
  } else {
    exploreSymbol(id, true);
  }
}

function fillActions(node) {
  const box = document.querySelector("#actions");
  box.replaceChildren();
  const add = (label, run) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.addEventListener("click", run);
    box.append(button);
  };
  const mod = moduleOf(node.id);
  if (node.kind !== "module" && mod) {
    add("Open containing module", () => openModule(mod, true));
  }
  if (links.some((link) => link.kind === "CALLS" && link.source === node.id && link.target)) {
    add("Show callees", () => {
      direction = "out";
      focusKind = "CALLS";
      document.querySelector("#direction").value = "out";
      showFocus();
      exploreSymbol(node.id, true);
    });
  }
  if (links.some((link) => link.kind === "CALLS" && link.target === node.id)) {
    add("Show callers", () => {
      direction = "in";
      focusKind = "CALLS";
      document.querySelector("#direction").value = "in";
      showFocus();
      exploreSymbol(node.id, true);
    });
  }
  if (links.some((link) => link.source === node.id || link.target === node.id)) {
    add("Expand relationships", () => {
      direction = "both";
      focusKind = "";
      document.querySelector("#direction").value = "both";
      showFocus();
      exploreSymbol(node.id, true);
    });
  }
}

function bookmarkKey() {
  return `codegraph-bookmarks:${fileLabel}`;
}

function loadBookmarks() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(bookmarkKey()) || "[]");
    return Array.isArray(saved) ? saved : [];
  } catch {
    return [];
  }
}

function renderBookmarks() {
  const box = document.querySelector("#bookmarks");
  box.replaceChildren();
  for (const item of loadBookmarks()) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = item.label;
    button.addEventListener("click", () => selectSymbol(item.id));
    box.append(button);
  }
}

function saveBookmark() {
  if (!chosenId || !symbols.has(chosenId)) {
    return;
  }
  const symbol = symbols.get(chosenId);
  const items = loadBookmarks().filter((item) => item.id !== chosenId);
  items.unshift({ id: chosenId, label: displayName(symbol) });
  sessionStorage.setItem(bookmarkKey(), JSON.stringify(items.slice(0, 20)));
  renderBookmarks();
}

function startJourney(kind) {
  const body = document.querySelector("#journey-body");
  body.replaceChildren();
  const say = (text) => {
    const paragraph = document.createElement("p");
    paragraph.textContent = text;
    body.append(paragraph);
  };
  const choice = (id, label, next) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.addEventListener("click", () => {
      selectSymbol(id);
      if (next) {
        startJourney(next);
      }
    });
    body.append(button);
  };
  if (kind === "startup") {
    const mains = [...symbols.values()].filter((node) => node.kind === "function" && node.name === "main");
    if (mains.length === 0) {
      say("This graph has no function named main, so there is no recorded startup function to follow.");
      return;
    }
    const entry = mains[0];
    selectSymbol(entry.id);
    say(`Recorded start: ${entry.qualified_name}.`);
    const steps = links.filter((link) => link.kind === "CALLS" && link.source === entry.id);
    const resolved = steps.filter((link) => link.target);
    const unresolved = steps.filter((link) => !link.target && link.detail);
    if (resolved.length === 0) {
      const names = unresolved.map((link) => link.detail).join(", ");
      say(names
        ? `main has no resolved call. It records unresolved names: ${names}. The functions below are in the same module. Opening one does not mean main calls it.`
        : "main has no recorded call. The functions below are in the same module. Opening one does not mean main calls it.");
    } else {
      say("The next steps are functions main calls. This list is not an execution order.");
      for (const link of resolved) {
        const target = symbols.get(link.target);
        choice(link.target, target ? displayName(target) : link.detail || "(unresolved)", "calls");
      }
    }
    const mod = moduleOf(entry.id);
    for (const id of descendantIds(mod)) {
      const child = symbols.get(id);
      if (child && child.kind === "function" && child.id !== entry.id) {
        choice(id, child.name, "");
      }
    }
    return;
  }
  if (!chosenId || !symbols.has(chosenId)) {
    say("Select a component first. This journey follows the selection.");
    return;
  }
  const node = symbols.get(chosenId);
  if (kind === "calls") {
    const steps = links.filter((link) => link.kind === "CALLS" && link.source === node.id && link.target);
    if (steps.length === 0) {
      say(`${displayName(node)} has no recorded outgoing call. This graph has no separate data-flow edges.`);
      return;
    }
    say(`Recorded calls from ${displayName(node)}. This is not a data-flow trace.`);
    for (const link of steps) {
      const target = symbols.get(link.target);
      choice(link.target, target ? displayName(target) : link.detail || "(unresolved)", "calls");
    }
    return;
  }
  if (kind === "dependents") {
    const steps = links.filter((link) => (link.kind === "CALLS" || link.kind === "IMPORTS") && link.target === node.id);
    if (steps.length === 0) {
      say(`No recorded call or import points at ${displayName(node)}.`);
      return;
    }
    say(`Components with a recorded call or import of ${displayName(node)}. This is structural, not a prediction of breakage.`);
    for (const link of steps.slice(0, 16)) {
      const source = symbols.get(link.source);
      choice(link.source, source ? `${displayName(source)} (${link.kind})` : link.source, "dependents");
    }
    return;
  }
  if (kind === "module") {
    const mod = node.kind === "module" ? node.id : moduleOf(node.id);
    if (!mod) {
      say("This symbol has no containing module in the graph.");
      return;
    }
    openModule(mod, true);
    say(`Opened ${symbols.get(mod).name}. The symbols below are recorded inside it.`);
    for (const id of descendantIds(mod).slice(0, 16)) {
      const child = symbols.get(id);
      if (child && (child.kind === "class" || child.kind === "function")) {
        choice(id, `${child.kind} ${displayName(child)}`, "");
      }
    }
    return;
  }
  if (kind === "class") {
    const classId = node.kind === "class" ? node.id : node.kind === "method" ? parents.get(node.id) : "";
    const klass = symbols.get(classId);
    if (!klass || klass.kind !== "class") {
      say("Select a class or a method. This graph has no class for the current selection.");
      return;
    }
    exploreSymbol(classId, true);
    say(`Class ${displayName(klass)}. Bases, subclasses, and methods come from recorded edges.`);
    for (const link of links.filter((item) => item.kind === "INHERITS" && item.source === classId && item.target)) {
      const base = symbols.get(link.target);
      choice(link.target, base ? `base ${displayName(base)}` : "base", "");
    }
    for (const id of descendantIds(classId)) {
      const child = symbols.get(id);
      if (child && child.kind === "method") {
        choice(id, `method ${child.name}`, "");
      }
    }
  }
}


function reveal(id) {
  let cursor = id;
  while (cursor) {
    const node = cy.getElementById(cursor);
    if (node.nonempty()) {
      node.removeClass("concealed user-hidden");
      const kind = node.data("kind");
      const box = document.querySelector(`#nodes input[value="${kind}"]`);
      if (box) {
        box.checked = true;
      }
    }
    cursor = parents.get(cursor);
  }
  updateHidden();
}

function applyNodeFilter() {
  if (cy === null) {
    return;
  }
  cy.nodes().forEach((node) => {
    const kind = node.data("kind");
    if (!KINDS.includes(kind)) {
      return;
    }
    const box = document.querySelector(`#nodes input[value="${kind}"]`);
    node.toggleClass("concealed", box ? !box.checked : false);
  });
  scheduleMap();
}

function paintMarks() {
  if (cy === null) {
    return;
  }
  cy.nodes().removeClass("marked");
  if (!impactOn) {
    return;
  }
  cy.nodes("[mark]").addClass("marked");
}

function openInspector() {
  document.body.classList.add("inspector-open");
  document.body.classList.remove("inspector-closed");
  document.querySelector("#toggle-inspector").setAttribute("aria-pressed", "true");
}

function applyImpact() {
  if (cy === null) {
    return;
  }
  cy.nodes().removeClass("impact-quiet");
  if (!impactOn) {
    return;
  }
  const keep = new Set();
  for (const node of symbols.values()) {
    if (!node.mark) {
      continue;
    }
    keep.add(node.id);
    let parent = parents.get(node.id);
    while (parent) {
      keep.add(parent);
      parent = parents.get(parent);
    }
  }
  if (keep.size === 0) {
    return;
  }
  cy.nodes().forEach((node) => {
    if (node.data("kind") === "ghost") {
      return;
    }
    if (!keep.has(node.id())) {
      node.addClass("impact-quiet");
    }
  });
}

function fillImpact() {
  const counts = { changed: 0, direct: 0, transitive: 0, uncertain: 0 };
  for (const node of symbols.values()) {
    if (counts[node.mark] !== undefined) {
      counts[node.mark] += 1;
    }
  }
  const total = Object.values(counts).reduce((sum, count) => sum + count, 0);
  impactEl.replaceChildren();
  if (total === 0) {
    impactEl.hidden = true;
    return;
  }
  const lead = document.createElement("p");
  lead.textContent = "Marks come from this file. A connection is structural. It does not mean the code is broken.";
  impactEl.append(lead);
  for (const mark of MARKS) {
    const line = document.createElement("p");
    const word = document.createElement("strong");
    word.textContent = mark;
    line.append(word, ` ${counts[mark]}`);
    impactEl.append(line);
  }
  impactEl.hidden = false;
}

function buildTree() {
  const children = new Map();
  for (const node of symbols.values()) {
    const parent = parents.get(node.id) ?? "";
    const list = children.get(parent) ?? [];
    list.push(node);
    children.set(parent, list);
  }
  for (const list of children.values()) {
    list.sort((a, b) => (a.start_line ?? 0) - (b.start_line ?? 0) || a.name.localeCompare(b.name));
  }
  const root = document.querySelector("#tree");
  root.replaceChildren();
  const walk = (id, level) => {
    for (const node of children.get(id) ?? []) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = `tree-item kind-${node.kind}`;
      button.style.paddingLeft = `${8 + level * 14}px`;
      button.dataset.id = node.id;
      button.textContent = displayName(node);
      if (node.mark) {
        const mark = document.createElement("span");
        mark.className = "tree-mark";
        mark.textContent = node.mark;
        button.append(mark);
      }
      button.addEventListener("click", () => selectSymbol(node.id));
      root.append(button);
      walk(node.id, level + 1);
    }
  };
  walk("", 0);
}

function markTree(id) {
  document.querySelectorAll(".tree-item").forEach((button) => {
    button.classList.toggle("current", button.dataset.id === id);
  });
  const current = document.querySelector(`.tree-item[data-id="${CSS.escape(id)}"]`);
  if (current) {
    current.scrollIntoView({ block: "nearest" });
  }
}

function applySearch(query) {
  if (cy === null) {
    return;
  }
  const text = query.trim().toLowerCase();
  cy.nodes().removeClass("dim hit");
  matches.replaceChildren();
  searchHits = [];
  searchIndex = -1;
  if (text === "") {
    matches.hidden = true;
    return;
  }
  searchHits = [...symbols.values()]
    .filter((node) => node.name.toLowerCase().includes(text) || node.qualified_name.toLowerCase().includes(text))
    .sort((a, b) => symbolLabel(a).localeCompare(symbolLabel(b)) || a.id.localeCompare(b.id));
  const hitIds = new Set(searchHits.map((node) => node.id));
  const keep = new Set(hitIds);
  for (const id of hitIds) {
    let parent = parents.get(id);
    while (parent) {
      keep.add(parent);
      parent = parents.get(parent);
    }
  }
  cy.nodes().forEach((node) => {
    if (node.data("kind") === "ghost") {
      return;
    }
    if (hitIds.has(node.id())) {
      node.addClass("hit");
    } else if (!keep.has(node.id())) {
      node.addClass("dim");
    }
  });
  const shown = searchHits.slice(0, 12);
  for (const node of shown) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    const mark = node.mark ? `, ${node.mark}` : "";
    button.setAttribute("aria-label", `${symbolLabel(node)}, ${node.path}${mark}`);
    const name = document.createElement("span");
    name.textContent = `${displayName(node)} · ${node.kind}`;
    const path = document.createElement("span");
    path.className = "path";
    path.textContent = node.path || node.qualified_name;
    button.append(name, path);
    if (node.mark) {
      const badge = document.createElement("span");
      badge.className = "mark";
      badge.textContent = node.mark;
      button.append(badge);
    }
    button.addEventListener("click", () => selectSymbol(node.id));
    item.append(button);
    matches.append(item);
  }
  const status = document.createElement("li");
  status.textContent = searchHits.length === 0 ? "No matching name" : shown.length < searchHits.length ? `${shown.length} of ${searchHits.length}` : "";
  if (status.textContent) {
    matches.append(status);
  }
  matches.hidden = false;
}

function moveSearch(step) {
  if (searchHits.length === 0) {
    return;
  }
  searchIndex = Math.max(0, Math.min(searchHits.length - 1, searchIndex + step));
  const buttons = matches.querySelectorAll("button");
  buttons.forEach((button, index) => button.classList.toggle("active", index === searchIndex));
  buttons[searchIndex]?.scrollIntoView({ block: "nearest" });
}

function accepts(link) {
  const kind = document.querySelector(`#filters input[name="kind"][value="${link.kind}"]`);
  const state = document.querySelector(`#filters input[name="state"][value="${link.state}"]`);
  return Boolean(kind && kind.checked && state && state.checked);
}

function showNodeDetail(id) {
  const node = symbols.get(id);
  if (!node) {
    clearDetail();
    return;
  }
  const rows = [
    ["Recorded", roleSentence(node)],
    ["Mark", node.mark],
    ["Kind", node.kind],
    ["Qualified name", node.qualified_name],
    ["File", node.path],
    ["Lines", lineSpan(node)],
  ];
  const mod = moduleOf(node.id);
  if (mod && mod !== node.id) {
    rows.splice(4, 0, ["Module", symbols.get(mod).name]);
  }
  const callers = links.filter((link) => link.kind === "CALLS" && link.target === id).length;
  const callees = links.filter((link) => link.kind === "CALLS" && link.source === id).length;
  if (callers) {
    rows.push(["Callers", String(callers)]);
  }
  if (callees) {
    rows.push(["Callees", String(callees)]);
  }
  const imports = links.filter((link) => link.kind === "IMPORTS" && link.source === id).length;
  const importedBy = links.filter((link) => link.kind === "IMPORTS" && link.target === id).length;
  if (imports) {
    rows.push(["Imports", String(imports)]);
  }
  if (importedBy) {
    rows.push(["Imported by", String(importedBy)]);
  }
  const bases = links.filter((link) => link.kind === "INHERITS" && link.source === id).length;
  const subclasses = links.filter((link) => link.kind === "INHERITS" && link.target === id).length;
  if (bases) {
    rows.push(["Bases", String(bases)]);
  }
  if (subclasses) {
    rows.push(["Subclasses", String(subclasses)]);
  }
  if (node.kind === "module") {
    const imported = new Set();
    for (const link of links) {
      if (link.kind === "IMPORTS" && moduleOf(link.source) === node.id && !link.target && link.detail) {
        imported.add(link.detail);
      }
    }
    if (imported.size > 0) {
      const names = [...imported].sort();
      rows.push(["Unresolved import names", names.slice(0, 14).join(", ")]);
    }
  }
  fillDetail(displayName(node), rows);
  const sourceNote = document.querySelector("#source-note");
  sourceNote.hidden = false;
  sourceNote.textContent = node.path
    ? `Source text is not in this graph file. The recorded location is ${node.path}${lineSpan(node) ? `, lines ${lineSpan(node)}` : ""}.`
    : "This graph file has no file path for this symbol.";
  fillActions(node);
  containsEl.replaceChildren();
  const children = [...parents.entries()].filter(([, parent]) => parent === id).map(([child]) => symbols.get(child)).filter(Boolean);
  children.sort((a, b) => (a.start_line ?? 0) - (b.start_line ?? 0) || a.name.localeCompare(b.name));
  for (const child of children) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = `${child.kind} ${displayName(child)}`;
    button.addEventListener("click", () => selectSymbol(child.id));
    containsEl.append(button);
  }
}

function showEdgeDetail(id) {
  const link = links.find((item) => item.id === id);
  if (!link) {
    return;
  }
  markLink(id);
  const source = symbols.get(link.source);
  const target = link.target ? symbols.get(link.target) : null;
  const verb = link.kind === "CALLS" ? "calls" : link.kind === "IMPORTS" ? "imports" : link.kind === "INHERITS" ? "inherits from" : "connects to";
  const fromName = source ? displayName(source) : link.source;
  const toName = target ? displayName(target) : link.detail || "(unresolved)";
  const rows = [
    ["Recorded", `${fromName} ${verb} ${toName}`],
    ["Kind", link.kind],
    ["State", link.state],
    ["From", source ? symbolLabel(source) : link.source],
    ["To", target ? symbolLabel(target) : link.detail || "(unresolved)"],
    ["File", link.evidence.path],
    ["Line", link.evidence.line === null ? "" : String(link.evidence.line)],
    ["Method", link.evidence.method],
    ["Detail", link.evidence.detail],
  ];
  fillDetail(link.kind, rows);
  containsEl.replaceChildren();
  fillEdgeList(collect(chosenId || link.source));
}

function markLink(id) {
  pickedLink = id;
  if (cy === null) {
    return;
  }
  cy.edges().removeClass("picked");
  const edge = cy.getElementById(`link-${id}`);
  if (edge.nonempty()) {
    edge.addClass("picked");
  }
  document.querySelectorAll("#edge-list button").forEach((button) => {
    button.classList.toggle("picked", button.dataset.link === id);
  });
}

function edgeEnd(link) {
  const nameOf = (id) => (id ? symbolLabel(symbols.get(id)) || id : link.detail || "(unresolved)");
  if (link.source === chosenId) {
    return nameOf(link.target);
  }
  if (link.target === chosenId) {
    return nameOf(link.source);
  }
  return `${nameOf(link.source)} → ${nameOf(link.target)}`;
}

function fillEdgeList(visible) {
  const list = document.querySelector("#edge-list");
  list.replaceChildren();
  if (!visible || visible.length === 0) {
    return;
  }
  const heading = document.createElement("h3");
  heading.textContent = "Neighborhood";
  list.append(heading);
  for (const link of visible) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.link = link.id;
    button.dataset.kind = link.kind;
    button.dataset.state = link.state;
    const swatch = document.createElement("i");
    const meta = document.createElement("span");
    meta.className = "meta";
    meta.textContent = `${link.kind} ${link.state}`;
    const dest = document.createElement("span");
    dest.className = "dest";
    dest.textContent = edgeEnd(link);
    button.append(swatch, meta, dest);
    button.classList.toggle("picked", link.id === pickedLink);
    button.addEventListener("click", () => showEdgeDetail(link.id));
    list.append(button);
  }
}

function clearDetail() {
  fillDetail("Select a symbol or an edge.", []);
  containsEl.replaceChildren();
  document.querySelector("#edge-list").replaceChildren();
  document.querySelector("#actions").replaceChildren();
  document.querySelector("#source-note").hidden = true;
}

function fillDetail(title, rows) {
  detailTitle.textContent = title;
  detailTitle.classList.toggle("prompt", rows.length === 0);
  detailFields.replaceChildren();
  for (const [term, value] of rows) {
    if (value === "") {
      continue;
    }
    const label = document.createElement("dt");
    label.textContent = term;
    const item = document.createElement("dd");
    item.textContent = value;
    detailFields.append(label, item);
  }
}

function openMenu(node, event) {
  const id = node.id();
  const symbol = symbols.get(id);
  menu.replaceChildren();
  const add = (label, action) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.addEventListener("click", () => {
      menu.hidden = true;
      action();
    });
    menu.append(button);
  };
  const count = (kind, inbound) =>
    links.filter((link) => link.kind === kind && (inbound ? link.target === id : link.source === id)).length;
  if (count("CALLS", true)) {
    add("Callers", () => focus(id, "in", "CALLS"));
  }
  if (count("CALLS", false)) {
    add("Callees", () => focus(id, "out", "CALLS"));
  }
  if (count("IMPORTS", false)) {
    add("Imports", () => focus(id, "out", "IMPORTS"));
  }
  if (count("IMPORTS", true)) {
    add("Importers", () => focus(id, "in", "IMPORTS"));
  }
  if (count("INHERITS", false)) {
    add("Bases", () => focus(id, "out", "INHERITS"));
  }
  if (count("INHERITS", true)) {
    add("Subclasses", () => focus(id, "in", "INHERITS"));
  }
  if (symbol && parents.get(id)) {
    add("Parent", () => selectSymbol(parents.get(id)));
  }
  add("Center", () => {
    chosenId = id;
    node.addClass("chosen");
    centerSelection();
  });
  add(node.locked() ? "Unpin" : "Pin", () => {
    if (node.locked()) {
      node.unlock();
      node.removeClass("pinned");
    } else {
      node.lock();
      node.addClass("pinned");
    }
  });
  add("Hide", () => {
    node.addClass("user-hidden");
    if (chosenId === id) {
      clearSelection();
    }
    updateHidden();
    scheduleMap();
  });
  const x = Math.min(event.clientX, window.innerWidth - 180);
  const y = Math.min(event.clientY, window.innerHeight - 240);
  menu.style.left = `${x}px`;
  menu.style.top = `${y}px`;
  menu.hidden = false;
}

function focus(id, nextDirection, kind) {
  direction = nextDirection;
  depth = 1;
  focusKind = kind;
  document.querySelector("#direction").value = nextDirection;
  document.querySelector("#depth").value = "1";
  showFocus();
  const node = cy.getElementById(id);
  if (node.nonempty()) {
    showLinks(node, false);
  }
}

function showFocus() {
  focusKindEl.hidden = focusKind === "";
  clearFocus.hidden = focusKind === "";
  focusKindEl.textContent = focusKind ? `Showing ${focusKind}` : "";
}

function showTooltip(node) {
  if (node.data("kind") === "ghost") {
    tooltip.textContent = node.data("label");
  } else {
    const symbol = symbols.get(node.id());
    if (!symbol) {
      tooltip.hidden = true;
      return;
    }
    const bits = [displayName(symbol), symbol.kind, symbol.path].filter(Boolean);
    if (symbol.mark) {
      bits.push(symbol.mark);
    }
    tooltip.textContent = bits.join(" · ");
  }
  const pos = node.renderedPosition();
  const rect = stage.getBoundingClientRect();
  tooltip.hidden = false;
  tooltip.style.left = `${Math.min(rect.left + pos.x + 12, window.innerWidth - 280)}px`;
  tooltip.style.top = `${Math.max(8, rect.top + pos.y - 36)}px`;
}

function centerSelection() {
  if (cy === null) {
    return;
  }
  if (chosenId) {
    const node = cy.getElementById(chosenId);
    if (node.nonempty()) {
      cy.fit(node.union(node.ancestors()).union(node.descendants()), 72);
      scheduleMap();
      return;
    }
  }
  cy.fit(undefined, 48);
  scheduleMap();
}

function zoomBy(factor) {
  if (cy === null) {
    return;
  }
  cy.zoom(cy.zoom() * factor);
  scheduleMap();
}

function updateHidden() {
  const button = document.querySelector("#show-hidden");
  const count = cy ? cy.nodes(".user-hidden").length : 0;
  button.disabled = count === 0;
  button.textContent = count === 0 ? "Show hidden" : `Show hidden (${count})`;
}

function setGraphControls(enabled) {
  document.querySelectorAll("[data-needs-graph]").forEach((control) => {
    control.disabled = !enabled;
  });
  if (enabled) {
    updateHidden();
  }
}

function resizeGraph() {
  if (cy === null) {
    return;
  }
  window.setTimeout(() => {
    cy.resize();
    scheduleMap();
  }, 200);
}

function scheduleMap() {
  cancelAnimationFrame(mapFrame);
  mapFrame = requestAnimationFrame(drawMinimap);
}

function drawMinimap() {
  if (cy === null || minimap.hidden) {
    return;
  }
  const ctx = minimap.getContext("2d");
  const width = minimap.width;
  const height = minimap.height;
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#181e27";
  ctx.fillRect(0, 0, width, height);
  const nodes = cy.nodes().filter((node) => node.visible() && node.data("kind") !== "ghost");
  if (nodes.empty()) {
    minimapBB = null;
    return;
  }
  let x1 = Infinity;
  let y1 = Infinity;
  let x2 = -Infinity;
  let y2 = -Infinity;
  nodes.forEach((node) => {
    const box = node.boundingBox();
    x1 = Math.min(x1, box.x1);
    y1 = Math.min(y1, box.y1);
    x2 = Math.max(x2, box.x2);
    y2 = Math.max(y2, box.y2);
  });
  x1 -= 20;
  y1 -= 20;
  x2 += 20;
  y2 += 20;
  const graphWidth = Math.max(1, x2 - x1);
  const graphHeight = Math.max(1, y2 - y1);
  minimapBB = { x1, y1, w: graphWidth, h: graphHeight };
  const colors = { module: "#c4b5fd", class: "#5eead4", function: "#86efac", method: "#fbbf24" };
  nodes.forEach((node) => {
    const box = node.boundingBox();
    ctx.fillStyle = colors[node.data("kind")] || "#93a6b4";
    ctx.fillRect(((box.x1 - x1) / graphWidth) * width, ((box.y1 - y1) / graphHeight) * height, Math.max(2, (box.w / graphWidth) * width), Math.max(2, (box.h / graphHeight) * height));
  });
  const extent = cy.extent();
  ctx.strokeStyle = "#e7eef2";
  ctx.lineWidth = 1;
  ctx.strokeRect(((extent.x1 - x1) / graphWidth) * width, ((extent.y1 - y1) / graphHeight) * height, (extent.w / graphWidth) * width, (extent.h / graphHeight) * height);
}

function refreshChosen() {
  if (cy === null) {
    return;
  }
  if (level === "repository") {
    const keep = chosenId;
    clearLinks();
    drawModuleEdges();
    if (keep && cy.getElementById(keep).nonempty()) {
      chosenId = keep;
      cy.getElementById(keep).addClass("chosen");
    }
    scheduleMap();
    return;
  }
  if (chosenId === "") {
    clearLinks();
    drawScopeEdges();
    scheduleMap();
    return;
  }
  const node = cy.getElementById(chosenId);
  if (node.nonempty()) {
    showLinks(node, true, true);
  }
}

function displayName(node) {
  return node.is_async ? `${node.name} async` : node.name;
}

function symbolLabel(node) {
  if (!node) {
    return "";
  }
  return node.qualified_name || node.name;
}

function nodeLabel(node) {
  const name = displayName(node);
  return node.mark ? `${name}\n${node.mark}` : name;
}

function showRequest(request) {
  requestEl.replaceChildren();
  if (!request) {
    requestEl.hidden = true;
    return;
  }
  if (request.number !== null) {
    const number = document.createElement("span");
    number.id = "request-number";
    number.textContent = `#${request.number}`;
    requestEl.append(number);
  }
  if (request.repository) {
    const repository = document.createElement("span");
    repository.id = "request-repo";
    repository.textContent = request.repository;
    requestEl.append(repository);
  }
  if (request.url) {
    const href = httpUrl(request.url);
    const link = document.createElement(href ? "a" : "span");
    link.id = "request-link";
    link.textContent = request.url;
    if (href) {
      link.href = href;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
    requestEl.append(link);
  }
  requestEl.hidden = requestEl.childElementCount === 0;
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
  const start = node.start_col === null ? String(node.start_line) : `${node.start_line}:${node.start_col}`;
  if (node.end_line === null) {
    return start;
  }
  const end = node.end_col === null ? String(node.end_line) : `${node.end_line}:${node.end_col}`;
  return start === end ? start : `${start}–${end}`;
}

function dependencyLinks(nodes, edges) {
  const ids = new Set(nodes.map((node) => node.id));
  const found = [];
  for (const edge of edges) {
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
      qualified_name: typeof item.qualified_name === "string" ? item.qualified_name : "",
      path: typeof item.path === "string" ? item.path : "",
      start_line: Number.isInteger(item.start_line) ? item.start_line : null,
      start_col: Number.isInteger(item.start_col) ? item.start_col : null,
      end_line: Number.isInteger(item.end_line) ? item.end_line : null,
      end_col: Number.isInteger(item.end_col) ? item.end_col : null,
      mark: readMark(item.mark),
    });
  }
  return { nodes, edges: payload.edges, request: readRequest(payload) };
}

function parentsOf(nodes, edges) {
  const ids = new Set(nodes.map((node) => node.id));
  const parent = new Map();
  for (const edge of edges) {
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
    let cycle = false;
    while (cursor) {
      if (seen.has(cursor)) {
        cycle = true;
        break;
      }
      seen.add(cursor);
      cursor = parent.get(cursor);
    }
    if (cycle) {
      parent.delete(child);
    }
  }
  return parent;
}

function ordered(nodes, parent) {
  const children = new Map();
  for (const node of nodes) {
    const container = parent.get(node.id) ?? "";
    const list = children.get(container) ?? [];
    list.push(node);
    children.set(container, list);
  }
  for (const list of children.values()) {
    list.sort((a, b) => (a.start_line ?? 0) - (b.start_line ?? 0) || a.name.localeCompare(b.name));
  }
  const out = [];
  const walk = (id) => {
    for (const node of children.get(id) ?? []) {
      out.push(node);
      walk(node.id);
    }
  };
  walk("");
  return out;
}

if (window.matchMedia("(max-width: 800px)").matches) {
  document.querySelector("#toggle-explorer").setAttribute("aria-pressed", "false");
}
if (window.matchMedia("(max-width: 1100px)").matches) {
  document.querySelector("#toggle-inspector").setAttribute("aria-pressed", "false");
}

document.querySelector("#back").addEventListener("click", () => {
  if (past.length === 0) {
    return;
  }
  future.push(snapshot());
  applySnap(past.pop());
});
document.querySelector("#forward").addEventListener("click", () => {
  if (future.length === 0) {
    return;
  }
  past.push(snapshot());
  applySnap(future.pop());
});
document.querySelector("#bookmark").addEventListener("click", saveBookmark);
document.querySelector("#journey").addEventListener("click", (event) => {
  const kind = event.target.closest("button")?.dataset.journey;
  if (kind) {
    startJourney(kind);
  }
});
