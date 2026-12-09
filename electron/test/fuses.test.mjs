/**
 * The installed app's fuses, read back from the packaged binary (after `npm run package` or
 * `npm run make`). Skipped when nothing has been packaged yet.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { FuseState, FuseV1Options, getCurrentFuseWire } from "@electron/fuses";
import { FUSES } from "../fuses.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const exe = path.join(here, "..", "out", "Alfa Calix POS-win32-x64", "alfa-calix-pos.exe");

describe("fuses", () => {
  it("are set as doc 08 asks", () => {
    assert.equal(FUSES[FuseV1Options.RunAsNode], false);
    assert.equal(FUSES[FuseV1Options.EnableNodeOptionsEnvironmentVariable], false);
    assert.equal(FUSES[FuseV1Options.EnableNodeCliInspectArguments], false);
    assert.equal(FUSES[FuseV1Options.EnableCookieEncryption], true);
    assert.equal(FUSES[FuseV1Options.EnableEmbeddedAsarIntegrityValidation], true);
    assert.equal(FUSES[FuseV1Options.OnlyLoadAppFromAsar], true);
    assert.equal(FUSES[FuseV1Options.GrantFileProtocolExtraPrivileges], false);
  });

  it("are flipped in the packaged app", { skip: !fs.existsSync(exe) && "not packaged yet" }, async () => {
    const wire = await getCurrentFuseWire(exe);
    for (const [option, wanted] of Object.entries(FUSES)) {
      if (option === "version") continue;
      const expected = wanted ? FuseState.ENABLE : FuseState.DISABLE;
      assert.equal(wire[option], expected, `fuse ${FuseV1Options[option]}`);
    }
  });
});
