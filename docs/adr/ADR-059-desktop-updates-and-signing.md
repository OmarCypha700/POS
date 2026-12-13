# ADR-059: Desktop auto-update and code signing

**Status:** **Accepted** by the product owner on 8 Dec 2026. Proposed in step 8.0. It details ADR-054 and follows D8-9 and D8-12. **The signing purchase is the owner's decision.**

## Problem
Electron ships a new major version every 8 weeks (ADR-054), so tills must update themselves. Unsigned installers trigger Windows SmartScreen warnings. The free update.electronjs.org service needs a public GitHub repository, which this project doesn't have.

## Decision
- **Squirrel.Windows updates from our own static feed** over HTTPS.
  - Channels: `…/desktop/win32/x64/test/` and `…/stable/`, each with `RELEASES` and the `.nupkg` files.
  - Forge's Squirrel maker uses `remoteReleases` to build delta packages.
  - The feed address is fixed in the app, and Electron's built-in `autoUpdater` is used.
- **The till's behaviour:**
  - checks at start-up and every 4 hours;
  - downloads in the background;
  - **applies only on restart, never during a sale**, showing "Update ready: restart when convenient".
  - Squirrel's first-run lock is respected: there is no check during the first run after install.
- **Your tills use the test channel first.** A bad release is fixed by publishing a newer version that undoes it.
- **Signing options checked** ([Microsoft: code signing options](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options), [Artifact Signing quickstart](https://learn.microsoft.com/en-us/azure/artifact-signing/quickstart)):
  - **Microsoft Artifact Signing** (formerly Trusted Signing) issues public-trust certificates to:
    - organisations in the US, Canada, the EU, the UK, Australia, New Zealand, Japan, South Korea, Singapore, Switzerland, Norway and Israel;
    - individuals in the US and Canada only.

    **Ghana is not on the list**, so this path is closed for a Ghanaian business today.
  - **The remaining path: a standard (OV) or EV code-signing certificate** from a certificate authority, which comes with an identity check of the business and a hardware or cloud key.
  - Prices and the choice of authority are yours. I don't contact vendors.
- **Until signing is bought:** unsigned builds for your own tills only. Auto-update works unsigned.

## Implementation status (step 8.8, 9 Dec 2026)
- **Built as decided:**
  - checks at start-up and every 4 hours;
  - background download;
  - the update applied only when the person restarts (they confirm once more) or at the next start;
  - no check soon after the first run;
  - the feed address fixed in the build, HTTPS only.
- **Detail added:**
  - The channel is each till's own setting (`updates.json` in its data folder, `stable` unless it says `test`), not part of the build. A release tested on `test` is then promoted to `stable` without being rebuilt.
  - `deploy/desktop_feed.py` publishes and promotes. Caddy serves the feed as plain files.
- **Not yet done:** the real update on a test PC, and signing (D8-9).

## Alternatives considered
1. **update.electronjs.org:** free, but it needs a public repository.
2. **electron-updater (electron-builder):** a different packaging tool from the Forge we've accepted.
3. **MSIX and the Microsoft Store:** a different installer model and a Store account. It could be reconsidered later.

## Consequences
- The update feed is just files on the platform's static host, served behind Caddy.
- Signing is a purchase and an identity check that must be done before the first customer installs the app (D8-9).
