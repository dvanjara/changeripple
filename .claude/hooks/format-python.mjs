// After Claude edits a Python file in this project, format it with the locked Ruff version.
import { spawnSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

const root = path.resolve(import.meta.dirname, "../..");
const file = JSON.parse(readFileSync(0, "utf8")).tool_input?.file_path;
const venv = path.join(root, "backend", ".venv");
const ruff = [path.join(venv, "Scripts", "ruff.exe"), path.join(venv, "bin", "ruff")].find(existsSync);

if (file && ruff) {
  const relative = path.relative(root, path.resolve(file));
  const inside = !relative.startsWith("..") && !path.isAbsolute(relative);
  // Fixtures are exact inputs for tests, so they are never reformatted.
  if (inside && relative.endsWith(".py") && !relative.startsWith("fixtures")) {
    const result = spawnSync(ruff, ["format", path.resolve(file)], { encoding: "utf8" });
    if (result.status !== 0) {
      process.stderr.write(result.stderr || "ruff format failed");
      process.exit(2);
    }
  }
}
