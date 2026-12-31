import {
  behind, codeUrl, FIRST, layOut, LinkError, pullUrl, readMap, shorten, SIZE, wayTo, withRoles,
} from "./model.js";

const $ = (id) => document.getElementById(id);
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const SVG = "http://www.w3.org/2000/svg";
const MORE = 12;
const MOVE = 480;
const ROLES = {
  changed: "Changed",
  affected: "Affected",
  untested: "No test",
  test: "Tests",
};
const KINDS = { db_table: "database table" };
// How an item is linked to the one before it
const VIA = {
  calls: "calls it", extends: "extends it", reads_table: "reads it", writes_table: "writes to it",
  handles: "is handled by it", http_calls: "sends requests to it", references: "refers to it",
  may_call: "may call it", imports: "imports it", visits: "opens it", renders: "shows it",
  co_changes: "often changes with it",
};

let map = null;
let kept = new Set();
let chosen = null;
let ticket = 0;
const open = new Set();
const shown = new Map();
const roles = new Set(["affected", "untested", "test"]);
const cards = new Map(); // by key: the element, its line, and where it is and is going
const camera = { x: 0, y: 0, k: 1, from: null, to: null, start: 0 };

/** An element with text. Nothing from the link is ever read as HTML. */
function make(tag, className = "", ...content) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.append(...content);
  return element;
}

function icon(name) {
  const svg = document.createElementNS(SVG, "svg");
  const use = document.createElementNS(SVG, "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  svg.setAttribute("aria-hidden", "true");
  return svg;
}

const mark = (role) => make("span", `mark ${role}`, icon(role));
const kindOf = (node) => KINDS[node.kind] ?? node.kind;
const number = (n) => n.toLocaleString("en");
const count = (n, one, many = `${one}s`) => `${number(n)} ${n === 1 ? one : many}`;

function describe(node) {
  if (node.role === "changed") return `${node.via === "deleted" ? "Deleted" : "Changed"} ${kindOf(node)}`;
  if (node.role === "test") return node.parent ? "Test" : "Changed test";
  return `Affected ${kindOf(node)}${node.untested ? ", no test" : ""}`;
}

// ---- Drawing. One clock moves cards, lines and camera together.

const ease = (t) => 1 - (1 - t) ** 3;
const mix = (a, b, t) => a + (b - a) * t;
let ticking = false;

function wake() {
  if (!ticking) {
    ticking = true;
    requestAnimationFrame(frame);
  }
}

function frame(now) {
  let busy = false;
  if (camera.to) {
    const t = calm.matches ? 1 : Math.min(1, (now - camera.start) / MOVE);
    for (const key of ["x", "y", "k"]) camera[key] = mix(camera.from[key], camera.to[key], ease(t));
    if (t < 1) busy = true;
    else camera.to = null;
  }
  const place = `translate(${camera.x}px, ${camera.y}px) scale(${camera.k})`;
  $("cards").style.transform = place;
  $("lines").style.transform = place;

  for (const card of cards.values()) {
    if (card.done) continue;
    const t = calm.matches ? 1 : Math.max(0, Math.min(1, (now - card.start) / MOVE));
    for (const key of ["x", "y", "o"]) card.at[key] = mix(card.from[key], card.to[key], ease(t));
    card.element.style.transform = `translate(${card.at.x}px, ${card.at.y}px) scale(${mix(0.7, 1, card.at.o)})`;
    card.element.style.opacity = card.at.o;
    if (t < 1) busy = true;
    else card.done = true;
  }
  for (const [key, card] of cards) {
    if (card.leaving && card.done) {
      card.element.remove();
      card.line?.remove();
      cards.delete(key);
    } else if (card.line && (busy || !card.settled)) {
      const path = curve(card);
      card.line.setAttribute("d", path);
      card.line.style.opacity = card.at.o;
      card.flow?.setAttribute("d", path);
      card.settled = !busy;
    }
  }
  if (busy) requestAnimationFrame(frame);
  else ticking = false;
}

function curve(card) {
  const from = cards.get(card.parent)?.at ?? card.at;
  const [x1, y1] = [from.x + SIZE.card, from.y + SIZE.height / 2];
  const [x2, y2] = [card.at.x, card.at.y + SIZE.height / 2];
  const bend = Math.max(24, (x2 - x1) / 2);
  return `M${x1},${y1} C${x1 + bend},${y1} ${x2 - bend},${y2} ${x2},${y2}`;
}

function build(item) {
  const element = make("button");
  element.type = "button";
  element.dataset.key = item.key;
  if (item.node) {
    const { node } = item;
    element.className = `card ${node.role}`;
    element.style.setProperty("--strength", node.strength);
    const words = make("span", "words", make("b", "", shorten(node.name, node.children.length ? 24 : 28)), make("span", "", `${describe(node)} · ${node.feature}`));
    element.title = `${node.name}\n${node.path}:${node.line}`;
    element.append(mark(node.role), words);
    if (node.children.length) element.append(make("span", "count"));
  } else {
    element.className = "card more";
  }
  let line = null;
  if (item.parent) {
    line = document.createElementNS(SVG, "path");
    if (item.node && item.node.sure < 80) line.setAttribute("class", "unsure");
    $("links").append(line);
  }
  return { element, line, at: null, node: item.node, of: item.of, parent: item.parent?.key };
}

/** Bring the page in line with what is open. New cards come out of `anchor`, which stays put. */
function draw(anchor = null) {
  const items = layOut(map, open, shown, kept);
  const now = performance.now();
  const wanted = new Map(items.map((item) => [item.key, item]));
  const born = new Map();
  const previous = anchor && cards.get(anchor)?.at;
  const before = previous && { ...previous };

  for (const item of items) {
    let card = cards.get(item.key);
    const isNew = !card;
    if (isNew) {
      card = build(item);
      const from = cards.get(item.parent?.key)?.at ?? item;
      card.at = { x: from.x, y: from.y, o: 0 };
      cards.set(item.key, card);
    }
    const order = born.get(item.parent?.key) ?? 0;
    if (isNew) born.set(item.parent?.key, order + 1);
    Object.assign(card, {
      from: { ...card.at }, to: { x: item.x, y: item.y, o: 1 }, item,
      start: now + (isNew ? Math.min(order * 32, 380) : 0), done: false, settled: false, leaving: false,
    });
    card.element.inert = false;
    label(card);
  }
  for (const [key, card] of cards) {
    if (wanted.has(key)) continue;
    // Fold back into the nearest card that stays.
    let home = card;
    while (home && !wanted.has(home.key ?? home.item.key)) home = cards.get(home.parent);
    const to = home ? wanted.get(home.item.key) : card.at;
    Object.assign(card, { from: { ...card.at }, to: { x: to.x, y: to.y, o: 0 }, start: now, done: false, settled: false, leaving: true });
    card.element.inert = true;
  }
  // Keep the page's order the same as the map's, so that the Tab key makes sense.
  let place = $("cards").firstElementChild;
  for (const item of items) {
    const { element } = cards.get(item.key);
    while (place && place !== element && cards.get(place.dataset.key)?.leaving !== false) place = place.nextElementSibling;
    if (place === element) place = place.nextElementSibling;
    else $("cards").insertBefore(element, place);
  }
  rings(items);
  highlight();
  status(items);
  if (before) follow(wanted.get(anchor), before, items);
  wake();
}

function label(card) {
  const { element, node, item } = card;
  if (!node) {
    element.textContent = item.left > MORE ? `Show ${MORE} more of ${number(item.left)}` : `Show ${item.left} more`;
    return;
  }
  if (node.children.length) {
    const badge = element.querySelector(".count");
    badge.hidden = !item.children;
    badge.textContent = item.isOpen ? "−" : item.children;
  }
  if (item.children) element.setAttribute("aria-expanded", item.isOpen);
  else element.removeAttribute("aria-expanded");
  const next = item.children ? `, leads to ${item.children} more` : "";
  element.setAttribute("aria-label", `${node.name}, ${describe(node)}, in ${node.feature}${next}`);
}

function middle(items) {
  const roots = items.filter((i) => !i.parent);
  return { x: SIZE.card / 2, y: (roots[0].y + roots.at(-1).y + SIZE.height) / 2 };
}

/** One ring for each step away from the change. */
function rings(items) {
  const at = middle(items);
  const steps = Math.max(...items.map((i) => Math.round(i.x / SIZE.column))) + 2;
  $("rings").replaceChildren(...Array.from({ length: steps }, (_, step) => {
    const ring = document.createElementNS(SVG, "circle");
    ring.setAttribute("cx", at.x);
    ring.setAttribute("cy", at.y);
    ring.setAttribute("r", (step + 0.62) * SIZE.column);
    ring.style.opacity = Math.max(0.25, 1 - step * 0.12);
    return ring;
  }));
}

function drop(card, big = false) {
  if (calm.matches || !card) return;
  const ring = make("i", `drop ${card.node?.role ?? ""}${big ? " big" : ""}`);
  ring.style.left = `${card.to.x + SIZE.card / 2}px`;
  ring.style.top = `${card.to.y + SIZE.height / 2}px`;
  ring.addEventListener("animationend", () => ring.remove());
  $("cards").prepend(ring);
}

function status(items) {
  const visible = items.filter((i) => i.node).length;
  const parts = [make("b", "", `${number(visible)} of ${number(map.nodes.length)}`), " items shown. "];
  if (map.total > map.nodes.length) {
    parts.push(`The link has room for the strongest ${number(map.nodes.length)} of ${number(map.total)}. `);
  }
  parts.push("Drawn from the link you opened; the pull request has the full result.");
  $("status").replaceChildren(...parts);
  $("next").disabled = !items.some((i) => i.node && i.children && !i.isOpen);
}

// ---- The camera

function moveTo(x, y, k = camera.k) {
  camera.from = { x: camera.x, y: camera.y, k: camera.k };
  camera.to = { x, y, k };
  camera.start = performance.now();
  wake();
}

const goal = () => camera.to ?? camera;

/** The part of the map that no panel covers. */
function space() {
  const box = $("map").getBoundingClientRect();
  const small = box.width <= 760;
  const panel = chosen && !$("details").hidden;
  return {
    left: small ? 12 : 28,
    top: small ? 150 : 76,
    right: box.width - (panel && !small ? 392 : small ? 12 : 28),
    bottom: box.height - (panel && small ? box.height * 0.56 : small ? 160 : 84),
  };
}

/** Move only as far as needed to show these cards. The first one always stays in view. */
function show(items, base = goal()) {
  const { left, top, right, bottom } = space();
  const { k } = base;
  let { x, y } = base;
  for (const some of [items, items.slice(0, 1)]) {
    const x1 = Math.min(...some.map((i) => i.x)) * k;
    const x2 = Math.max(...some.map((i) => i.x + SIZE.card)) * k;
    const y1 = Math.min(...some.map((i) => i.y)) * k;
    const y2 = Math.max(...some.map((i) => i.y + SIZE.height)) * k;
    if (x2 + x > right) x = right - x2;
    if (x1 + x < left) x = left - x1;
    if (y2 + y > bottom) y = bottom - y2;
    if (y1 + y < top) y = top - y1;
  }
  moveTo(x, y, k);
}

function follow(item, before, items) {
  if (!item) return;
  const { x, y, k } = goal();
  const children = items.filter((i) => i.parent === item);
  show([item, ...children], { x, y: y + (before.y - item.y) * k, k });
}

function fit(closest = 0.3) {
  const items = [...cards.values()].filter((c) => !c.leaving).map((c) => c.item);
  const { left, top, right, bottom } = space();
  const width = Math.max(...items.map((i) => i.x)) + SIZE.card;
  const y1 = Math.min(...items.map((i) => i.y));
  const height = Math.max(...items.map((i) => i.y)) + SIZE.height - y1;
  const k = Math.max(closest, Math.min(1.1, (right - left) / width, (bottom - top) / height));
  const start = middle(items);
  const tall = height * k > bottom - top;
  const y = tall ? (top + bottom) / 2 - start.y * k : (top + bottom - height * k) / 2 - y1 * k;
  moveTo(Math.max(left, (left + right - width * k) / 2), y, k);
}

function zoom(factor, x = $("map").clientWidth / 2, y = $("map").clientHeight / 2, now = false) {
  const { x: cx, y: cy, k } = goal();
  const next = Math.max(0.2, Math.min(2.2, k * factor));
  const to = [x - ((x - cx) * next) / k, y - ((y - cy) * next) / k, next];
  if (!now) return moveTo(...to);
  camera.to = null;
  [camera.x, camera.y, camera.k] = to;
  wake();
}

// ---- What the reader does

function choose(node) {
  chosen = node;
  highlight();
  details();
}

function highlight() {
  const way = new Set(chosen ? wayTo(chosen).map((n) => `n${n.id}`) : []);
  $("flow").replaceChildren();
  for (const [key, card] of cards) {
    const isOn = way.has(key);
    card.element.classList.toggle("way", isOn);
    card.element.classList.toggle("chosen", card.node !== null && card.node === chosen);
    card.line?.classList.toggle("on", isOn);
    card.flow = null;
    if (isOn && card.line) {
      card.flow = document.createElementNS(SVG, "path");
      card.flow.setAttribute("d", curve(card));
      $("flow").append(card.flow);
      $("links").append(card.line); // above the others
    }
  }
}

function toggle(key) {
  const card = cards.get(key);
  if (!card || card.leaving) return;
  if (!card.node) {
    shown.set(card.of, (shown.get(card.of) ?? FIRST) + MORE);
    draw(`n${card.of.id}`);
    return;
  }
  const { node } = card;
  if (open.has(node)) open.delete(node);
  else if (card.item.children) {
    open.add(node);
    drop(card);
  }
  choose(node);
  draw(key);
}

/** Open the way to a node, wherever it is, and go there. */
function reveal(node) {
  if (node.role !== "changed" && !roles.has(node.role)) {
    roles.add(node.role);
    filter();
  }
  const way = wayTo(node);
  way.slice(0, -1).forEach((parent, step) => {
    open.add(parent);
    const place = parent.children.filter((c) => kept.has(c)).indexOf(way[step + 1]) + 1;
    shown.set(parent, Math.max(place, shown.get(parent) ?? FIRST));
  });
  view("map");
  choose(node);
  draw();
  const card = cards.get(`n${node.id}`);
  const { left, top, right, bottom } = space();
  const k = Math.max(0.85, goal().k);
  const x = (left + right - SIZE.card * k) / 2 - card.item.x * k;
  moveTo(x, (top + bottom - SIZE.height * k) / 2 - card.item.y * k, k);
  drop(card);
  card.element.focus({ preventScroll: true });
}

function filter() {
  kept = withRoles(map, roles);
  for (const button of document.querySelectorAll(".roles button")) {
    button.setAttribute("aria-pressed", roles.has(button.dataset.role));
  }
}

function details() {
  const panel = $("details");
  panel.hidden = !chosen;
  if (!chosen) return;
  const node = chosen;
  const close = make("button", "round", icon("close"));
  close.type = "button";
  close.setAttribute("aria-label", "Close");
  close.addEventListener("click", () => choose(null));
  const all = behind(node);
  const tests = all.filter((n) => n.role === "test").length;

  const facts = make("dl", "facts");
  const fact = (name, value) => facts.append(make("dt", "", name), make("dd", "", value));
  fact("Feature", node.feature);
  if (node.parent) {
    fact("Strength", `${node.strength} of 100`);
    fact("Distance", count(node.depth, "step"));
  } else fact("Change", node.via);
  if (all.length) fact("Leads to", `${number(all.length - tests)} code, ${count(tests, "test")}`);
  if (node.untested) fact("Tests", "None reaches this code");

  const parts = [
    close,
    make("h2", "code", node.name),
    make("p", "kind", mark(node.role), describe(node)),
    make("p", "place code", `${node.path}, line ${node.line}`),
    facts,
  ];
  const url = codeUrl(map, node);
  if (url) {
    const link = make("a", "main", "Open the code on GitHub");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    parts.push(link);
  }
  if (node.parent) {
    const way = make("ol", "way-list");
    for (const step of wayTo(node)) {
      const button = make("button", "", step.name);
      button.type = "button";
      button.addEventListener("click", () => reveal(step));
      const how = step.parent ? VIA[step.via] ?? step.via : step.via;
      const doubt = step.parent && step.sure < 80 ? ` (${step.sure}% sure)` : "";
      way.append(make("li", step.role, button, make("small", "", how + doubt)));
    }
    parts.push(make("h3", "", "How the change gets here"), way);
  }
  panel.replaceChildren(...parts);
  panel.scrollTop = 0;
}

const matches = (words) => (node) => {
  const all = `${node.name} ${node.path} ${node.feature} ${kindOf(node)}`.toLowerCase();
  return words.every((word) => all.includes(word));
};
const wordsOf = (value) => value.toLowerCase().split(/\s+/).filter(Boolean);

function search() {
  const words = wordsOf($("search").value);
  if (!$("list").hidden) {
    list();
    return;
  }
  const box = $("found");
  box.hidden = !words.length;
  if (!words.length) return;
  const found = map.nodes.filter(matches(words));
  const rows = found.slice(0, 7).map((node) => {
    const words = make("span", "words", make("b", "", node.name), make("span", "", node.path));
    const button = make("button", "", mark(node.role), words);
    button.type = "button";
    button.addEventListener("click", () => {
      box.hidden = true;
      reveal(node);
    });
    return make("li", "", button);
  });
  if (!found.length) rows.push(make("li", "", make("p", "", "Nothing in this map matches.")));
  if (found.length > 7) rows.push(make("li", "", make("p", "", `${number(found.length - 7)} more. Type more letters to narrow it down.`)));
  box.replaceChildren(...rows);
}

function list() {
  const fits = matches(wordsOf($("search").value));
  const files = new Map();
  for (const node of map.nodes) {
    if ((node.role === "changed" || roles.has(node.role)) && fits(node)) {
      if (!files.has(node.path)) files.set(node.path, []);
      files.get(node.path).push(node);
    }
  }
  const groups = [...files].map(([path, nodes]) => {
    const rows = nodes.map((node) => {
      const words = make("span", "words", make("b", "", node.name), make("span", "", describe(node)));
      const how = node.parent ? `strength ${node.strength}` : node.via;
      const button = make("button", "", mark(node.role), words, make("small", "", how));
      button.type = "button";
      button.addEventListener("click", () => reveal(node));
      return make("li", "", button);
    });
    const title = make("summary", "", make("span", "code", path), make("span", "", nodes[0].feature), make("span", "", count(nodes.length, "item")));
    const file = make("details", "file", title, make("ul", "", ...rows));
    file.open = files.size <= 4;
    return file;
  });
  const total = [...files.values()].reduce((sum, nodes) => sum + nodes.length, 0);
  $("status").replaceChildren(make("b", "", count(files.size, "file")), ` with ${count(total, "item")}, strongest first. Choose an item to see it on the map.`);
  $("list").replaceChildren(...(groups.length ? groups : [make("p", "empty", "Nothing matches. Change the search or the filters.")]));
}

function view(name) {
  const isList = name === "list";
  $("as-map").setAttribute("aria-pressed", !isList);
  $("as-list").setAttribute("aria-pressed", isList);
  $("map").hidden = isList;
  $("list").hidden = !isList;
  $("found").hidden = true;
  $("details").hidden = isList || !chosen;
  document.querySelector(".steps").hidden = isList;
  document.querySelector(".zoom").hidden = isList;
  if (isList) list();
}

// ---- Start

function header() {
  const pull = $("pull");
  pull.textContent = `${map.repo} #${map.pr}`;
  pull.href = pullUrl(map);
  document.title = `Impact map: ${map.repo} #${map.pr}`;
  const isSure = map.score !== null && map.sure !== "low";
  const bar = make("span", "meter", make("i"));
  bar.firstChild.style.setProperty("--part", map.score ?? 0);
  const words = map.score === null ? "Risk not assessed"
    : isSure ? `${map.band[0].toUpperCase()}${map.band.slice(1)} risk, ${map.score} of 100`
      : `Score ${map.score} of 100, low confidence`;
  $("risk").replaceChildren(...(map.score === null ? [] : [bar]), words);
  const found = Object.groupBy(map.nodes, (n) => n.role);
  document.querySelector(".roles").replaceChildren(...Object.entries(ROLES).filter(([role]) => found[role]).map(([role, words]) => {
    const chip = make(role === "changed" ? "span" : "button", "", mark(role), words, make("b", "", number(found[role].length)));
    if (role !== "changed") {
      chip.type = "button";
      chip.dataset.role = role;
      chip.addEventListener("click", () => {
        if (!roles.delete(role)) roles.add(role);
        filter();
        if ($("list").hidden) draw(`n${map.roots[0].id}`);
        else list();
      });
    }
    return chip;
  }));
}

function welcome(problem = null) {
  document.title = "ChangeRipple impact map";
  if (problem) {
    $("title").textContent = "This map can't be opened";
    $("message").textContent = `${problem} Open it again from the pull request's comment. The comment and the ChangeRipple check list the same facts.`;
  }
  $("welcome").hidden = false;
}

async function start() {
  const mine = ++ticket;
  const data = location.hash.slice(1);
  let next = null;
  let problem = null;
  if (data) {
    try {
      next = await readMap(data);
    } catch (error) {
      if (!(error instanceof LinkError)) console.error(error);
      problem = error instanceof LinkError ? error.message : "Something went wrong while reading the link.";
    }
  }
  if (mine !== ticket) return;
  map = next;
  chosen = null;
  open.clear();
  shown.clear();
  cards.clear();
  $("cards").replaceChildren();
  $("links").replaceChildren();
  $("search").value = "";
  for (const role of ["affected", "untested", "test"]) roles.add(role);
  for (const part of [$("view"), $("pull").parentElement, document.querySelector(".switch")]) part.hidden = !map;
  $("welcome").hidden = true;
  if (!map) {
    welcome(problem);
    return;
  }
  header();
  filter();
  view("map");
  details();
  draw();
  fit(0.8);
  camera.start = -MOVE; // the first view is just there
  const first = map.roots.slice(0, 5);
  for (const root of first) drop(cards.get(`n${root.id}`), true);
  setTimeout(() => {
    if (mine !== ticket || open.size) return;
    for (const root of first) open.add(root);
    draw();
    fit(0.8);
  }, calm.matches ? 0 : 650);
}

// ---- Mouse, touch and keyboard

const fingers = new Map();
let travelled = 0;

$("map").addEventListener("pointerdown", (event) => {
  if (event.button) return;
  fingers.set(event.pointerId, [event.clientX, event.clientY]);
  if (fingers.size === 1) travelled = 0;
});
addEventListener("pointermove", (event) => {
  const last = fingers.get(event.pointerId);
  if (!last) return;
  const other = [...fingers].find(([id]) => id !== event.pointerId)?.[1];
  const at = [event.clientX, event.clientY];
  const [dx, dy] = [at[0] - last[0], at[1] - last[1]];
  travelled += Math.abs(dx) + Math.abs(dy);
  fingers.set(event.pointerId, at);
  if (travelled < 6) return;
  $("map").classList.add("held");
  if (other) {
    const box = $("map").getBoundingClientRect();
    const factor = Math.hypot(at[0] - other[0], at[1] - other[1]) / Math.max(1, Math.hypot(last[0] - other[0], last[1] - other[1]));
    zoom(factor, (at[0] + other[0]) / 2 - box.left, (at[1] + other[1]) / 2 - box.top, true);
  }
  camera.to = null;
  camera.x += other ? dx / 2 : dx;
  camera.y += other ? dy / 2 : dy;
  wake();
});
for (const name of ["pointerup", "pointercancel"]) {
  addEventListener(name, (event) => {
    fingers.delete(event.pointerId);
    if (!fingers.size) $("map").classList.remove("held");
  });
}
$("map").addEventListener("click", (event) => {
  // detail is 0 for the keyboard, which never drags
  if (event.detail && travelled >= 6) return;
  const key = event.target.closest(".card")?.dataset.key;
  if (key) toggle(key);
});
$("map").addEventListener("wheel", (event) => {
  event.preventDefault();
  if (event.ctrlKey || event.metaKey) {
    const box = $("map").getBoundingClientRect();
    zoom(Math.exp(-event.deltaY * 0.0022), event.clientX - box.left, event.clientY - box.top, true);
    return;
  }
  const lines = event.deltaMode === 1 ? 32 : 1;
  camera.to = null;
  camera.x -= (event.shiftKey ? event.deltaY : event.deltaX) * lines;
  camera.y -= event.shiftKey ? 0 : event.deltaY * lines;
  wake();
}, { passive: false });

$("map").addEventListener("focusin", (event) => {
  // The browser may scroll to a card by itself. Move the camera instead.
  $("map").scrollTo(0, 0);
  const card = cards.get(event.target.dataset.key);
  if (card && event.target.matches(":focus-visible")) show([card.item]);
});
$("map").addEventListener("keydown", (event) => {
  const card = cards.get(event.target.dataset?.key);
  if (!card || !event.key.startsWith("Arrow")) return;
  event.preventDefault();
  const all = [...cards.values()].filter((c) => !c.leaving).sort((a, b) => a.item.y - b.item.y);
  let next;
  if (event.key === "ArrowRight") {
    if (card.node && card.item.children && !card.item.isOpen) return toggle(card.item.key);
    next = all.find((c) => c.parent === card.item.key);
  } else if (event.key === "ArrowLeft") {
    if (card.item.isOpen) return toggle(card.item.key);
    next = cards.get(card.parent);
  } else {
    const column = all.filter((c) => c.item.x === card.item.x);
    next = column[column.indexOf(card) + (event.key === "ArrowDown" ? 1 : -1)];
  }
  next?.element.focus({ preventScroll: true });
});
addEventListener("keydown", (event) => {
  if (!map) return;
  if (event.key === "Escape") {
    if (!$("found").hidden) $("found").hidden = true;
    else choose(null);
  } else if (event.key === "/" && document.activeElement !== $("search")) {
    event.preventDefault();
    $("search").focus();
  }
});

$("search").addEventListener("input", search);
$("search").addEventListener("focus", search);
$("search").addEventListener("keydown", (event) => {
  if (event.key === "Enter") $("found").querySelector("button")?.click();
  if (event.key === "ArrowDown") $("found").querySelector("button")?.focus();
});
addEventListener("pointerdown", (event) => {
  if (!event.target.closest(".search")) $("found").hidden = true;
});
$("next").addEventListener("click", () => {
  for (const card of [...cards.values()]) {
    if (card.node && !card.leaving && card.item.children) open.add(card.node);
  }
  draw();
  fit(0.7); // still readable; the fit button shows the whole map
});
$("collapse").addEventListener("click", () => {
  open.clear();
  shown.clear();
  choose(null);
  draw();
  fit(0.8);
});
$("in").addEventListener("click", () => zoom(1.3));
$("out").addEventListener("click", () => zoom(1 / 1.3));
$("fit").addEventListener("click", () => fit());
$("as-map").addEventListener("click", () => { view("map"); draw(); });
$("as-list").addEventListener("click", () => view("list"));
$("theme").addEventListener("click", () => {
  const root = document.documentElement;
  const isDark = getComputedStyle(root).colorScheme === "dark"
    || (!root.dataset.theme && matchMedia("(prefers-color-scheme: dark)").matches);
  root.dataset.theme = isDark ? "light" : "dark";
  try {
    localStorage.setItem("theme", root.dataset.theme);
  } catch { /* the choice just isn't remembered */ }
});
try {
  const saved = localStorage.getItem("theme");
  if (saved === "light" || saved === "dark") document.documentElement.dataset.theme = saved;
} catch { /* storage may be blocked */ }

addEventListener("hashchange", start);
start();
