# ADR-054: Windows desktop app with Electron

**Status:** **Accepted** by the product owner on 6 Dec 2026. Proposed in step 7.0 from spike S10 ([spikes/S10-printing.md](../spikes/S10-printing.md)).

## Problem
Doc 22 (D7-2, D7-3, D7-5) accepted a Windows desktop till for direct receipt printing and the cash drawer. It has to be fully offline and secure under doc 08 §2. ADR-007 names Electron, ADR-033 a static export, and ADR-034 the same Dexie storage. S10 checked the current Electron release, tooling and APIs.

## Decision
- **Electron 45** (45.6.1 at the time of writing), the newest supported major line. Upgrade at least once per supported window, which means roughly every 2 months. Every upgrade re-runs the security test and the offline test.
- **Electron Forge** for packaging, with the Squirrel.Windows or WiX MSI maker (picked in 7.4). **Unsigned installers for the owner's tests only.**
- **The static export served from `app://`**, through `protocol.handle` with a path check. Never `file://`, never a remote site.
- **Security checklist** (all 20 Electron items reviewed; S10 §4):
  - context isolation, sandbox, no Node integration and `webSecurity` on;
  - a CSP on `app://`;
  - navigation and new windows denied;
  - permission requests denied;
  - `openExternal` only for a fixed list;
  - every IPC handler checks the sender and its arguments;
  - fuses `RunAsNode` and Node options turned off in packaged builds.

  An automated test reads the window settings, the CSP and the IPC list.
- **Preload API:** `window.acposDesktop` with a fixed set of calls only (doc 22 §5.6).
- **Tokens:** `safeStorage` **async** API (Windows DPAPI). The sync API is removed in Electron 46.
- **Local server:** a certificate is accepted only if it matches the fingerprint pinned at setup (`setCertificateVerifyProc`). This is S7 option C.
- **Printing:** silent driver printing with `webContents.print`, and raw ESC/POS to network printers with Node's `net`. Neither needs a native module (ADR-053).
- **No auto-update in Phase 7.** It comes in Phase 8, together with code signing.

## Alternatives considered
1. **electron-builder:** capable, but community-maintained. Forge is the Electron project's own and is recommended for signing.
2. **Tauri or another shell:** would mean a different webview per OS and new tooling. Electron is already the accepted path (ADR-007).
3. **A browser kiosk with a local print helper service:** two programs to install and update, and no fewer moving parts.
4. **Waiting for code signing before any build:** blocks testing for a cost decision that isn't needed until customers.

## Consequences
- New frontend-side tooling: Electron and Forge (download needs the owner's yes, in 7.4).
- Windows shows warnings for unsigned test builds. Before customers there's a signing decision: Azure Artifact Signing, if Ghana is eligible, or an EV certificate (S10 §7).
- The 8-week Electron cadence makes Phase 8 auto-update a prerequisite for shipping the desktop app to customers.
