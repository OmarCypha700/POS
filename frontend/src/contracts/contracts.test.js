import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const original = fileURLToPath(new URL("../../../contracts/sync/", import.meta.url));
const copy = fileURLToPath(new URL("./sync/", import.meta.url));

describe("bundled copies of the shared contracts", () => {
  const files = readdirSync(original).filter((f) => f.endsWith(".schema.json"));

  it("include every sync event schema", () => {
    expect(readdirSync(copy).sort()).toEqual(files.sort());
  });

  it.each(files)("%s matches contracts/sync (run `npm run contracts:sync`)", (file) => {
    expect(JSON.parse(readFileSync(copy + file, "utf8"))).toEqual(
      JSON.parse(readFileSync(original + file, "utf8")),
    );
  });
});
