// For the interactive map in web/, which runs in a browser and has no packages of its own.
import js from "@eslint/js";
import { defineConfig } from "eslint/config";

const names = [
  "addEventListener", "atob", "console", "DecompressionStream", "document", "getComputedStyle",
  "localStorage", "location", "matchMedia", "performance", "requestAnimationFrame", "Response",
  "setTimeout", "TextDecoder",
];

export default defineConfig([
  js.configs.recommended,
  { languageOptions: { globals: Object.fromEntries(names.map((name) => [name, "readonly"])) } },
]);
