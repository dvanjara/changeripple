// Read a JSON list of diagrams, and say for each what Mermaid's own parser finds in it.
import { readFileSync } from "node:fs";
import process from "node:process";

import { JSDOM } from "jsdom";

// Mermaid cleans labels with DOMPurify, which needs a browser's window.
const { window } = new JSDOM("");
globalThis.window = window;
globalThis.document = window.document;
const { default: mermaid } = await import("mermaid");

const results = [];
for (const text of JSON.parse(readFileSync(0, "utf8"))) {
  try {
    await mermaid.parse(text); // also loads the diagram types
    const { db } = await mermaid.mermaidAPI.getDiagramFromText(text);
    const nodes = [...db.getVertices().values()];
    results.push({
      labels: nodes.map((node) => node.text),
      groups: db.getSubGraphs().map((group) => group.title),
      edges: db.getEdges().map((edge) => [edge.start, edge.end, edge.stroke]),
      links: nodes.filter((node) => node.link || node.haveCallback).length,
    });
  } catch (error) {
    results.push({ error: String(error) });
  }
}
process.stdout.write(JSON.stringify(results));
