# 29 — Second Screen Plan: the Customer Display

**Date:** 15 December 2026
**Status:** Accepted by the product owner on 15 December 2026, with the defaults in §8 and the logo on receipts. Decision record: ADR-064. Progress in §12.
**Builds on:** Phase 7 (doc 22, the desktop app and hardware bridge; customer displays were listed there as out of scope), module switches (doc 27, ADR-062), the offline till (doc 11), the pay-by-QR flow (doc 21 §5.3)

## 1. Goal

A shop can put a **second screen facing the customer**. It shows the shop's logo, name and promotions while the till is idle. As the cashier scans, it shows each item and the running total. At payment it shows what was paid and the change. It works offline, adds no delay to a sale, and never shows anything the customer should not see.

> The cashier scans bread and milk. The customer's screen lists both with prices and shows **Total GHS 20.00** in large type. The customer pays with GHS 50. The screen shows **Paid GHS 50.00 · Change GHS 30.00**, then "Thank you", then goes back to the shop's logo and promotions.

What stays as it is: the till screen, receipts, and how sales are saved. The display only shows what the till already knows.

## 2. Where things stand

- Customer displays were **left out of Phase 7** on purpose (doc 22 §4). Nothing for them exists in the code, the docs or the plan.
- The desktop app (`electron/src/main.js`) opens one window with strict rules: pages can't open other windows (`setWindowOpenHandler` denies), navigation is checked, and the page gets one narrow API (`preload.js`). A second window therefore has to be opened **by the desktop app itself**, with the same rules.
- The business has **no logo** today (`Organisation` has a name, phone, TIN and receipt footer) and **no promotions**.
- Checkout already keeps the cart, totals and payment rows in one place, and already shows a QR code for Paystack payments (`ProviderPayment`). The display can reuse both.

## 3. Scope

| In | Out (for now) |
|---|---|
| A display page that shows an idle screen, the live sale, payment and a thank-you | Showing the customer's name or any customer detail (your decision) |
| Idle screen: shop logo, shop name and rotating promotions (your decision) | Touch input on the display, tipping, feedback or signing |
| Opening it from the till: a button in the browser, automatically on the second monitor in the desktop app | A tablet or phone as the display over the network (a later phase) |
| Owner screens to set the logo and the promotions | Video, sound, or promotions that change prices (promotions here are pictures and text only) |
| A per-till switch, off by default | Discounts that work by rule (that is a pricing feature, not this one) |
| The shop logo at the top of receipts (§4.6) | Other receipt redesigns |

## 4. How it works

### 4.1 Two windows, one device

The till and the display are two windows of the same app on the same device, from the same address. The till sends a small **snapshot** of what to show through the browser's `BroadcastChannel`. The display only draws it. Nothing goes through the server, so it works offline, and the till doesn't wait for it.

- The snapshot is plain data: the items (name, quantity, line price), discounts, total, payments, change or amount still to pay, and a phase.
- The till sends a new snapshot on every change to the cart or payments.
- A display opened in the middle of a sale asks the till "what are you showing?" and catches up at once.
- The display has no way to change the sale. A message from it can only mean "send me the current snapshot".
- If the till closes or sleeps, the display goes back to the idle screen after 30 seconds.

### 4.2 What the customer sees, by phase

| Phase | Shown |
|---|---|
| **Idle** (no items, no recent sale) | The shop logo and name, with promotions fading from one to the next |
| **Selling** | Items newest at the bottom, quantity × price, line totals, discounts, the **total** in large type |
| **Paying** | The total, and each payment as it is entered. For a Paystack payment, the QR code with "Scan to pay" |
| **Paid** | Amount paid, **change** or amount still owed |
| **Thank you** | "Thank you" and the total, for 8 seconds, then idle |

### 4.3 What is never shown

Staff names, cost prices, margins, stock levels, receipt numbers, the **customer's name or balance** (your decision), the approver on a discount, and error or warning messages meant for the cashier. The snapshot is built from an **allow-list**: only named fields can be sent, so a field added to the cart later is not sent by accident. A test checks this.

### 4.4 Getting it onto the second monitor

- **Browser till:** a **Customer screen** button on checkout opens the display in a new window. The cashier drags it to the second monitor and presses full screen (F11, or the button on the page). This is manual, and the page says so.
- **Desktop app:** the main process opens the display window on the second display, full screen, when the till starts and the switch is on. It remembers which display. With only one display connected it opens nothing and the till is unchanged. When a second display is plugged in, it offers to open the screen.
- The display window gets **less** power than the till window: no preload API, no access to the secure store or the hardware bridge, navigation locked to its one address. It only receives messages.

### 4.5 The idle screen: logo, name and promotions

- **Logo:** one image, uploaded by the owner in Settings. It is resized in the browser to at most 600 px wide and about 200 KB, and kept as part of the business record so it travels with the business (export, move) and needs no file storage on the server. It is also used on the display only; receipts are unchanged unless you ask.
- **Shop name:** the business's trading name, as today.
- **Promotions:** a short list of slides managed by the owner or a manager. A slide is a **picture** (resized the same way) or a **headline with a line of text**, plus an optional start and end date and an on/off switch. Slides rotate every 8 seconds, in order, skipping those that are off or out of date. With no slides, the idle screen is the logo and name only.
- Slides and the logo are **copied to each till** with its other data, so the idle screen works offline.
- A slide shows no price and makes no promise the till enforces. It is a poster, not a discount. The settings screen says so.

### 4.6 The logo on receipts (accepted 15 December)

- The same logo prints at the top of receipts: on screen, shared as an image or PDF, and printed through the browser's dialog at 58 and 80 mm.
- For the desktop app's direct printing, the logo is converted to a one-colour image sized to the paper and sent as a raster image in the ESC/POS data. Where a printer can't take it, the receipt prints without it.
- It is cached on the till with the other receipt details (`business_phone`, `receipt_footer`), so offline receipts have it.
- A receipt with no logo looks exactly as it does today. A logo that fails to load or draw never holds a receipt back.
- Reprints and "Copy" receipts show it too.

### 4.7 Settings and permissions

- Each till has a switch **Customer screen** (Settings → Features, a display module, ADR-062 style). It is off by default. The business can leave it off everywhere; the till then shows no button and the desktop app opens nothing.
- Setting the logo and promotions needs a new permission, `organisations.display.manage`. Owners and general managers have it by default; others can be given it.
- Changes to the logo and slides are written to the audit log ("Ama added a promotion").

## 5. Design details

### 5.1 Front end
- New route `/customer-display/`, rendered without the app shell, sign-in prompts or sync banner. It reads the cached till data (logo, name, slides) from the local database and the live snapshot from the channel.
- `display-snapshot.js`: builds the allow-listed snapshot from the cart and payments. Pure, with tests.
- `display-channel.js`: sending and receiving, with the "catch-up" request. A tiny interface, so a later network version (tablet) can use the same snapshot.
- The display is large-type and high-contrast, works in light and dark mode, and respects reduced motion for the fade.
- Text sizes scale with the window, so it reads on a 15" counter screen and a wall TV.

### 5.2 Desktop app
- A new IPC call, `display.open` / `display.close`, from the till window. Main checks the sender and the call, and opens one `BrowserWindow` for the display with the same security options as the main window, minus the preload.
- It picks the display with `screen.getAllDisplays()`: the first that isn't the till's. The choice is saved in the app's settings.
- The security test (`electron/test/security.test.js`) gains a check that the display window has no preload, no node integration and a locked address.

### 5.3 Back end
- `Organisation.display_logo` (text, the image as a data URL, limited to 300 KB) and a `DisplaySlide` model (kind, headline, body, image, starts_on, ends_on, position, is_active), both for the business only (tenant isolation tests).
- Endpoints: read and set the logo, list and manage slides. The slides and logo are sent to tills in `/me`'s existing offline data, the way receipt details are.
- Export format gains the logo and slides (a new minor version), and the move tooling carries them.
- Contracts: new error codes if needed, the permission matrix row, and `openapi.yaml`.

## 6. Increments

| Step | What | Done when |
|---|---|---|
| 29.0 | **Decide** (§8), and ADR-064 (customer display) | **Done, 15 December 2026** |
| 29.1 | **Snapshot and channel:** the allow-list, phases, catch-up, idle timeout. Tests, no screens yet | **Done, 15 December 2026.** Tests show only allowed fields are sent, the customer's name never is, and a late-opened display catches up |
| 29.2 | **Display page:** idle, selling, paying, paid and thank-you, with the Paystack QR | **Done, 15 December 2026.** A browser window shows a whole sale from scan to thank-you, offline, on a phone-sized and a 1080p window |
| 29.3 | **Logo and promotions, back end:** fields, model, permission, audit, endpoints, export version, tenant tests | **Done, 15 December 2026.** Matrix, isolation and export tests pass |
| 29.4 | **Logo and promotions, screens:** Settings page for the logo and slides, with a live preview of the idle screen | **Done, 15 December 2026.** An owner sets a logo and two slides and sees them on the idle screen, offline after the till syncs |
| 29.5 | **Till button and switch:** the Customer screen button on checkout, the per-till switch | **Done, 15 December 2026.** The button appears only when the switch is on; the display follows the till; closing it never affects a sale |
| 29.6 | **Desktop app:** `display.open`, second-monitor placement, remembered display, security test | **Built, 15 December 2026; the two-monitor check is yours (29.7).** On a PC with two monitors the display opens on the second one; with one monitor nothing opens |
| 29.6b | **Logo on receipts:** the logo block in the receipt layout, text and print output at both widths, the raster image for ESC/POS, offline caching, tests | **Built, 15 December 2026; paper check is yours (29.7).** Receipts show the logo on screen, in print and in the byte-for-byte printer tests; a receipt with no logo is unchanged |
| 29.7 | **Your hardware check:** a real second monitor, a real till, a real Paystack QR, and a receipt with the logo on each printer | You've run a sale with the display; a row in `docs/hardware-matrix.md` |
| 29.8 | **Hardening:** demo script section, rehearsal on reset data, exit review | **Done, 15 December 2026 (review below).** All exit criteria reviewed |

29.1–29.5 need no hardware and no desktop app: the display works in any browser window. 29.6 and 29.7 need a PC with two monitors.

## 7. Exit criteria

1. The display shows idle, selling, paying, paid and thank-you from a real till sale.
2. It works with no internet, and a sale is never slower or blocked because of it.
3. A test proves the snapshot has only allow-listed fields and that no customer name or balance can reach it.
4. The idle screen shows the logo, the shop name and the rotating promotions, and respects start and end dates.
5. Owners and general managers can set the logo and promotions; others can't unless given the permission. Another business never sees them.
6. With the switch off, the till has no button and the desktop app opens nothing.
7. In the desktop app the display opens on the second monitor, and the security test passes for it.
8. Receipts show the logo on screen, printed and shared, at both widths, and are unchanged when there is no logo. Printing never waits for it.
9. The demo script has a section for it, and `docs/hardware-matrix.md` has the monitor tried.

## 8. Decisions — proposed defaults

| # | Question | Default | Whose |
|---|---|---|---|
| 1 | Idle screen | Logo, shop name and promotions | **Yours (decided)** |
| 2 | Show the customer's name | **No**, never | **Yours (decided)** |
| 3 | Switch | Off by default, per till | Proposed |
| 4 | How the logo and slides are stored | In the business record as resized images, no file storage | Proposed |
| 5 | Promotions | Pictures and text only, with optional dates; no prices, no rules | Proposed |
| 6 | Who edits | Owners and general managers, plus anyone given the new permission | Proposed |
| 7 | Tablet or phone as the display | Later phase | Proposed |
| 8 | Logo on receipts | **Yes** (§4.6) | **Yours (decided)** |

## 9. Risks

| Risk | What I'd do |
|---|---|
| A field added to the cart later leaks to the display | The allow-list, and a test that fails when an unlisted field appears |
| The browser blocks placing a window on the second monitor | The button opens the window; the cashier drags it. The desktop app does it properly |
| Promotion images are large and slow the till's first sync | A size limit when saving, and the slides sync with the other till data, not on every sale |
| A shop mistakes a promotion for a real discount | The settings screen says it is a poster only; the till never applies it |
| The display window is a way into the desktop app | It has no preload, no node access and a locked address, and a test for each |

## 10. What I need from you

- A yes to the defaults in §8, or changes.
- When you can try it on a PC with two monitors (step 29.7).

## 11. Carried forward

- A tablet or phone as the display, over the shop's network.
- Customer feedback, tipping or signing on the display.
- Promotions with a real discount behind them (belongs to pricing, doc 21).

## 12. Progress

Accepted on 15 December 2026.

- **29.0 done:** the decision and ADR-064.
- **29.1 done (15 December 2026):** `frontend/src/features/customer-display/`.
  - `display-snapshot.js` builds the snapshot from the cart, totals and payments. It has the five phases and an allow-list that drops every other field, caps lengths and counts, and lets only an http(s) address become the QR code. The customer is not an input, so it cannot be sent. The display applies the same allow-list to what it receives.
  - `display-channel.js` has the till's sender (a ping every 10 s, and the latest snapshot sent to any display that says hello) and the display's receiver. The receiver goes back to idle after 30 s of silence, and from the thank-you screen after 8 s. It ignores every message except snapshots and pings.
  - 24 tests cover the phases, discounts, split payments, a smuggled customer name, cost prices and supplier names, bad snapshots, QR addresses, catch-up, timing and closing. No screens and no till wiring yet.
- **29.2 done (15 December 2026):** the page at `/customer-display/`.
  - `display-screen.jsx` draws the idle screen (logo, shop name, promotions fading every 8 s, "Welcome" when no name is set), the sale (items with newest in view, discounts, a large total, payments, still to pay or change, the Paystack QR with "Scan to pay") and the thank-you screen. Sizes scale with the window, and a long total never wraps.
  - `customer-display.jsx` joins the page to the channel. It needs no sign-in, shows a small Full screen button until full screen, and picks up changes to the shop profile as they are saved.
  - `display-profile.js` holds the name, logo and slides in this browser's storage, cleans them (only small inline images, no addresses to load from elsewhere) and picks the slides that apply on a day. The till writes it in 29.4 and 29.5.
  - The "new version ready" banner is hidden on this page.
  - **Checked in the browser:** all five phases from a second tab acting as the till, at a phone size, a 1920×1080 window and a wide short window, and the fall-back from thank-you to idle. **Not checked:** a real second monitor, full screen on one, and a real till sending (29.5 to 29.7).
- **29.3 done (15 December 2026):** the back end.
  - **Data:** `Organisation.display_logo` and the `DisplaySlide` model (migration 0010). The server checks every picture itself (`organisations/display.py`): PNG, JPEG, WebP or GIF only, 400,000 characters at most (about 300 KB), the bytes must really be that type, and SVG is refused. At most 12 promotions.
  - **Endpoints:** `GET/PATCH /organisation/display` (the logo), `display-slides` (list, add, change, remove) and `GET /display`, which any signed-in member's till can read (name, logo, the promotions that are switched on, and a version). `/me` carries `display_version` only, so a till fetches the pictures when it changes.
  - **Permission:** `organisations.display.manage`, held by general managers and, as always, owners. The permission matrix (and its table in doc 20) is regenerated.
  - **Audit:** logo changes (never the picture) and each promotion added, changed or removed.
  - **Export:** format 1.7 carries the logo and the promotions; an older package imports with none. Another business never sees them (isolation test).
  - 7 error codes added to `contracts/errors.json`; `openapi.yaml` regenerated.
  - **Left for 29.5:** the per-till switch (the module). The endpoints work whether or not it is on.
- **29.4 done (15 December 2026):** the Settings screens.
  - **Settings → Customer screen** (owners and general managers): add, change or remove the logo, add promotions (a picture, or a headline with text, with optional dates), hide or show each, and a live preview that is the real customer screen in a frame. Each change is saved at once.
  - **Pictures are shrunk in the browser** (`lib/image-resize.js`): the logo to 600x300 keeping a clear background, a promotion to 1280x720 as a JPEG at lower quality or size until it fits what the server allows. A 4 MB test photo became about 180 KB. The server still checks every picture.
  - **Every till keeps a copy** (`customer-display/display-sync.js`): when `/me` shows a new `display_version`, the till fetches the profile and saves it where the customer screen window reads it. Offline, the copy already there keeps being used; the screen window picks up a change with no reload.
  - Not done yet: putting promotions in a chosen order (they show in the order they were added), and the till button that opens the screen (29.5).
- **29.5 done (15 December 2026):** the switches, the button and the live feed.
  - **Two switches, both off to start:** the business's **Customer screen** feature (`customer_display`, Settings → Features, new `starts_off` option on modules) and, on each device, **Settings → Customer screen on this till**, kept on the device so each till of a business chooses for itself. With either off there is no button and nothing is sent.
  - **The till feeds the screen** (`use-display-sender.js`): the checkout builds the allow-listed snapshot from the cart, the payments, the provider's QR address while a customer is paying, and the thank-you after a sale is saved. Every error in this path is swallowed, so the sale is never held up or changed by it.
  - **Checked in the browser** with a second tab as the window: two items and the total, cash and change, thank-you, back to the idle promotions, and the button disappearing when the till is switched off. **Not checked:** the QR code while paying with a real Paystack link, the button inside the desktop app (the app blocks pop-ups; 29.6 opens the window itself), and two real monitors.
- **29.6 built (15 December 2026):** the desktop app opens the window.
  - **Main process** (`electron/src/display.js`, `main.js`): three checked calls, `acpos:display:status`, `open` and `close`. They take no arguments from the page. `open` puts a full-screen, frameless window over a monitor that is **not** the till's: the remembered one if it is still connected, else the first other one. With one monitor nothing opens and the till is unchanged. The choice is saved in `customer-display.json`. A monitor being unplugged closes the window; closing the till closes it too.
  - **Less power than the till window:** the same security settings but no preload (so the page has no door to the app, the secure store or the printers), no dev tools, and navigation locked to `app://acpos/customer-display/`. It is the same origin as the till, so it reads the same storage and channel.
  - **Till button** (`desktop-display.js`, `till-display.jsx`): in the app the button toggles the window, says "Connect a second monitor" when there is none, checks every 4 seconds so a monitor plugged in later is noticed, and opens the window by itself once per start of the app when the till is switched on. A browser keeps the 29.5 button.
  - **Tests:** 14 new in `electron/test/display.test.js` (display choice, locked-down options, the URL lock, the calls and their sender checks; the window-count guard in `security.test.js` now expects the two windows) and 3 in the frontend. Electron 91/91, frontend 577.
  - **Not run:** the app itself, here, and so no real second monitor (29.7). Left out: asking before opening when a monitor is plugged in (it opens by itself once per start, and the button opens it any time).
- **29.6b built (15 December 2026):** the logo on receipts.
  - **On screen, in the browser's print and on reprints and copies:** every sale and refund receipt shows the logo at the top (`ReceiptLogo`), black and white and at most 60% of the paper's width for a thermal printer. A picture that fails to load is simply not shown.
  - **Offline:** the logo comes from the copy this device keeps for the customer screen (29.4), so offline receipts have it. No logo means the receipt is exactly as before (a test checks this).
  - **Direct printing in the desktop app:** the page draws the logo at the paper's dot width (576 dots for 80 mm, 384 for 58 mm, at most 60% wide and 120 rows), turns it into black-and-white bits (see-through parts stay blank paper) and adds one `{ image }` line at the top of the receipt. `escpos.js` checks it (whole bytes wide, at most 576 x 240, exact size, one per receipt, valid base64) and sends it as the standard `GS v 0` raster command; byte-for-byte tests cover it. The picture is read through an `<img>`, because the app's content policy does not allow data: requests.
  - **A printer that cannot take pictures:** Settings → printers has "Print the shop logo at the top" (on by default, saved on this computer); off, the receipt prints without it.
  - **Tests:** Electron 97 (6 new), frontend 588. **Not checked:** a real printer (29.7: the exact bytes and the dot size are confirmed against your printer's manual), and the raster path in a live app window (only its pure parts and its bytes are tested).
- **29.8 done (15 December 2026):** hardening and the exit review.
  - **Logo centring:** a logo file with clear margins looked off-centre on receipts (the picture was centred, its drawing was not). The Settings upload now cuts the clear margins off a logo (`opaqueBounds`), so it is centred by what it shows. A test logo with its drawing to the left now sits exactly above the shop name (measured: both centres at the same pixel). Logos uploaded before this keep their margins until they are uploaded again.
  - **Rehearsal** of demo script 8m3 on the demo data: logo and promotions in Settings, the switches, the button, a sale from the first item to the thank-you, and the receipt with the logo.
  - **Exit review** against section 7:

| # | Criterion | Evidence | State |
|---|---|---|---|
| 1 | All five phases from a real sale | Checked in a browser with the till and a second window: selling, paying (cash and change), thank-you, idle. The paying phase with a real Paystack QR was not run | Met, except the real QR (29.7) |
| 2 | Works offline; a sale is never slowed or blocked | Local channel only, no server call; every error in the feed is swallowed (tests). Not tested with the network physically off | Met by design; offline run is part of 29.7 |
| 3 | Allow-list test; no customer name or balance | `display-snapshot.test.js` | Met |
| 4 | Idle shows logo, name, rotating promotions, dates | Browser check; `activeSlides` tests | Met |
| 5 | Permission and isolation | `organisations.display.manage` (matrix regenerated), isolation and export tests | Met |
| 6 | Switch off: no button, app opens nothing | Browser check; the app's calls open nothing without a second monitor | Met |
| 7 | Second monitor, and the security test | Electron security tests pass; no real second monitor yet | Built; the monitor is 29.7 |
| 8 | Logo on screen, printed, **shared**, both widths; unchanged without a logo; printing never waits | Screen, browser print and ESC/POS (byte tests) done; no logo unchanged (test). **Sharing sends the receipt as plain text (WhatsApp or a message), which cannot carry a picture, so the logo is not in it** | Met, except sharing: a decision for you |
| 9 | Demo script section; monitor in the hardware matrix | Demo script 8m3 and 8u updated; the matrix row needs your hardware | Half: the row is 29.7 |

  - **Open for you:** (a) real hardware, 29.7; (b) ~~whether a shared receipt should carry the logo~~ **Decided 15 December 2026: no, plain text for now; then the same day changed to PDF**, built on the device (`receipt-pdf.js`), with the logo as a JPEG on white. Exit criterion 8 is met for screen, browser print, direct printing and sharing. The PDF has been built and unit-tested; the share sheet on a phone and the save in the desktop app are for you to try.
- **29.7 is yours:** the hardware check. The step-by-step guide and the results sheet are in [doc 29a](29a-SECOND-SCREEN-HARDWARE-CHECK.md); the monitor has an empty row waiting in the hardware matrix. Nothing is marked done until you have run it.
