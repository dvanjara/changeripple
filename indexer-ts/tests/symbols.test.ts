import { expect, test } from "vitest";

import { edges, index } from "./helper.ts";

function links(files: Record<string, string>): string[] {
  return index(files).links.map((l) => `${l.from} ${l.kind} ${l.method} ${l.path}`);
}

test("components, callbacks and props", () => {
  expect(edges(index({
    "Button.tsx": "export const Button = (p: { onClick: () => void }) => <button onClick={p.onClick} />;",
    "Page.tsx": `import { Button } from "./Button";
      function save() {}
      export default function Page() { return <Button onClick={save} />; }`,
  }))).toEqual([
    "Page.tsx#Page:function calls Button.tsx#Button:function",
    "Page.tsx#Page:function references Page.tsx#save:function",
  ]);
});

test("classes, inheritance and interface calls", () => {
  expect(edges(index({
    "store.ts": `export interface Store { save(): void }
      export class Disk implements Store { save() { this.flush(); } flush() {} }
      export class FastDisk extends Disk { save() {} }`,
    "use.ts": `import type { Store } from "./store"; import { Disk } from "./store";
      export function viaInterface(store: Store) { store.save(); }
      export function direct() { new Disk().save(); }`,
  }))).toEqual([
    "store.ts#Disk.save:method calls store.ts#Disk.flush:method",
    "store.ts#Disk:class extends store.ts#Store:class",
    "store.ts#FastDisk:class extends store.ts#Disk:class",
    "use.ts#direct:function calls store.ts#Disk.save:method",
    "use.ts#direct:function calls store.ts#Disk:class",
    "use.ts#direct:function may_call store.ts#FastDisk.save:method",
    "use.ts#viaInterface:function may_call store.ts#Disk.save:method",
    "use.ts#viaInterface:function may_call store.ts#FastDisk.save:method",
    "use.ts#viaInterface:function references store.ts#Store:class",
  ]);
});

test("methods of exported objects are separate symbols", () => {
  expect(edges(index({
    "api.ts": "export const api = { list: () => 1, remove() { return 2; } };",
    "use.ts": `import { api } from "./api"; export function run() { api.list(); }`,
  }))).toEqual([
    "use.ts#run:function calls api.ts#api.list:method",
    "use.ts#run:function references api.ts#api:variable",
  ]);
});

test("a call on an unknown value is reported only if the repo has such a method", () => {
  const document = index({
    "a.ts": `export class Cart { checkout() {} }
      export function run(x: any) { x.checkout(); x.toFixed(); }`,
  });

  expect(document.unresolved.map((u) => u.text)).toEqual(["x.checkout"]);
  expect(document.stats).toEqual({ resolved: 0, external: 1, unresolved: 1 });
});

test("requests made with fetch, Axios, generated clients and constants", () => {
  expect(links({
    "config.ts": `export const API = "/api/v1"; export const urls = { users: "/users" } as const;`,
    "use.ts": `import axios from "axios"; import { client } from "./gen"; import { API, urls } from "./config";
      const host = import.meta.env.VITE_URL;
      export const a = (id: string) => fetch(\`\${host}\${API}/items/\${id}?full=1\`);
      export const b = () => fetch("https://example.com/api/x", { method: "POST" });
      export const c = () => axios.put(API + urls.users);
      export const d = () => (client ?? client).delete({ ...{}, url: "/items/{id}" });
      export const e = () => client.request({ method: "PATCH", url: "/items" });
      export const f = () => new Map([["/x", 1]]).get("/x");`,
  })).toEqual([
    "use.ts#a:function http GET /api/v1/items/{}",
    "use.ts#b:function http POST /api/x",
    "use.ts#c:function http PUT /api/v1/users",
    "use.ts#d:function http DELETE /items/{id}",
    "use.ts#e:function http PATCH /items",
  ]);
});

test("Express routes with nested router prefixes", () => {
  const document = index({
    "app.js": `const express = require("express"); const items = require("./items");
      const app = express();
      app.use("/api", items);
      app.get("/health", (req, res) => check(res));
      function check(res) { res.send("ok"); }`,
    "items.js": `const { Router } = require("express");
      const auth = (req, res, next) => next();
      const router = Router();
      function list() {} function create() {}
      router.get("/items/:id", auth, list);
      router.route("/items").post(create);
      module.exports = router;`,
  });

  expect(edges(document).filter((e) => e.includes(":route"))).toEqual([
    "app.js#GET /health:route calls app.js#check:function",
    "items.js#GET /api/items/{id}:route handles items.js#auth:function",
    "items.js#GET /api/items/{id}:route handles items.js#list:function",
    "items.js#POST /api/items:route handles items.js#create:function",
  ]);
  expect(document.links).toEqual([]);
});

test("TanStack pages show their component and its layouts", () => {
  const document = index({
    "routes/__root.tsx": `import { createRootRoute } from "@tanstack/react-router";
      export const Route = createRootRoute({ component: Shell }); function Shell() { return null; }`,
    "routes/_layout.tsx": `import { createFileRoute } from "@tanstack/react-router";
      export const Route = createFileRoute("/_layout")({ component: Layout });
      function Layout() { return null; }`,
    "routes/_layout/items.$id.tsx": `import { createFileRoute } from "@tanstack/react-router";
      export const Route = createFileRoute("/_layout/items/$id")({ component: Item });
      function Item() { return null; }`,
  });

  expect(document.nodes.filter((n) => n.kind === "page").map((n) => n.id)).toEqual([
    "routes/_layout/items.$id.tsx#/items/{id}:page",
  ]);
  expect(edges(document).filter((e) => e.includes("renders")).map((e) => e.split(" ").at(-1))).toEqual([
    "routes/__root.tsx#Shell:function",
    "routes/_layout.tsx#Layout:function",
    "routes/_layout/items.$id.tsx#Item:function",
  ]);
});

test("tests, describe blocks, hooks and renamed test functions", () => {
  const document = index({
    "login.ts": "export async function login(page: any) { await page.goto('/login'); }",
    "items.spec.ts": `import { test, test as setup } from "@playwright/test"; import { login } from "./login";
      test("opens", async ({ page }) => { await page.goto("/items"); });
      test.describe("Manage", () => {
        test.beforeEach(async ({ page }) => { await login(page); });
        test("adds", async () => {});
        test.describe("Edit", () => { test.skip("saves", async () => {}); });
      });
      setup("prepares", async () => {});`,
  });

  expect(document.nodes.filter((n) => n.kind === "test").map((n) => n.id)).toEqual([
    "items.spec.ts#Manage > Edit > saves:test",
    "items.spec.ts#Manage > adds:test",
    "items.spec.ts#opens:test",
    "items.spec.ts#prepares:test",
  ]);
  expect(edges(document)).toEqual([
    "items.spec.ts#Manage > Edit > saves:test calls login.ts#login:function",
    "items.spec.ts#Manage > adds:test calls login.ts#login:function",
  ]);
  expect(document.links.map((l) => `${l.from} ${l.path}`)).toEqual([
    "items.spec.ts#opens:test /items", "login.ts#login:function /login",
  ]);
});

test("Vitest suites with test.each and global names", () => {
  const document = index({
    "sum.ts": "export function sum() { return 1; }",
    "sum.test.ts": `import { sum } from "./sum";
      describe("sum", () => { it.each([1, 2])("adds %i", () => { sum(); }); });`,
  });

  expect(edges(document)).toEqual(["sum.test.ts#sum > adds %i:test calls sum.ts#sum:function"]);
});

test("comments and formatting don't change hashes, but code does", () => {
  const hashes = (code: string): string[] => {
    const node = index({ "a.ts": code }).nodes.find((n) => n.id === "a.ts#f:function");
    return [node?.signature_hash ?? "", node?.body_hash ?? ""];
  };
  const before = hashes("export function f(a: number) { return g(a, 'x'); }");
  const formatted = hashes(`/** Docs */
    export function f(
      a: number,
    ) {
      // note
      return g(
        a,
        "x",
      )
    }`);
  const body = hashes("export function f(a: number) { return g(a, 'y'); }");
  const signature = hashes("export function f(a: string) { return g(a, 'x'); }");

  expect(formatted).toEqual(before);
  expect(body[0]).toBe(before[0]);
  expect(body[1]).not.toBe(before[1]);
  expect(signature[0]).not.toBe(before[0]);
  expect(signature[1]).toBe(before[1]);
});

test("changing a method doesn't change its class or the module", () => {
  const hash = (code: string, id: string): string | undefined =>
    index({ "a.ts": code }).nodes.find((n) => n.id === id)?.body_hash;
  const before = "export class A { x = 1; m() { return 1; } }";
  const after = "export class A { x = 1; m() { return 2; } }";

  expect(hash(after, "a.ts#A.m:method")).not.toBe(hash(before, "a.ts#A.m:method"));
  expect(hash(after, "a.ts#A:class")).toBe(hash(before, "a.ts#A:class"));
  expect(hash(after, "a.ts#:module")).toBe(hash(before, "a.ts#:module"));
});
