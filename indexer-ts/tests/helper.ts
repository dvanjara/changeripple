import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import type { IndexDocument } from "../src/document.ts";
import { indexRepository } from "../src/indexer.ts";

/** Index a small repository given as file contents. */
export function index(
  files: Record<string, string>,
  aliases: Record<string, string> = {},
  unlisted: Record<string, string> = {},
): IndexDocument {
  const root = mkdtempSync(path.join(tmpdir(), "changeripple-test-"));
  try {
    for (const [name, content] of Object.entries({ ...files, ...unlisted })) {
      const target = path.join(root, name);
      mkdirSync(path.dirname(target), { recursive: true });
      writeFileSync(target, content);
    }
    return indexRepository({ root, files: Object.keys(files), aliases });
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

/** Edges as short text: "from kind to", with any barrel files after "via". */
export function edges(document: IndexDocument): string[] {
  return document.edges.map(
    (e) => `${e.from} ${e.kind} ${e.to}${e.via.length > 0 ? ` via ${e.via.join(", ")}` : ""}`,
  );
}
