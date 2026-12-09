import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { OUTPUT, generate } from "../../../scripts/build-validators.mjs";

describe("compiled event validators (step 7.4)", () => {
  it("are up to date with the schemas (run `npm run contracts:sync`)", () => {
    expect(readFileSync(OUTPUT, "utf8").replace(/\r\n/g, "\n")).toBe(generate());
  });

  it("never compile code at run time", () => {
    const code = readFileSync(OUTPUT, "utf8");
    expect(code).not.toMatch(/new Function|\beval\(/);
  });
});
