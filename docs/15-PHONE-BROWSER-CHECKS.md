# 15 — Phone Browser Checks (Phase 3.8, finishes spike S2)

**Why:** everything so far was tested in desktop Chromium. Shops will sell from phones. This checklist confirms on **real devices** that offline sales are kept safely, sync once, and that receipts can be shared. It also confirms the 3.6 done-when, "Share works on Android Chrome".

**Who:** the product owner, or anyone with the phones. It takes about 20 minutes per phone. No developer tools are needed: **Settings → This device** shows the technical checks.

## 1. Phones to test

| Priority | Device | Browser |
|---|---|---|
| 1 | A typical low-cost Android phone used by target shops | Chrome, **installed** as an app (Install app / Add to Home screen) |
| 2 | The same phone | Chrome, **not installed** (ordinary tab) |
| 3 | An iPhone, if any target shops use one | Safari, added to the Home Screen |

## 2. Reaching the demo from a phone

Offline mode and the share sheet work only on a **secure address**: HTTPS, or `localhost`. A plain `http://192.168.…` address works online only. **This device** will show a ✗ on its first line.

- **Option A, the hosted demo over HTTPS** (doc 10 §3): open the demo's `https://` address. This works for Android and iPhone.
- **Option B, Android over USB, no server needed:**
  1. On the phone, turn on Developer options and USB debugging.
  2. Connect it to the demo computer.
  3. On the computer, open Chrome at `chrome://inspect` → **Port forwarding** → add `8100` → `localhost:8100`, and tick "Enable port forwarding".
  4. On the phone, open `http://localhost:8100`. It counts as a secure address.
- iPhones need option A.

Use fictional data only (doc 10).

## 3. Checklist (copy the results table in §4 for each phone)

| # | Step | Expected |
|---|---|---|
| 1 | Open the address and sign in as `cashier@demo.test` (or a new business) | The till opens |
| 2 | **Settings → This device** | ✓ Secure address, ✓ App saved for offline use, storage space shown. Note "Storage kept by the browser", "Installed" and **"Manager approvals without internet"** (spike S6, Phase 4) |
| 3 | Install the app (browser menu → Install app / Add to Home Screen) and open it from the home screen | It opens without the browser's address bar. **This device** shows ✓ Installed. Note whether "Storage kept" changed to ✓ |
| 4 | Turn on **airplane mode**. Close the app completely (swipe it away), then open it again from the home screen | The app opens and the products are there. The status line shows it can't reach the server |
| 5 | Offline: sell 2 items for cash; sell 1 item with **MoMo** + cash split; add an **expense** if the role allows | Receipts show "Saved on this device…". The status line shows the number waiting to send |
| 6 | Offline: open **Today** | This device's figures include the new sales, with "N records have not reached the server yet" |
| 7 | **Restart the phone**, still in airplane mode. Open the app | Everything from step 5 is still there and still waiting to send |
| 8 | Turn airplane mode off. Wait or press **Sync now** | Within a minute: "Everything sent". On a computer, a manager sees the same figures in **Today → This device only** |
| 9 | On a receipt (**Sales** → open one), press **Share** | The phone's share sheet opens; choose WhatsApp (to yourself). The message is the receipt text, with recorded methods starred. *(3.6 done-when)* |
| 10 | Press **Print** | The phone's print dialog opens (a PDF printer is enough) |
| 11 | Leave the app unused for **3 days** (or longer for iPhone: Safari may clear data of sites unused for 7 days unless added to the Home Screen). Make one offline sale first and leave it unsent | When reopened, the unsent sale is still there; there is a warning if it has been waiting more than 24 hours |
| 12 | Rotate the phone and use the till sideways | Nothing is cut off; buttons are still reachable |

## 4. Results (one table per phone)

| Field | Value |
|---|---|
| Phone model, OS version | |
| Browser and version | |
| Installed? | |
| Address used (A or B) | |
| **This device** before install: secure / offline / storage kept / space / share / manager approvals without internet | |
| **This device** after install: storage kept / installed | |

| Step | Pass / Fail | Notes (what happened, screenshots if failed) |
|---|---|---|
| 1 | | |
| 2 | | |
| 3 | | |
| 4 | | |
| 5 | | |
| 6 | | |
| 7 | | |
| 8 | | |
| 9 | | |
| 10 | | |
| 11 | | |
| 12 | | |

## 5. What to do with the results

- Copy the tables into `docs/spikes/S2-browser-storage.md` under "Phones", and update its status.
- **Any failure in steps 4–8 or 11** (offline sales missing or sent twice) is a blocker: tell me straight away, with the phone model.
- If iPhone storage is cleared in step 11 even when added to the Home Screen, record it. iOS stays "supported with caveats", and spike S3 (the Capacitor app) becomes the plan for iPhone shops.
- If **Manager approvals without internet** shows ✗ on a phone shops really use, tell me the phone and browser: I then add the fallback described in spike S6.
- On a phone used as a till, after a manager has approved something there with their PIN, open **Settings → Manager approvals without internet** and note the "set up in … s" time. Over about 2 seconds on a low-cost phone, I will propose fewer rounds for slow phones (S6).
- If **Share** fails on Android Chrome over a secure address, that is a 3.6 defect. On an insecure address it is expected: the receipt is copied instead.
