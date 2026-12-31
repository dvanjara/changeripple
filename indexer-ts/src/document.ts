/** Version of the JSON document shared by all language indexers (PLAN.md, section 6). */
export const SCHEMA_VERSION = 1;

export interface IndexDocument {
  schema_version: typeof SCHEMA_VERSION;
  nodes: unknown[];
  edges: unknown[];
  unresolved: unknown[];
}

export function emptyDocument(): IndexDocument {
  return { schema_version: SCHEMA_VERSION, nodes: [], edges: [], unresolved: [] };
}
