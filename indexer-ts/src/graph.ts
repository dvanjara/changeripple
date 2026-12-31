import type ts from "typescript";

import { CONFIDENCE } from "./document.ts";
import type { Edge, EdgeKind, GraphNode, NodeKind } from "./document.ts";
import { lineOf } from "./syntax.ts";

export class Graph {
  readonly nodes = new Map<string, GraphNode>();
  readonly #edges = new Map<string, Edge>();

  node(
    file: string,
    name: string,
    kind: NodeKind,
    at: ts.Node | undefined,
    hashes: { signature: string; body: string } = { signature: "", body: "" },
  ): string {
    let id = `${file}#${name}:${kind}`;
    for (let copy = 2; this.nodes.has(id); copy++) id = `${file}#${name}~${String(copy)}:${kind}`;
    this.nodes.set(id, {
      id, kind, file,
      start: at ? lineOf(at) : 1,
      end: at ? lineOf(at, true) : 1,
      signature_hash: hashes.signature,
      body_hash: hashes.body,
    });
    return id;
  }

  /** Keep one edge per pair of nodes: the most certain one, at its first line. */
  edge(from: string, to: string, kind: EdgeKind, at: ts.Node, via: string[] = []): void {
    if (from === to) return;
    const file = this.nodes.get(from)?.file ?? "";
    const line = lineOf(at);
    const key = `${from}\n${to}`;
    const known = this.#edges.get(key);
    if (known && known.confidence >= CONFIDENCE[kind]) return;
    this.#edges.set(key, { from, to, kind, file, line, confidence: CONFIDENCE[kind], via });
  }

  edges(): Edge[] {
    return [...this.#edges.values()].sort(
      (a, b) => compare(a.from, b.from) || compare(a.to, b.to),
    );
  }
}

export function compare(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}
