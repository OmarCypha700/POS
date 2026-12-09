/**
 * The Electron fuses the installed app is built with (doc 08 §2, ADR-054). Used by
 * forge.config.mjs to flip them, and by test/fuses.test.mjs to check the packaged binary.
 */
import { FuseV1Options, FuseVersion } from "@electron/fuses";

export const FUSES = {
  version: FuseVersion.V1,
  // No "run as plain Node" (ELECTRON_RUN_AS_NODE), no NODE_OPTIONS, no --inspect.
  [FuseV1Options.RunAsNode]: false,
  [FuseV1Options.EnableNodeOptionsEnvironmentVariable]: false,
  [FuseV1Options.EnableNodeCliInspectArguments]: false,
  // Cookies and local storage encrypted with the Windows account's key.
  [FuseV1Options.EnableCookieEncryption]: true,
  // The app's code only from its own signed-off archive, checked on start.
  [FuseV1Options.EnableEmbeddedAsarIntegrityValidation]: true,
  [FuseV1Options.OnlyLoadAppFromAsar]: true,
  // file:// gets no extra powers (the app uses app://).
  [FuseV1Options.GrantFileProtocolExtraPrivileges]: false,
};
