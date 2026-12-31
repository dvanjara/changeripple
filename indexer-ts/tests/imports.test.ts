import { expect, test } from "vitest";

import { edges, index } from "./helper.ts";

const DISCOUNT = `
  export function calculateDiscount(price: number) { return price * 0.9; }
  export function unrelated() { return 1; }
`;
const USE = "src/use.ts#total:function";
const TARGET = "src/pricing/discount.ts#calculateDiscount:function";

test.each([
  ["named", `import { calculateDiscount } from "./pricing/discount";
     export function total() { return calculateDiscount(1); }`],
  ["renamed", `import { calculateDiscount as gd } from "./pricing/discount";
     export function total() { return gd(1); }`],
  ["namespace", `import * as pricing from "./pricing/discount";
     export function total() { return pricing.calculateDiscount(1); }`],
  ["with a .js extension", `import { calculateDiscount } from "./pricing/discount.js";
     export function total() { return calculateDiscount(1); }`],
  ["dynamic", `export async function total() {
     const { calculateDiscount } = await import("./pricing/discount");
     return calculateDiscount(1); }`],
])("%s import", (_, use) => {
  const document = index({ "src/pricing/discount.ts": DISCOUNT, "src/use.ts": use });

  expect(edges(document)).toContain(`${USE} calls ${TARGET}`);
  expect(edges(document).filter((e) => e.includes("unrelated"))).toEqual([]);
  expect(document.unresolved).toEqual([]);
});

test("default imports, named and anonymous", () => {
  expect(edges(index({
    "a.ts": "export default function save() {}",
    "b.ts": "export default () => 1;",
    "c.ts": "const remove = () => 1; export default remove;",
    "use.ts": `import s from "./a"; import b from "./b"; import c from "./c";
      export function run() { s(); b(); c(); }`,
  }))).toEqual([
    "use.ts#run:function calls a.ts#save:function",
    "use.ts#run:function calls b.ts#default:function",
    "use.ts#run:function calls c.ts#remove:function",
  ]);
});

test("a renamed export through a barrel resolves to the original definition", () => {
  expect(edges(index({
    "src/pricing/discount.ts": DISCOUNT,
    "src/pricing/index.ts": `export { calculateDiscount as getDiscount } from "./discount";`,
    "src/use.ts": `import { getDiscount as gd } from "./pricing";
      export function total() { return gd(1); }`,
  }))).toEqual([`${USE} calls ${TARGET} via src/pricing/index.ts`]);
});

test("nested barrels and `export *` record every file passed through", () => {
  expect(edges(index({
    "src/pricing/discount.ts": DISCOUNT,
    "src/pricing/index.ts": `export * from "./discount";`,
    "src/index.ts": `export * from "./pricing";`,
    "src/use.ts": `import { calculateDiscount } from ".";
      export function total() { return calculateDiscount(1); }`,
  }))).toEqual([`${USE} calls ${TARGET} via src/index.ts, src/pricing/index.ts`]);
});

test("a barrel that imports and then exports", () => {
  expect(edges(index({
    "src/pricing/discount.ts": DISCOUNT,
    "src/index.ts": `import { calculateDiscount } from "./pricing/discount";
      export { calculateDiscount as cheap };`,
    "src/use.ts": `import { cheap } from "./index";
      export function total() { return cheap(1); }`,
  }))).toContain(`${USE} calls ${TARGET} via src/index.ts`);
});

test("changing one function behind a barrel doesn't reach users of its other functions", () => {
  const found = edges(index({
    "src/pricing/discount.ts": DISCOUNT,
    "src/pricing/index.ts": `export * from "./discount";`,
    "src/use.ts": `import { unrelated } from "./pricing";
      export function total() { return unrelated(); }`,
  }));

  expect(found).toEqual([
    `${USE} calls src/pricing/discount.ts#unrelated:function via src/pricing/index.ts`,
  ]);
});

test.each([
  ["object", `module.exports = { save };`, `const { save } = require("./lib");`, "save()"],
  ["renamed", `module.exports = { save };`, `const { save: s } = require("./lib");`, "s()"],
  ["whole module", `module.exports = { save };`, `const lib = require("./lib");`, "lib.save()"],
  ["exports.name", `exports.save = save;`, `const { save } = require("./lib");`, "save()"],
  ["single function", `module.exports = save;`, `const lib = require("./lib");`, "lib()"],
])("CommonJS: %s", (_, exported, imported, call) => {
  const document = index({
    "lib.js": `function save() { return 1; }\n${exported}`,
    "use.js": `${imported}\nfunction run() { return ${call}; }`,
  });

  expect(edges(document).filter((e) => e.startsWith("use.js#run"))).toEqual([
    "use.js#run:function calls lib.js#save:function",
  ]);
  expect(edges(document).filter((e) => e.startsWith("use.js#:module"))).toEqual([]);
});

test("an inline CommonJS export is a function of its own", () => {
  expect(edges(index({
    "lib.js": `exports.save = function () { return 1; };`,
    "use.js": `const lib = require("./lib"); function run() { return lib.save(); }`,
  }))).toEqual(["use.js#run:function calls lib.js#save:function"]);
});

test("an import without a resolved symbol becomes a file-level edge", () => {
  expect(edges(index({ "setup.ts": "console.log(1);", "main.ts": `import "./setup";` })))
    .toEqual(["main.ts#:module imports setup.ts#:module"]);
});

test("path aliases from tsconfig, extended configs, Vite, Webpack and settings", () => {
  const lib = "export function save() {}";
  const use = `import { save } from "@/lib"; export function run() { save(); }`;
  const expected = ["web/src/use.ts#run:function calls web/src/lib.ts#save:function"];
  const files = { "web/src/lib.ts": lib, "web/src/use.ts": use };
  const paths = `{ /* comment */ "compilerOptions": { "paths": { "@/*": ["./src/*"] } } }`;

  expect(edges(index({ ...files, "web/tsconfig.json": paths }))).toEqual(expected);
  expect(edges(index({
    ...files, "web/base.json": paths, "web/tsconfig.json": `{ "extends": "./base.json" }`,
  }))).toEqual(expected);
  expect(edges(index({
    ...files,
    "web/tsconfig.json": `{ "compilerOptions": { "baseUrl": "src", "paths": { "@/*": ["*"] } } }`,
  }))).toEqual(expected);
  for (const alias of [
    `{ "@": path.resolve(__dirname, "./src") }`,
    `{ "@": fileURLToPath(new URL("./src", import.meta.url)) }`,
    `[{ find: "@", replacement: "/src" }]`,
  ]) {
    expect(edges(index({
      ...files, "web/vite.config.ts": `export default { resolve: { alias: ${alias} } };`,
    })).filter((e) => e.startsWith("web/src"))).toEqual(expected);
  }
  expect(edges(index({
    ...files,
    "web/webpack.config.js": `module.exports = { resolve: { alias: { "@": path.join(__dirname, "src") } } };`,
  })).filter((e) => e.startsWith("web/src"))).toEqual(expected);
  expect(edges(index(files, { "@/*": "web/src/*" }))).toEqual(expected);
});

test("project references lead to the config that includes the file", () => {
  expect(edges(index({
    "tsconfig.json": `{ "files": [], "references": [{ "path": "./tsconfig.app.json" }] }`,
    "tsconfig.app.json": `{ "compilerOptions": { "paths": { "~/*": ["./src/*"] } }, "include": ["src"] }`,
    "src/lib.ts": "export function save() {}",
    "src/use.ts": `import { save } from "~/lib"; export function run() { save(); }`,
  }))).toEqual(["src/use.ts#run:function calls src/lib.ts#save:function"]);
});

test("broken imports, dynamic calls and dynamic imports are reported", () => {
  const document = index({
    "a.css": "",
    "use.ts": `import { x } from "./missing";
      import "./a.css";
      import react from "react";
      const handlers = { save() {} };
      export function run(name: string) { handlers[name](); import(name); x(); react.memo(1); }`,
  });

  expect(document.unresolved.map((u) => `${String(u.line)} ${u.reason}`)).toEqual([
    "1 module not found", "5 dynamic", "5 dynamic import",
  ]);
});

test("an import of a name that no longer exists is reported", () => {
  const document = index({
    "a.ts": "export const one = 1;",
    "b.ts": `export * from "./a"; export * from "library";`,
    "use.ts": `import { one, two } from "./a"; import { one as x } from "./b"; export const y = [one, two, x];`,
  });

  expect(document.unresolved.map((u) => `${u.text}: ${u.reason}`)).toEqual(["two: name not found"]);
});

test("files that weren't listed are never read", () => {
  const document = index(
    { "use.ts": `import { save } from "./private"; export function run() { save(); }` },
    {},
    { "private.ts": "export function save() {}" },
  );

  expect(document.nodes.map((n) => n.file)).not.toContain("private.ts");
  expect(document.edges).toEqual([]);
  expect(document.unresolved.map((u) => u.reason)).toEqual(["module not found"]);
});
