// Copies the shared sync event schemas from ../contracts/sync into src/contracts/sync so the
// app bundle can import them (Turbopack does not bundle files outside frontend/).
// Run after changing a schema: `npm run contracts:sync`. A Vitest test fails if the copies
// drift from the originals (src/contracts/contracts.test.js).
import { copyFileSync, mkdirSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const source = join(here, "..", "..", "contracts", "sync");
const target = join(here, "..", "src", "contracts", "sync");

mkdirSync(target, { recursive: true });
for (const file of readdirSync(source).filter((f) => f.endsWith(".schema.json"))) {
  copyFileSync(join(source, file), join(target, file));
  console.log(`copied ${file}`);
}
