import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

export default defineConfig({
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.js", "scripts/**/*.test.mjs"],
    // Installed before any test module is imported: Dexie reads the global indexedDB when
    // it is first imported.
    setupFiles: ["fake-indexeddb/auto"],
  },
});
