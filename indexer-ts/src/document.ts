/** The raw output of this indexer. The Python side validates it and turns links into edges. */

export type NodeKind =
  | "file" | "function" | "method" | "class" | "variable" | "module" | "route" | "page" | "test";

export type EdgeKind =
  | "calls" | "extends" | "references" | "may_call" | "imports" | "handles" | "renders";

export const CONFIDENCE: Record<EdgeKind, number> = {
  calls: 1,
  extends: 1,
  handles: 1,
  renders: 1,
  references: 0.7,
  may_call: 0.6,
  imports: 0.5,
};

export interface GraphNode {
  id: string;
  kind: NodeKind;
  file: string;
  start: number;
  end: number;
  signature_hash: string;
  body_hash: string;
}

export interface Edge {
  from: string;
  to: string;
  kind: EdgeKind;
  file: string;
  line: number;
  confidence: number;
  via: string[];
}

/** An HTTP request or a browser visit, matched later to a route or page in any language. */
export interface Link {
  from: string;
  kind: "http" | "visit";
  method: string;
  /** The URL as far as it is known. Each unknown part is written as `{}`. */
  path: string;
  file: string;
  line: number;
}

/** `text` is raw code. The Python side masks it before it is stored or shown. */
export interface Unresolved {
  file: string;
  line: number;
  text: string;
  reason: string;
}

export interface IndexDocument {
  schema_version: 1;
  nodes: GraphNode[];
  edges: Edge[];
  links: Link[];
  unresolved: Unresolved[];
  /** Calls by outcome. `external` means a library or built-in. */
  stats: { resolved: number; external: number; unresolved: number };
}

export interface Request {
  root: string;
  /** Repository-relative paths. No other file under the root is ever read. */
  files: string[];
  /** Extra import aliases from the repository's settings, such as `@/*` to `src/*`. */
  aliases: Record<string, string>;
}
