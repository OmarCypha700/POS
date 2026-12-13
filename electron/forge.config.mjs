/**
 * Packaging for the Windows desktop till (step 7.4). `npm run make` builds:
 *   - out/make/squirrel.windows/x64/*Setup.exe (test installer, unsigned until 7.8),
 *   - out/make/zip/win32/x64/*.zip.
 * The web app itself is the same static bundle as the PWA (frontend/out), copied in as a
 * resource; build it first with `npm run build` in frontend/.
 *
 * Updates (step 8.8, ADR-059): set ACPOS_UPDATE_FEED (the feed's HTTPS base, ".../desktop")
 * when building, and the installed app updates itself from <feed>/win32/x64/<channel>/, the
 * channel being the till's own (stable unless set to test). Without it the build never
 * updates. Every release goes to the test channel first (deploy/desktop_feed.py), so Squirrel
 * builds a small delta package against the test channel's newest release; for the very first
 * release set ACPOS_UPDATE_FIRST_RELEASE=1 (there is nothing to compare with).
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { FusesPlugin } from "@electron-forge/plugin-fuses";
import { FUSES } from "./fuses.mjs";
import updates from "./src/updates.js";

const here = path.dirname(fileURLToPath(import.meta.url));
const bundle = path.resolve(here, "..", "frontend", "out");

// Only the app's own code goes into the archive: src/ and package.json.
const KEEP = [/^\/src(\/|$)/, /^\/package\.json$/];

// Checked now, so a wrong address stops the build instead of shipping a till that can't update.
const feed = updates.buildSettings(process.env);
const firstRelease = process.env.ACPOS_UPDATE_FIRST_RELEASE === "1";

export default {
  packagerConfig: {
    name: "Alfa Calix POS",
    executableName: "alfa-calix-pos",
    appBundleId: "com.alfacalix.pos",
    asar: true,
    extraResource: [bundle],
    ignore: (file) => file !== "" && !KEEP.some((re) => re.test(file.replaceAll("\\", "/"))),
    win32metadata: {
      CompanyName: "Alfa Calix",
      ProductName: "Alfa Calix POS",
      FileDescription: "Alfa Calix POS",
    },
  },
  hooks: {
    // The feed is fixed in the app (ADR-059): written into the copy being packaged only.
    packageAfterCopy: async (_config, buildPath) => {
      if (feed.feed) fs.writeFileSync(path.join(buildPath, "src", "update-feed.json"), JSON.stringify(feed));
    },
    generateAssets: async () => {
      if (!fs.existsSync(path.join(bundle, "index.html"))) {
        throw new Error(`The web app isn't built: run "npm run build" in frontend/ first (${bundle}).`);
      }
    },
  },
  makers: [
    {
      name: "@electron-forge/maker-squirrel",
      platforms: ["win32"],
      config: {
        name: "AlfaCalixPOS",
        setupExe: "AlfaCalixPOS-Setup.exe",
        noMsi: true,
        ...(feed.feed && !firstRelease
          ? { remoteReleases: `${feed.feed}/win32/x64/test/` }
          : {}),
      },
    },
    { name: "@electron-forge/maker-zip", platforms: ["win32"] },
  ],
  plugins: [new FusesPlugin(FUSES)],
};
