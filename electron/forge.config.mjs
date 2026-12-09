/**
 * Packaging for the Windows desktop till (step 7.4). `npm run make` builds:
 *   - out/make/squirrel.windows/x64/*Setup.exe (test installer, unsigned until 7.8),
 *   - out/make/zip/win32/x64/*.zip.
 * The web app itself is the same static bundle as the PWA (frontend/out), copied in as a
 * resource; build it first with `npm run build` in frontend/.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { FusesPlugin } from "@electron-forge/plugin-fuses";
import { FUSES } from "./fuses.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const bundle = path.resolve(here, "..", "frontend", "out");

// Only the app's own code goes into the archive: src/ and package.json.
const KEEP = [/^\/src(\/|$)/, /^\/package\.json$/];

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
      },
    },
    { name: "@electron-forge/maker-zip", platforms: ["win32"] },
  ],
  plugins: [new FusesPlugin(FUSES)],
};
