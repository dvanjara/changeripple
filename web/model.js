// Reads the map from a link and lays it out. No page access here, so it can be tested alone.
// The link can come from anyone: every field is checked, and names are only ever shown as text.
// The format is written by backend/changeripple/report/map_link.py. Old comments keep their
// links, so older versions of it must stay readable.

const MAX_LINK = 100_000;
const MAX_BYTES = 3_000_000;
const MAX_NODES = 5_000;
const REPOSITORY = /^[A-Za-z0-9-]{1,39}\/(?!\.{1,2}$)[A-Za-z0-9._-]{1,100}$/;
const COMMIT = /^[0-9a-f]{40,64}$/;
// Characters that are invisible or can reorder the text around them
const UNSEEN = /[\p{Cc}\u202a-\u202e\u2066-\u2069\u200e\u200f\u061c]/gu;

export class LinkError extends Error {}

function check(isRight) {
  if (!isRight) throw new LinkError("This link is damaged or incomplete.");
}

function text(value, limit = 400) {
  check(typeof value === "string" && value.length <= limit);
  return value.replace(UNSEEN, "\ufffd");
}

function whole(value, low, high) {
  check(Number.isInteger(value) && value >= low && value <= high);
  return value;
}

async function unpack(data) {
  check(data.length <= MAX_LINK && /^[A-Za-z0-9_-]+$/.test(data));
  let bytes;
  try {
    const binary = atob(data.replaceAll("-", "+").replaceAll("_", "/"));
    bytes = Uint8Array.from(binary, (c) => c.charCodeAt(0));
  } catch {
    check(false);
  }
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let json = "";
  let size = 0;
  try {
    const reader = new Response(bytes).body.pipeThrough(new DecompressionStream("deflate")).getReader();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.length;
      if (size > MAX_BYTES) {
        // A few bytes can unpack to gigabytes, so stop early.
        await reader.cancel();
        break;
      }
      json += decoder.decode(value, { stream: true });
    }
    json += decoder.decode();
  } catch {
    check(false);
  }
  check(size <= MAX_BYTES);
  try {
    return JSON.parse(json);
  } catch {
    return check(false);
  }
}

export function roleOf(node) {
  if (node.kind === "test") return "test";
  if (node.parent === null) return "changed";
  return node.untested ? "untested" : "affected";
}

/** The part of a link after the `#`, as a checked map. */
export async function readMap(data) {
  const raw = await unpack(data);
  check(raw !== null && typeof raw === "object");
  if (Number.isInteger(raw.v) && raw.v > 1) {
    throw new LinkError("This link was made by a newer version. Reload the page to update it.");
  }
  check(raw.v === 1 && REPOSITORY.test(raw.repo));
  check(COMMIT.test(raw.head) && COMMIT.test(raw.base));
  check(Array.isArray(raw.files) && Array.isArray(raw.nodes));
  check(raw.nodes.length > 0 && raw.nodes.length <= MAX_NODES);
  check(raw.files.length <= raw.nodes.length);
  const hasScore = raw.score !== null;
  check(!hasScore || ["low", "medium", "high"].includes(raw.band));
  check(["low", "medium", "high"].includes(raw.sure));

  const files = raw.files.map((file) => {
    check(Array.isArray(file) && file.length === 2);
    return { path: text(file[0]), feature: text(file[1]) };
  });
  const nodes = [];
  raw.nodes.forEach((row, id) => {
    check(Array.isArray(row) && row.length === 9);
    const [name, kind, file, line, strength, parent, via, sure, untested] = row;
    // A parent always comes first, so there can be no circles.
    const from = whole(parent, -1, id - 1);
    const node = {
      id,
      name: text(name),
      kind: text(kind, 20),
      ...files[whole(file, 0, files.length - 1)],
      line: whole(line, 0, 10_000_000),
      strength: whole(strength, 0, 100),
      parent: from < 0 ? null : nodes[from],
      via: text(via, 40),
      sure: whole(sure, 0, 100),
      untested: untested === 1,
      depth: from < 0 ? 0 : nodes[from].depth + 1,
      children: [],
    };
    node.role = roleOf(node);
    node.parent?.children.push(node);
    nodes.push(node);
  });
  return {
    repo: raw.repo,
    pr: whole(raw.pr, 0, 1_000_000_000),
    head: raw.head,
    base: raw.base,
    score: hasScore ? whole(raw.score, 0, 100) : null,
    band: hasScore ? raw.band : null,
    sure: raw.sure,
    total: whole(raw.total, nodes.length, 10_000_000),
    nodes,
    roots: nodes.filter((n) => n.parent === null),
  };
}

/** Only ever an address on github.com, whatever the link says. */
export function codeUrl(map, node) {
  const commit = node.via === "deleted" ? map.base : map.head;
  const path = node.path.split("/").map(encodeURIComponent);
  if (path.some((part) => part === "" || part === "." || part === "..")) return null;
  return `https://github.com/${map.repo}/blob/${commit}/${path.join("/")}#L${node.line}`;
}

export const pullUrl = (map) => `https://github.com/${map.repo}/pull/${map.pr}`;

/** Cut from the middle, because the end of a route or a path says the most. */
export function shorten(name, limit) {
  const letters = [...name];
  if (letters.length <= limit) return name;
  const start = Math.floor((limit - 1) / 3);
  return `${letters.slice(0, start).join("")}…${letters.slice(start + 1 - limit).join("")}`;
}

/** The way from the changed code to this node, both included. */
export function wayTo(node) {
  const way = [];
  for (let at = node; at; at = at.parent) way.unshift(at);
  return way;
}

/** Everything the change reaches through this node. */
export function behind(node) {
  const found = [];
  const waiting = [...node.children];
  while (waiting.length) {
    const next = waiting.pop();
    found.push(next);
    waiting.push(...next.children);
  }
  return found;
}

/** Nodes with one of these roles, and those on the way to them. */
export function withRoles(map, roles) {
  const kept = new Set(map.roots);
  for (const node of map.nodes) {
    if (!roles.has(node.role)) continue;
    for (let at = node; at && !kept.has(at); at = at.parent) kept.add(at);
  }
  return kept;
}

export const FIRST = 8;
export const SIZE = { card: 304, height: 58, column: 396, row: 72, gap: 18 };

/**
 * The cards to show and their places. `open` holds the open nodes, `shown` how many children a
 * node shows, and `kept` the nodes that the filters allow.
 */
export function layOut(map, open, shown, kept) {
  const cards = [];
  let y = 0;
  const add = (node, parent) => {
    const children = node.children.filter((c) => kept.has(c));
    const isOpen = open.has(node) && children.length > 0;
    const card = { key: `n${node.id}`, node, parent, children: children.length, isOpen };
    card.x = node.depth * SIZE.column;
    cards.push(card);
    if (!isOpen) {
      card.y = y;
      y += SIZE.row;
      return card;
    }
    const limit = shown.get(node) ?? FIRST;
    // Never hide a single one behind a button that takes the same space.
    const some = children.length <= limit + 1 ? children : children.slice(0, limit);
    const placed = some.map((child) => add(child, card));
    if (some.length < children.length) {
      const more = { key: `m${node.id}`, node: null, of: node, parent: card, x: card.x + SIZE.column, y };
      more.left = children.length - some.length;
      y += SIZE.row;
      cards.push(more);
      placed.push(more);
    }
    card.y = (placed[0].y + placed.at(-1).y) / 2;
    y += SIZE.gap;
    return card;
  };
  for (const root of map.roots) {
    add(root, null);
    y += SIZE.gap;
  }
  return cards;
}
