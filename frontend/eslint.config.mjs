import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import globals from "globals";

const eslintConfig = defineConfig([
  ...nextVitals,
  // Step 4.10: a name used without being imported or declared is an error (a missing
  // import once reached the browser in step 4.8). Each kind of file gets its own globals.
  {
    files: ["**/*.{js,jsx,mjs}"],
    languageOptions: {
      // Next.js writes process.env.NEXT_PUBLIC_* into the browser bundle at build time.
      globals: { ...globals.browser, process: "readonly" },
    },
    rules: { "no-undef": "error" },
  },
  { files: ["public/sw.js"], languageOptions: { globals: globals.serviceworker } },
  {
    files: ["*.config.{js,mjs}", "scripts/**"],
    languageOptions: { globals: globals.node },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
  ]),
]);

export default eslintConfig;
