// @vitest-environment jsdom
/* global document, location, window, setTimeout, HTMLElement */
import { readFileSync } from "node:fs";
import { deflateSync } from "node:zlib";
import { beforeAll, expect, test } from "vitest";
import { codeUrl, FIRST, layOut, readMap, shorten, withRoles } from "../../web/model.js";

const COMMIT = "a".repeat(40);
const pack = (value) => deflateSync(typeof value === "string" ? value : JSON.stringify(value)).toString("base64url");

/** One changed function with `count` functions behind it, and a test behind the first. */
function sample(count, changes = {}) {
  const nodes = [["core", "function", 0, 3, 100, -1, "body changed", 100, 0]];
  for (let n = 1; n <= count; n++) nodes.push([`use${n}`, "function", 0, n, 80, 0, "calls", 100, n === 2 ? 1 : 0]);
  nodes.push(["test_one", "test", 1, 9, 60, 1, "may_call", 60, 0]);
  return {
    v: 1, repo: "o/r", pr: 7, head: COMMIT, base: "b".repeat(40), score: 40, band: "medium", sure: "high",
    total: nodes.length, files: [["app/core.py", "core"], ["tests/test_a.py", "tests"]], nodes, ...changes,
  };
}

test("a good link gives a tree", async () => {
  const map = await readMap(pack(sample(3)));
  expect(map.nodes.map((n) => n.role)).toEqual(["changed", "affected", "untested", "affected", "test"]);
  expect(map.nodes[4].parent).toBe(map.nodes[1]);
  expect(codeUrl(map, map.nodes[1])).toBe(`https://github.com/o/r/blob/${COMMIT}/app/core.py#L1`);
});

test("wrong links are refused", async () => {
  const row = (at, value) => {
    const document = sample(2);
    document.nodes[1][at] = value;
    return document;
  };
  const wrong = [
    "", "%%%", "abcd", "x".repeat(100_001), pack("not json"), pack("null"), pack([]), pack({ v: 1 }),
    pack(sample(2)).slice(0, -20),
    ...[
      sample(2, { repo: "evil.com/a/b" }), sample(2, { repo: "../.." }), sample(2, { repo: "o/.." }),
      sample(2, { head: "main" }), sample(2, { score: 400 }), sample(2, { band: "<b>" }), sample(2, { nodes: [] }),
      sample(2, { total: 1 }), sample(2, { pr: "1" }),
      row(0, { a: 1 }), row(0, "x".repeat(500)), row(2, 9), row(5, 1), row(5, 4), row(5, -2), row(4, 1.5),
      sample(6000),
    ].map(pack),
    pack(" ".repeat(20_000_000)), // small in the link, huge when unpacked
  ];
  for (const data of wrong) await expect(readMap(data), data.slice(0, 40)).rejects.toThrow("damaged or incomplete");
  await expect(readMap(pack({ v: 2 }))).rejects.toThrow("newer version");
});

test("forged paths can't leave the repository, and reordering characters are shown", async () => {
  const at = async (path) => {
    const map = await readMap(pack(sample(1, { files: [[path, "x"], ["t", "t"]] })));
    return [codeUrl(map, map.nodes[0]), map.nodes[0].path];
  };
  expect((await at("../../../evil"))[0]).toBeNull();
  expect((await at("//evil.com"))[0]).toBeNull();
  expect((await at("a b/?x#y"))[0]).toContain("/a%20b/%3Fx%23y#L3");
  expect((await at("a\u202eb"))[1]).toBe("a\ufffdb");
});

test("long lists open in parts, and filters keep the way to what is left", async () => {
  const map = await readMap(pack(sample(30)));
  const [core, first] = map.nodes;
  const all = new Set(map.nodes);
  expect(layOut(map, new Set(), new Map(), all)).toHaveLength(1);
  const cards = layOut(map, new Set([core]), new Map(), all);
  expect(cards).toHaveLength(1 + FIRST + 1);
  expect(cards.at(-1)).toMatchObject({ node: null, left: 30 - FIRST });
  const places = cards.slice(1).map((c) => c.y);
  expect(new Set(places).size).toBe(places.length);
  expect(layOut(map, new Set([core]), new Map([[core, 40]]), all)).toHaveLength(31);
  expect([...withRoles(map, new Set(["test"]))]).toEqual([core, map.nodes.at(-1), first]);
});

test("long names keep their end", () => {
  expect(shorten("short", 10)).toBe("short");
  expect(shorten("POST /api/v1/users/{user_id}", 16)).toBe("POST …/{user_id}");
});

// The whole page, without a real layout

const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const names = () => [...document.querySelectorAll(".card:not([inert]) b")].map((b) => b.textContent);
const go = async (data) => {
  location.hash = data;
  await wait(900);
};

beforeAll(async () => {
  const html = readFileSync(`${import.meta.dirname}/../../web/index.html`, "utf8");
  document.body.innerHTML = html.slice(html.indexOf("<body>") + 6, html.indexOf("</body>"));
  window.matchMedia = globalThis.matchMedia = () => ({ matches: true });
  HTMLElement.prototype.scrollTo = () => undefined;
  await import("../../web/app.js");
});

test("the page opens level by level, finds code and lists files", async () => {
  expect(document.getElementById("welcome").hidden).toBe(false);
  await go(pack(sample(3)));
  expect(names()).toEqual(["core", "use1", "use2", "use3"]);
  document.querySelector('[data-key="n1"]').click();
  await wait(60);
  expect(names()).toContain("test_one");
  expect(document.getElementById("details").textContent).toContain("How the change gets here");
  document.getElementById("collapse").click();
  await wait(60);
  expect(names()).toEqual(["core"]);
  const search = document.getElementById("search");
  search.value = "test_a.py";
  search.dispatchEvent(new window.Event("input"));
  document.querySelector("#found button").click();
  await wait(60);
  expect(names()).toContain("test_one");
  search.value = "";
  document.getElementById("as-list").click();
  expect(document.querySelectorAll("#list .file")).toHaveLength(2);
});

test("names are only ever text", async () => {
  const evil = '<img src=x onerror="window.hit=1"><script>window.hit=1</script>';
  const document_ = sample(2, { files: [[evil, evil], ["t", "t"]] });
  for (const node of document_.nodes) node[0] = evil;
  document_.nodes[1][6] = evil.slice(0, 40);
  await go(pack(document_));
  document.querySelector('[data-key="n1"]').click();
  document.getElementById("as-list").click();
  await wait(60);
  expect(document.getElementById("view").querySelectorAll("img, script")).toHaveLength(0);
  expect(document.getElementById("details").textContent).toContain("<img src=x");
  expect(window.hit).toBeUndefined();
});

test("a damaged link says so and shows no map", async () => {
  await go("damaged");
  expect(document.getElementById("view").hidden).toBe(true);
  expect(document.getElementById("message").textContent).toContain("damaged or incomplete");
});
