// Reads links to the interactive map with the page's own code. Called by the Python tests.
import { readFileSync } from "node:fs";
import process from "node:process";
import { codeUrl, readMap, wayTo } from "../../web/model.js";

const results = [];
for (const data of JSON.parse(readFileSync(0, "utf8"))) {
  try {
    const map = await readMap(data);
    const { repo, pr, head, base, score, band, sure, total } = map;
    const nodes = map.nodes.map((n) => ({
      name: n.name, path: n.path, role: n.role, feature: n.feature, line: n.line,
      way: wayTo(n).map((w) => w.name), url: codeUrl(map, n),
    }));
    results.push({ repo, pr, head, base, score, band, sure, total, nodes });
  } catch (error) {
    results.push({ error: `${error.name}: ${error.message}` });
  }
}
process.stdout.write(JSON.stringify(results));
