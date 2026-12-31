import ts from "typescript";
import { expect, test } from "vitest";

import { emptyDocument, SCHEMA_VERSION } from "../src/document.js";

test("an empty document carries the schema version", () => {
  expect(emptyDocument()).toEqual({
    schema_version: SCHEMA_VERSION,
    nodes: [],
    edges: [],
    unresolved: [],
  });
});

test("the pinned TypeScript package exposes the compiler API", () => {
  expect(ts.versionMajorMinor).toBe("6.0");
  expect(ts.createProgram).toBeTypeOf("function");
});
