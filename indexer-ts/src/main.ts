/** Reads a JSON request on standard input and writes the index document to standard output. */
import { readFileSync, writeSync } from "node:fs";

import type { Request } from "./document.ts";
import { indexRepository } from "./indexer.ts";

const request = JSON.parse(readFileSync(0, "utf8")) as Request;
const output = Buffer.from(JSON.stringify(indexRepository(request)));
for (let written = 0; written < output.length; ) {
  written += writeSync(1, output, written);
}
