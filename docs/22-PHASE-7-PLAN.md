# 22 — Phase 7 Plan: Price Labels, Printers and the Desktop App

**Date:** 6 December 2026
**Status:** Accepted by the product owner on 6 December 2026, with the defaults in §8. Progress in §12.
**Builds on:** Phase 6 (doc 21, price versions and the pricing assistant), roadmap Phase 7 (doc 03), PRD §7.9 and §9.1, Architecture Spec §7.4 and §12, doc 05 §10 (labels and barcodes), doc 08 §2 (Electron threats) and §5 (label tests), ADR-007, ADR-027, ADR-033, ADR-034, spike S7 option C.

## 1. Goal

A shop can **print price labels and barcode stickers from its own product records**. It can preview them first, on an ordinary A4 printer or a thermal label printer. After any price change, it can **see which shelf labels are now wrong**. A desktop till can run as an **installed Windows app**. That app works offline like the browser till, prints receipts straight to a receipt printer and opens the cash drawer. Only printers we have actually tested are listed as supported.

> The general manager approves the pricing assistant's new prices on Monday morning. The Labels page says **"23 shelf labels show an old price"**. The manager presses **Print these**, picks the "Shelf label 50 × 30 mm" template and checks the preview. The labels then print on the label printer in the back office. At Till 1, the desktop app prints each receipt on the 80 mm printer, and the drawer opens on cash sales only. When the printer runs out of paper, the sale still completes and the receipt can be reprinted later.

What already works stays as it is:
- the on-screen receipt;
- sharing a receipt by WhatsApp;
- printing a receipt through the browser's print dialog;
- scanners that type like a keyboard.

Phase 7 adds to these and replaces none of them.

## 2. Where things stand

- **Phase 6** is complete (doc 21 §12).
- **Phase 5** is complete except exit criterion 6 (two-step sign-in, paused).
- These checks are still with you, and anything they find comes first:
  - **Phase 3:** the usability sessions and the phone checks.
  - **Phase 4B:** the clean-PC install and the two-till rehearsal.
- **Phase 7 needs real hardware.** I can write and test the code, including byte-for-byte tests of printer commands. I can't press a button on a printer or scan a label. Every row of the hardware matrix will come from a session **you** run with printers you own or borrow (§10).

## 3. What exists already

| Area | Today | Missing for Phase 7 |
|---|---|---|
| Barcodes | `Barcode` per variant, unique per business, deactivated rather than deleted, synced to tills. Keyboard-wedge scanning at the till (`checkout/scanner.js`) | Barcode **images**, check-digit validation on entry, in-store barcodes for products without one |
| Prices | `PriceVersion` is append-only. Product edits and the pricing assistant (6.7) write new versions that tills pull | Knowing which printed label shows which price version |
| Receipts | On screen, shared as text, and printed through the browser's print dialog | A receipt layout sized for 58 / 80 mm paper. Direct printing without a dialog (desktop app only) |
| QR codes | `segno` (backend, local-server setup page), `qrcode-generator` (frontend, pay by QR) | Reused for QR labels |
| PDFs | None | A PDF library (D7-1) |
| Desktop app | None. `electron/` doesn't exist. Spike S1 proved the static export but **never ran it inside Electron** (ADR-033 note) | Everything: shell, packaging, security, hardware bridge |
| Local server | HTTPS with the shop's own certificate (S7 option A). Option C, desktop tills trusting it themselves, was left for Phase 7 | Certificate pinning in the desktop app |
| Plans | `features.cloud_sync`, `features.payments_gateway`. PRD §5B: label PDFs "where included by plan" | `features.labels` (D7-10) |

## 4. Scope

| In | Out (later, or only if you say so) |
|---|---|
| **S10 check:** label and barcode libraries, receipt and label printer command sets, how Electron reaches a printer on Windows, which printers to test. Ends in ADR-053 and ADR-054 | Claiming support for any printer not in the hardware matrix |
| A `labels` module: templates (versioned), print jobs, stale labels | Promotional label campaigns and scheduled price changes |
| Barcodes: EAN-13, EAN-8, UPC-A, Code 128, QR. Check digits checked on entry. In-store EAN-13 codes for products without a barcode | Registering a GS1 company prefix (the business's own matter). Store-wide renumbering |
| PDF labels: A4 sheets and single labels at thermal label sizes. The preview is the same PDF | Label designs drawn freehand (a form-based layout only) |
| Receipt layout for 58 / 80 mm paper, printable from any browser | Bluetooth and USB printing from phones (needs Capacitor, not built) |
| **Desktop app (Electron)** for Windows: the same static bundle, offline, secure by the doc 08 checklist | macOS and Linux builds. Auto-update (Phase 8). A code-signed public installer (D7-5) |
| **Hardware bridge:** list printers, print receipts without a dialog, raw ESC/POS for tested receipt printers, open the cash drawer, print labels to the label printer | Payment terminals and card readers (waiting on Paystack's answer, S9 Q4), customer displays, scales, serial or HID scanners |
| `docs/hardware-matrix.md`, filled from your test session | Anything on the matrix you haven't tested |
| Data export 1.5. Isolation, matrix, escalation, demo script | Tax on labels (waits for S11) |

## 5. Design

### 5.1 Printer and library check first (S10, step 7.0)

This is a written check before any label or desktop code, from **official documentation and licences only**:

- **Labels and barcodes on the server.** ReportLab's own barcode module covers EAN-13, EAN-8, UPC-A, Code 128 and QR. If it's adequate, one library does PDFs and barcodes (BSD licence). If not, `python-barcode` is the fallback. The check covers quiet zones, bar-width rounding at 203 and 300 dpi, and fonts that can print "₵" and the business's text.
- **Receipt printers.** ESC/POS commands: text, alignment, bold, cut, the drawer pulse, and printing a raster logo and a QR code. Which common 58 / 80 mm printers sold in Ghana take it.
- **Label printers.** TSPL and ZPL: which common 203 dpi desktop label printers take which, and whether printing our PDF through the printer's own Windows driver is good enough. If it is, it avoids printer languages entirely (§5.4).
- **Electron on Windows.**
  - How it reaches a printer:
    - silent printing through the Windows driver;
    - raw bytes over the network (port 9100, no extra software);
    - raw bytes to a USB printer, which may need a native module. That would be a dependency decision for you.
  - Current Electron version, its support window, and the packaging tool.
  - Code-signing options and costs. For your decision only; I don't buy anything.
- **Candidate test printers:** one receipt printer, one label printer and one cash drawer, chosen as models common in Ghanaian shops and documented to take the command sets above. This is a **shortlist for you to buy or borrow**. I don't buy anything.

Outputs:
- `docs/spikes/S10-printing.md`;
- ADR-053 (labels and printing);
- ADR-054 (desktop app);
- an empty `docs/hardware-matrix.md`.

They come to you for decisions before 7.1.

### 5.2 Labels, templates and print jobs

- **LabelTemplate** (per business, **versioned**: a change makes a new version, and old print jobs keep theirs):
  - **Size:** page or label size in mm, sheet grid (rows, columns, gaps), margins, DPI for thermal.
  - **Fields:** business name, product name, variant, price, unit, SKU, barcode (type and size), and an optional line of text.
  - **Text:** font size per field.

  The layout is built with a form, not drawn freehand (doc 05 §10).
- **Starter templates** come with every business and can be copied and changed:
  - A4 sheet of small stickers;
  - A4 sheet of shelf labels;
  - thermal 50 × 30 mm shelf label;
  - thermal 40 × 25 mm barcode sticker;
  - hang tag.

  The exact sheet sizes are chosen in S10 from common label stock.
- **PrintJob:** who printed, when, template version, and for each line: variant, **the price version printed**, copies and the barcode used. Jobs are never changed.
- **Printing:** choose products by search, category or "out of date", set the copies, choose a template, preview, then download or print the PDF. The same PDF is the preview and the print, so what you see is what prints (PRD §7.9). A sheet can **start at position N**, so a half-used A4 sheet isn't wasted.
- **The price on a label** is the product's current price version for the chosen branch. Branch prices count where they exist.

### 5.3 Stale labels

- A shelf label is **out of date** when the latest print of that variant, for that branch, shows a price version that is no longer current and a different amount from the current price. (Step 7.7: a price that changes and then goes back to the printed amount leaves the label right.)
- The Labels page lists them, newest change first, with the old and new price.
- After a pricing-assistant approval or a product price edit, the screen that made the change says **"N labels now show an old price. Print them."**
- Reprinting clears an entry. So does **Mark as done** (for example, the shop rewrote the price by hand), which is audited.
- Variants that were never printed are never "out of date". They are listed separately as **never printed**, so the list doesn't swell when labels start.

### 5.4 Barcodes

- **On entry:** EAN-13, EAN-8 and UPC-A codes typed or scanned into a product are checked for their check digit. A wrong one is refused with the reason. Code 128 and the business's own codes are accepted as they are.
- **In-store barcodes** for variants without one, on request ("Give these products barcodes"), never automatically:
  - EAN-13 in the GS1 **restricted-circulation range for use within a company, 040–049** ("04" + 10 digits + check digit). *(Corrected in 7.0: this read "starting with 2"; GS1 gives 200–299 to geographic regions, S10 §3);*
  - unique within the business;
  - the screen says plainly they **only work in your own shop**, not at a supplier or another shop.

  The range was checked in S10 (§3) from GS1's prefix table.
- **Barcodes on labels** are drawn at whole-dot bar widths at the printer's DPI, with the quiet zones the standard needs. A barcode that doesn't fit the label is refused at preview, not printed too small to scan.
- **Scanning back:** the hardware matrix records whether the shop's own scanner reads each printed barcode type.

### 5.5 Receipts on paper

- A **receipt print layout** for 58 mm and 80 mm paper: business details, lines, tenders (with the "Confirmed by …" line and the star for recorded payments), totals and a footer. It's chosen per till in its settings.
- In any browser, it prints through the print dialog as now, sized to the paper.
- In the desktop app, it prints **without a dialog** to the till's chosen printer (§5.7).
- **A printer problem never blocks or loses a sale** (out of paper, offline or missing). The sale completes and the till shows "Receipt not printed. Reprint?". **Reprint** is in the sale history, and a reprint says "Copy".

### 5.6 The desktop app (Electron)

- **The same static bundle as the PWA.** It's packaged inside the app and served from a custom `app://` scheme. It is never a wrapper around a website, so it works fully offline (Spec §7.4). Storage is the same Dexie database (ADR-034).
- **Security (doc 08 §2), checked by an automated test of the app's settings:**
  - `contextIsolation` on, `nodeIntegration` off and `sandbox` on;
  - a strict Content Security Policy;
  - no remote content in the app window;
  - navigation and new windows blocked;
  - `webSecurity` on;
  - no `remote` module;
  - the developer tools off in packaged builds.
- **One narrow preload API** (`window.acposDesktop`) with a fixed list of calls:
  - list printers;
  - print a receipt;
  - print a label PDF;
  - open the drawer;
  - print a test page;
  - read or save hardware settings.

  The main process checks every argument (types, sizes, printer names from the list only). The page can't send arbitrary bytes or reach files, the shell or the network through it.
- **Sign-in tokens** are kept with Electron's `safeStorage`, which Windows encrypts with the user's account. They are not kept in IndexedDB as in the browser (doc 08 §3).
- **Where it connects** is set at first start: the cloud address, or the shop's local server.
  - **Local server:** the app checks the server certificate's **fingerprint**, which is shown on the local server's setup page (QR or typed). Windows never has to trust the shop's certificate, which is S7 option C.
  - Any other certificate is refused.
- **The device** registers as platform `electron` (doc 05). Revoking it works as for any till.
- **Build:** a Windows installer for your tests, unsigned at first (D7-5). Version and app version are reported to the server like the PWA's.
- **The browser and PWA tills keep working unchanged.** A shop doesn't need the desktop app unless it wants direct printing or a cash drawer.

### 5.7 The hardware bridge

This lives in the main process only: `electron/hardware/`.

- **Printers:** listed from Windows. Each till chooses its receipt printer and label printer, and they are saved on that computer only.
- **Receipts:**
  - **Driver** (any printer with a Windows driver): the 58 / 80 mm layout printed silently.
  - **ESC/POS** (tested printers only): text commands built from the receipt **on the till**, so they work offline. The cut and the drawer pulse come from the same code. They go over the network on port 9100, or by whichever USB route S10 picks. The commands come from a pure-JS builder (`frontend/src/domain/escpos/` or `electron/hardware/`) with **byte-for-byte tests** against expected output.
- **Labels:** the label PDF printed silently through the label printer's Windows driver. Raw TSPL/ZPL is used only if S10 or your test session shows the driver path isn't good enough.
- **Cash drawer:** opened through the receipt printer's drawer port.
  - It opens **on a completed sale with a cash tender**, and the shop can switch that off.
  - **Open drawer** without a sale needs a new permission, `cash_management.drawer.open` (supervisor and up by default).
  - **Every opening is in the audit log** with who, till, shift and why ("cash sale", "no sale"). A no-sale opening is a known theft path, so it's always recorded.
  - **Offline:** a no-sale opening is recorded on the till and synced like any other till event.
- **Test page** for each printer: business name, a sample of each barcode type at the chosen template's size, and the date. You'll use it in the matrix session.

### 5.8 Safety and records

- New permissions:
  - `labels.label.print`: owner, general manager, branch manager, inventory manager and supervisor;
  - `labels.template.manage`: owner, general manager and inventory manager;
  - `cash_management.drawer.open`: owner, general manager, branch manager and supervisor.

  All are in the matrix, OpenAPI and the Roles screen.
- **Audit:** template changes, print jobs (counts, not every label), in-store barcodes given, stale labels marked done, drawer openings.
- **Data export 1.5:** templates with all versions, print jobs with their lines, and drawer openings. Hardware settings live on each computer and are **not** exported.
- The PDF is built from the business's own data only. Template text is escaped and limited in length, and no images except the business logo already stored.

## 6. Increments

| Step | What | Done when |
|---|---|---|
| 7.0 | **S10 check** (§5.1): libraries, printer command sets, Electron on Windows, a printer shortlist. ADR-053, ADR-054 | You've read the report, decided on downloads and code signing, and know which printers to get |
| 7.1 | **Labels backend:** templates and versions, starter templates, barcode drawing, check-digit validation, in-store barcodes, PDF, print jobs, stale labels, permissions, plan feature. Matrix and escalation tests | PDFs have the right page size and positions (layout tests); barcodes decode to the right value in tests; stale labels follow price changes from both product edits and the pricing assistant |
| 7.2 | **Labels screens:** the Labels page (choose, copies, start position, preview, print), out-of-date and never-printed lists, template form, "Give these products barcodes", the prompt after price changes | A manager prints labels for an approved price run from the prompt, and the out-of-date count drops to zero |
| 7.3 | **Receipt print layout** for 58 / 80 mm in any browser, the till setting, reprint and "Copy" | Receipts print through the browser dialog at both widths; a reprint is marked as a copy |
| 7.4 | **Desktop app shell:** `electron/`, `app://`, offline, `safeStorage` tokens, cloud or local server with a pinned fingerprint, Windows installer for tests, the security test. Needs your yes to download Electron and its packaging tool | The installed app signs in, sells offline, survives a restart and syncs; the security test passes; a wrong local-server certificate is refused |
| 7.5 | **Hardware bridge** (§5.7): printers, silent driver printing, the ESC/POS builder, drawer, label printing, test page, settings | Byte-for-byte ESC/POS tests pass; with no printer attached, a sale still completes and offers reprint; drawer openings are audited |
| 7.6 | **Your hardware session** ([doc 23](23-HARDWARE-SESSION.md), a guide like doc 18): each printer, scanner and drawer tried with the test page, real labels and real sales | `docs/hardware-matrix.md` lists what worked, with the connection, settings and what didn't |
| 7.7 | **Hardening:** isolation and coverage for new endpoints, export 1.5, demo script sections, rehearsal on reset data, exit review | All exit criteria reviewed |

7.1–7.3 need no hardware and no desktop app: labels print as PDFs on any printer. If printers take time to arrive, those go first, then 7.4 and 7.5 with byte-level tests, and 7.6 when the hardware is there.

## 7. Exit criteria

1. Labels are made from product records: choose products and copies, preview, print. The preview and the print are the same PDF.
2. Templates cover A4 sheets and thermal label sizes, are versioned, and an old print job still shows the template version it used.
3. EAN-13, EAN-8, UPC-A, Code 128 and QR barcodes are drawn correctly: tests decode them and check the check digits. In-store codes use only the restricted-circulation range, are unique per business, and are labelled as in-store only.
4. After any price change (product edit or pricing assistant), the affected labels are listed as out of date until reprinted or marked done.
5. The desktop app passes the Electron security checklist (doc 08 §2) in an automated test. Its window never loads remote content.
6. The desktop app works offline like the PWA: a sale offline, a restart, then one sync with no duplicates.
7. Every printer, drawer and scanner listed in `docs/hardware-matrix.md` was tested in your session, with its connection and settings. Nothing in the app or docs claims support beyond that list (PRD §7.9).
8. A printer problem never blocks or loses a sale. Receipts can be reprinted, and every cash drawer opening is in the audit log.
9. Tenant isolation, the permission matrix and escalation tests cover every new endpoint. Data export 1.5 round-trips. The demo script is updated and rehearsed on reset data.

## 8. Decisions — accepted 6 December 2026 (the proposed defaults)

| # | Question | Proposed default | Why |
|---|---|---|---|
| D7-1 | Where label PDFs are made | **On the server, with ReportLab** (doc 05 §10). Labels are printed **online**; receipts stay offline | One renderer for preview and print; label printing is back-office work, not checkout |
| D7-2 | Desktop platforms | **Windows only** for now | Most shop PCs in Ghana run Windows; macOS and Linux add build and test cost with no known shop asking |
| D7-3 | How receipts print in the desktop app | **Through the Windows driver by default; ESC/POS only for printers in the matrix** | The driver path works with almost any printer; ESC/POS is faster and controls the cut and drawer |
| D7-4 | How labels print on thermal printers | **The PDF through the label printer's Windows driver**; TSPL/ZPL only if the session shows the driver path is poor | Avoids a second label renderer and printer languages |
| D7-5 | Code signing | **Unsigned installers for your tests now**; signing decided before any customer installs it (Phase 8 or 11), cost for you to decide | Signing certificates cost money and take an identity check; not needed to test |
| D7-6 | Which barcode types | **EAN-13, EAN-8, UPC-A, Code 128, QR** | Covers supplier barcodes and in-store use; more only on request |
| D7-7 | In-store barcodes | **On request only**, EAN-13 in the within-a-company range **040–049** (corrected in 7.0 from "the 2 range"), marked in-store only | Never overwrite or invent a supplier's barcode |
| D7-8 | Cash drawer | **Opens on cash sales; "no sale" needs `cash_management.drawer.open`; every opening audited** | The no-sale opening is a known theft route |
| D7-9 | Who prints labels | **Owner, general manager, branch manager, inventory manager, supervisor**; templates: **owner, general manager, inventory manager** | Shelf work is done by floor staff; templates are business-wide |
| D7-10 | Which plans include labels | **Paid Mobile POS and up** (`features.labels`), per PRD §5B | The PRD lists label PDFs as a paid feature |
| D7-11 | Payment terminals | **Out of Phase 7**; revisit when Paystack answers S9 Q4 | No confirmed terminal API for Ghana yet |
| D7-12 | Stale labels for never-printed products | **Listed separately as "never printed"**, not as out of date | Keeps the out-of-date list honest from day one |

## 9. Risks

| Risk | Mitigation |
|---|---|
| Printers behave differently from their documentation | Only the matrix counts; driver printing as the default; your session before any claim |
| Barcodes print but don't scan (bar width, quiet zone, low DPI) | Whole-dot bar widths, quiet zones, refuse too-small barcodes at preview, scan-back checks in the session |
| Browsers add margins or scale label PDFs in the print dialog | The guide says which print settings to use ("Actual size", no margins); the desktop app prints silently with fixed settings |
| Electron opens the till to the operating system | The doc 08 checklist, an automated settings test, a narrow preload API with checked arguments, no remote content |
| A USB printer needs a native module (builds per Electron version) | S10 checks network and driver paths first; a native module only with your yes |
| The no-sale drawer is misused | Permission, audit with reason, shown in the shift report |
| Electron's support window is short (new major versions often) | Version chosen in S10; updating noted for Phase 8 auto-update |
| Hardware arrives late | 7.1–7.3 need none; 7.4–7.5 use byte-level tests; 7.6 waits |
| Unsigned installer warnings scare testers | Only for your tests; signing decided before customers (D7-5) |

## 10. What I need from you

- **Decisions** in §8 (or "accept the defaults").
- **After 7.0:**
  - **Hardware.** One receipt printer, one label printer, one cash drawer and the scanner you already have, chosen from the S10 shortlist or whatever you have to hand. You buy or borrow them; I don't.
  - **Downloads.** Your yes for ReportLab (7.1), and for Electron and its packaging tool (7.4), with sizes stated when I ask.
- **For 7.6:** about two hours with the hardware connected to this PC, following the guide. I prepare the guide and the test pages; you press the buttons, scan, and tell me what happened.

## 11. Carried forward (not in Phase 7 unless you say so)

- **Two-step sign-in** (paused) and its exit criterion.
- **Phase 3:** usability sessions and phone checks.
- **Phase 4B:** clean-PC install and two-till rehearsal.
- **Paystack's answers (S9 §7)** before live payments. Payment terminals after S9 Q4.
- **Capacitor** (native phone app), which brings Bluetooth printing from phones.
- **Desktop auto-update and code signing:** Phase 8.
- **GRA E-VAT (S11).**
- **Row-level security (S5), separate database roles, production hosting:** Phase 8.

## 12. Progress

### 7.0 Printing and library check (S10) — done (6 Dec 2026)

Report: [spikes/S10-printing.md](spikes/S10-printing.md). Proposed decisions: [ADR-053](adr/ADR-053-labels-and-printing.md) (labels, barcodes and printing paths) and [ADR-054](adr/ADR-054-desktop-app.md) (Windows desktop app). Empty [hardware-matrix.md](hardware-matrix.md). Read from official documentation, manufacturer pages and package registries only; nothing installed, no printer tried.

| Finding | Effect on this plan |
|---|---|
| ReportLab 5.1.3 (1 Dec 2026, BSD, pure-Python wheel) draws EAN-13, EAN-8, UPC-A, Code 128 and QR | One backend dependency for PDFs and barcodes (D7-1, D7-6). Money printed as "GHS" unless you want a font with "₵" |
| GS1: **040–049** is for numbers used within a company; 200–299 is regional, defined by the national GS1 office (GS1 Ghana publishes nothing on it) | **Correction** to §5.4, D7-7 and doc 05 §10: in-store codes are "04…" |
| Electron prints a page silently to a named printer through its driver, but cannot send raw bytes or a PDF file to a printer | Receipts: silent driver printing (any printer, USB included); raw ESC/POS only to network printers. **Labels print from the PDF through the print dialog** (D7-4 narrowed: no silent label printing in Phase 7) |
| Electron 45.6.1 is current; three majors supported; a new one every 8 weeks. Electron Forge is the project's own packaging tool. `safeStorage` sync API is removed in 46 | Electron 45 with Forge; async `safeStorage`; auto-update (Phase 8) is needed before customers |
| Unsigned Windows apps need manual steps to run; OV certificates no longer help; Azure Artifact Signing is limited to some countries | Unsigned for your tests (D7-5); signing route for you to check before customers |
| Epson's ESC/POS reference sits behind terms limiting it to Epson products (not accepted) | The ESC/POS builder follows the tested printer's own manual; bytes confirmed in your session |
| Shortlist (S10 §6): Xprinter XP-Q80K with USB+LAN (or Epson TM-T20III), Xprinter XP-365B label printer, a drawer for the printer's RJ11/RJ12 port | For you to buy or borrow before 7.6 |

You accepted ADR-053 and ADR-054 and the ReportLab download on 6 Dec 2026.

### 7.1 Labels backend — done (6 Dec 2026)

Installed ReportLab 5.1.3 with Pillow 13.0.0 and charset-normalizer 3.5.3 (pinned in `backend/requirements.txt`). New app `apps.labels`; barcode rules in `apps/catalogue/barcodes.py`.

| Piece | What it does |
|---|---|
| Barcode rules | Check digits for EAN-13, UPC-A and EAN-8. A newly entered code with a wrong check digit is refused (`invalid_barcode`); codes already saved are kept |
| In-store barcodes | `POST /api/v1/products/give-barcodes`: EAN-13 "04…" codes for up to 500 chosen products that have none; existing barcodes are never replaced. Audited |
| Templates | Five starters (A4 65 stickers, A4 21 shelf labels, 50×30 mm, 40×25 mm, 40×60 mm hang tag), made on first use. Copy, rename, archive; a layout change makes a new version |
| Print jobs | `preview` gives the PDF and records nothing; printing records the job with each label's words, price version and barcode, then gives the same PDF. A half-used sheet can start at any position. If any product's label does not fit, nothing is printed and `label_does_not_fit` names each one |
| Barcodes drawn | ReportLab, with the check digit validated first (ReportLab silently "corrects" it) and GS1 quiet zones (11/7 modules on EAN-13). Bars are whole printer dots on label printers. Tests read the bars back with an independent decoder |
| Out-of-date labels | `GET /api/v1/label-status` lists products whose last printed price is no longer current, per branch, after a manual price change or an approved price run; reprinting or "mark done" (with a reason, audited) clears them |
| Access | `labels.label.print` (general manager, branch manager, supervisor, inventory manager) and `labels.template.manage` (general manager, inventory manager); branch scope applies. Plan feature `features.labels`: Paid Mobile POS and up |

Known limits: letters outside Windows-1252 (for example Ɔ, ɛ) print as "?" until a font is chosen; the business logo is not printed yet; labels join the data export in format 1.5 (7.7); the screens come in 7.2.

Tests: 57 new in `tests/test_labels.py`. Full suite 925 passed on SQLite and 935 on PostgreSQL; ruff, formatting and import layers pass; OpenAPI and the permission matrix regenerated.

### 7.2 Labels screens — done (6 Dec 2026)

A **Labels** page (`/labels/`, in the menu for anyone who may print labels or change templates), in `frontend/src/features/labels/`.

| Piece | What it does |
|---|---|
| Print labels | Choose a template and the branch whose prices to print; find products by name, SKU, barcode or category and add them; set copies; on A4 sheets, start at any position. **Preview** shows the PDF in the page and records nothing; **Print** records the job and shows the same PDF to print, download or open. A product that doesn't fit is named with the reason, and nothing is printed |
| Print at 100 % | The screen says to print at actual size, not "fit to page", so labels line up and barcodes scan |
| Out of date | Per branch, newest change first, old → new price, when and in which job it was printed. "Add all to print", or tick some and **mark done** with an optional reason. Products never printed are counted and listed apart |
| The prompt | After a price edit on Products, and after an approved price run on the Pricing assistant: "N labels now show an old price. Print them", linking to the out-of-date list. Hidden from people who can't print labels and on plans without labels |
| Barcodes | "Give these products barcodes" for chosen products without one, saying plainly that in-store barcodes only work in the business's own shops |
| Templates | For managers: copy, change (sizes, grid, margins, gaps, what shows and its text size, barcode type and height) and archive. A change saves a new version; the server's refusal (for example labels that don't fit the page) is shown |
| Recent prints | The last 20 jobs; each opens again exactly as printed |

Checked in the browser on a separate test copy of the demo, not the user's own demo, signed in as the general manager:
- printed 9 labels on an A4 sheet;
- a price edit raised the prompt, and following it and reprinting brought the count to 0;
- the owner asked for a 5 % price run, the manager approved it, and the prompt said 8 labels;
- one was marked done and 7 reprinted on 50 × 30 mm labels, bringing the count to 0 (the exit criterion for 7.2);
- a template was copied and its new version saved;
- an in-store barcode was given;
- at phone width, nothing scrolls sideways.

Tests: 14 new unit tests in `labels-logic.test.js`; frontend 423 passed. ESLint is clean on the changed files; it still flags 8 older errors in `two-step.jsx` and `provider-payment.jsx`, which this step didn't touch.

Not in 7.2: silent printing to a label printer (labels print through the PDF viewer's print dialog, ADR-053); the logo and the Ɔ/ɛ font (open from 7.1).

### 7.3 Receipts on paper — done (6 Dec 2026)

| Piece | What it does |
|---|---|
| Till setting | Each till (register) has a **receipt paper** width, 80 mm (the default) or 58 mm, set on the Settings page of a device set up as that till. Changing it needs `organisations.register.edit` and is audited (`register.updated`). The till's sign-in details carry it, so it is known offline |
| Print layout | Print draws the receipt a second time, off screen, at the paper's width (80 mm: 4 mm each side, 9 pt; 58 mm: 3 mm each side, 8 pt), in black, with dashed rules. While printing, only that receipt shows, and the page is exactly one receipt long (`@page` with the paper's width and the receipt's measured length, plus 8 mm to tear off), so the printer doesn't feed a blank A4 length |
| Same content | One receipt body on screen and on paper: business details, lines, discounts, totals, payments with the "Confirmed by …" line and the star for recorded payments, customer balance, footer. Refund receipts print the same way |
| Copy | The first print of a new sale at checkout is the original. Printing it again, or reprinting from the sale history (sales on this device), prints **"COPY · printed again <date and time>"** at the top; the button says "Print a copy". Refund receipts reopened from the history print as copies too |
| Test print | "Print a test receipt" on the Settings card prints a made-up sale (never saved) at the till's width |

Checked in the browser on the test copy of the demo, with `window.print` stubbed so no print dialog opened:
- the test receipt at 80 mm (302 px wide, page 80 × 86 mm) and, after saving 58 mm, at 58 mm (219 px wide, page 58 × 83 mm);
- a cash sale: the first print was the original and the second was marked COPY;
- the same sale reprinted from the sale history was marked COPY.

**For your session:** print from Chrome or Edge to the receipt printer at both widths. In the print dialog, choose the printer, keep the scale at 100 % and turn headers and footers off. Firefox may ignore the page size and use the printer's own paper setting.

Not in 7.3:
- The setting joins the data export in format 1.5 (7.7); on import a till gets 80 mm.
- Sales found on the server, from other devices, show a summary, not a printable receipt.
- Printing without the dialog, and "Receipt not printed. Reprint?" when a printer fails, come with the desktop app (7.4–7.6). A browser can't tell whether the printer printed.

Tests: 2 new backend tests (the setting reaches the device, is audited, has two widths, and only managers change it) and 4 frontend unit tests (`receipt-paper.test.js`); frontend 427 passed. Backend: 927 passed on SQLite and 937 on PostgreSQL; ruff, formatting and import layers pass; OpenAPI regenerated.

### 7.4 Desktop app shell — done (8 Dec 2026)

| Piece | What it does |
|---|---|
| `electron/` | Electron 45.6.1 with Electron Forge 8.0.1, every version pinned. It needs Node 22.13 or later (`electron/.node-version`). `npm test` runs the desktop tests, and `npm run make` builds the test installer (`out/make/squirrel.windows/x64/AlfaCalixPOS-Setup.exe`, about 156 MB, unsigned, D7-5) and a zip. Build the web app first (`npm run build` in `frontend/`) |
| `app://acpos` | The PWA's own static bundle, packaged as a resource and served from `app://acpos/`. It's never a website wrapper and never `file://`, so the app works fully offline. Page data Next.js asks for under dotted names is mapped to the files the export writes. Requests to `app://acpos/api/…` are passed to the chosen server by the main process, without cookies, so the page only ever talks to its own origin. When the server can't be reached, the page sees a network error and works offline, exactly as in the browser |
| Security settings | One module (`src/security.js`) holds them all: context isolation, sandbox, no Node in the page, `webSecurity`, no webview, developer tools only in development, a strict Content Security Policy on every page (no remote source, no eval), navigation, redirects and new windows refused, every permission refused except copying to the clipboard. One window per computer |
| Page bridge | `window.acposDesktop` (sandboxed preload): app info, the encrypted store (two keys only, 16 KB each), and "Change server". The setup calls exist only on the setup page. The main process checks every call: the channel, the sender (top frame of an app page) and the arguments |
| Fuses | Set when packaging and checked in the packaged binary by a test: no run-as-Node, no `NODE_OPTIONS`, no `--inspect`, cookie encryption on, the code archive checked on start and the only source of code, no extra `file://` powers. The installed app also refuses to start with Chromium's remote-debugging switches, which no fuse covers |
| Sign-in tokens | The installation id and session tokens are kept in `secure-store.bin`, encrypted with Electron's `safeStorage` (Windows DPAPI: only this Windows account can read them), written one at a time so a rotated refresh token is never overtaken. If Windows can't encrypt, nothing is written in plain text. The browser and PWA keep using IndexedDB |
| Where it connects | Chosen at first start on a setup page: **Online** (https; Windows checks the certificate as usual) or **In the shop** (the local server's https address and the authority **fingerprint** from its setup page). For a local server, the app fetches the shop's certificate authority, checks it against the typed fingerprint, then trusts that server only through it: signature, dates and address. Windows never has to trust the shop's certificate, and any other certificate is refused (S7 option C). Each setup attempt runs in a throwaway session, so an earlier refusal or acceptance never carries over. File → Change server… clears the sign-in and restarts |
| Web app changes | In the desktop app, the session store uses the encrypted store, the service worker is skipped (the installer updates the app), the device registers as `electron`, and the webhook address shows the server's address. Sync event checks are now compiled from the schemas ahead of time (`scripts/build-validators.mjs`, run by `npm run contracts:sync`) instead of at run time. The desktop policy forbids run-time code compilation, and the browser no longer needs it either. A test fails if the compiled file is out of date |

Checked end to end on this PC against the trial local server (4B trial, behind https with the shop's own certificate):
- First, from source; then the packaged build (the binary the installer contains) was checked again.
- A wrong fingerprint was refused, and nothing was saved.
- The same address chosen as "Online" was refused: Windows doesn't trust the shop's certificate.
- With the right fingerprint, the app connected and signed in as the trial owner.
- Set up as Till 1, the till opened a shift and made a cash sale, which was sent at once.
- With the server's https stopped, the till showed "Can't reach the server" and made two cash sales; they waited to send.
- After an app restart while offline, the till was still signed in, both sales were still waiting, and the drawer total was unchanged.
- With the server back, one sync sent both; the server received them together, with no duplicates.
- A look-alike server on the same address was refused. Its certificate was for localhost, from another authority with the shop's name, and it forwarded to the real server, so an accepted sale would have shown up there. None did. The sale waited, then went through once the real server was back.
- `secure-store.bin` holds no readable token.
- The packaged app refused to start with `--remote-debugging-port`, and started normally without it.
- The packaged archive holds only `src/` and `package.json`.

Found and fixed while checking:
- Chromium remembered a refused certificate, so after choosing "Online" by mistake, the right fingerprint still failed. Setup attempts now use throwaway sessions.
- The checkout page didn't load under the desktop policy because the event checks were compiled at run time. They are now compiled ahead of time.

Not in 7.4:
- `AlfaCalixPOS-Setup.exe` was built but not run on this PC: installing is yours to try. It installs per user, with Start menu and desktop shortcuts, and uninstalls from Windows Settings.
- The installer is unsigned, so Windows SmartScreen warns on first run (D7-5). Auto-update comes in Phase 8; signing is decided before any customer installs it (D7-5).
- Printing without the dialog, the drawer, and printer settings came in 7.5; real hardware is checked in 7.6.
- The setup page takes the fingerprint typed or pasted. A QR scan isn't there.
- Remote debugging was used only for these checks, against a build run from source or before the refusal was added.

Tests: `electron/` has 42 desktop tests: pinning (good, other authority, forged, other address, expired, wrong pin), the security settings and code checks, the encrypted store, server choice, file mapping, start-up switches, and the fuses in the packaged binary. The frontend has 4 new tests (desktop store, compiled validators); 431 passed. Lint is clean on the changed files. The backend is unchanged.

### 7.5 Hardware bridge — done (8 Dec 2026)

| Piece | What it does |
|---|---|
| How receipts print | Chosen per computer in Settings → "Receipt printer and cash drawer on this computer" (desktop app only), kept in `hardware.json` in the app's data folder. **Print dialog** (as in a browser, the default); **straight to a Windows printer** (the same laid-out page, printed silently to the chosen printer, ADR-053); or **straight to a network receipt printer** (ESC/POS over TCP, port 9100 by default, to an address on the shop's own network only; internet addresses are refused). "Print the receipt by itself after each sale" is off by default and can't be on with the dialog |
| ESC/POS builder | `electron/src/hardware/escpos.js`, pure and tested byte for byte. The page sends text lines (`frontend/src/features/hardware/receipt-document.js`: the same content as the receipt on screen, in 48 or 32 columns); the main process turns them into printer commands, wraps long lines, replaces characters the printer can't show (₵ becomes "GHS ") and cuts. The page never sends bytes |
| Cash drawer | Only on a network receipt printer (ADR-054). It opens on fresh cash sales (a sale with any cash payment) unless the shop turns that off. "Open drawer" on the checkout opens it without a sale for holders of the new permission `cash_management.drawer.open` (general manager, branch manager and supervisor templates; the owner has every permission), with an optional note. Connector pin 2 or 5 |
| Openings recorded | An opening is recorded only after the desktop app reports that the drawer was sent the signal. It's saved on the till as a `drawer.opened` event (works offline, sent later) and kept on the server as a `DrawerOpening` (append-only), linked to the open shift and, for a sale, to the sale. Each opening is in the audit log ("opened the cash drawer at …") and on the shift on the Shifts page; openings without a sale are in bold. An opening by someone not allowed is kept and flagged for managers |
| Printer problems | Never stop or undo a sale. The till says "Receipt not printed: …" with **Print again**. If the receipt didn't print, the drawer is still tried on its own so change can be given; if that fails too, the till says so. A receipt that never printed isn't marked as a copy when printed again |
| Test pages | Receipt: "Print a test receipt" (Receipt paper card) prints a ruler, text styles and a cut line in network mode, or the sample receipt otherwise. Drawer: "Test the drawer" (recorded as a no-sale opening with the note "Drawer test from Settings"). Labels: "Test page" on each label template, with one label per barcode type at the template's size; types that don't fit are named. Nothing is recorded. Labels still print only through the print dialog (ADR-053) |
| Desktop changes | Chromium's built-in PDF viewer is on (`plugins: true`), so label PDFs show in the desktop app. "Open in a new tab" is hidden there because the app opens no other windows. The six `acpos:hw:*` calls are checked like the others (channel, sender, arguments) and answer `{ ok, problem }` without throwing |

Checked in the desktop app run from source, against the trial local server, with a pretend network printer on this PC that saved the bytes it received:
- Settings saved through the form, then the test receipt printed: 48 columns, then the cut.
- "Test the drawer" sent `1B 40 1B 70 00 19 FA`, and the opening reached the server and the audit log.
- A cash sale printed by itself, with the drawer signal first. The opening was recorded against the sale and the shift.
- With the printer address wrong, the sale completed and was sent to the server. The till showed "Receipt not printed" and that the drawer didn't open, and no opening was recorded. After the address was fixed, **Print again** printed it, with no COPY line and no drawer signal.
- With the server stopped, "Open drawer" with a note opened the drawer, and the opening waited to send. After the server came back, it arrived with the till's time and the note.
- The Shifts page lists the four openings. The label test page shows in the desktop app's PDF viewer with all five barcode types.

Found and fixed while checking:
- The printed receipt left out "Change GHS 0.00", which the screen shows. It's now always printed.

Not in 7.5:
- No real receipt printer or drawer was used: this PC has none, and no jobs were sent to its office printers. The real-hardware matrix is 7.6.
- Silent printing to a Windows printer was only checked for a printer that isn't connected (refused with a message), not for paper coming out.
- A cash refund doesn't open the drawer by itself. The cashier uses "Open drawer", which is recorded as an opening without a sale.
- Drawer openings aren't in the data export yet (format 1.5, step 7.7).

Tests: ESC/POS byte tests and bridge tests in `electron/` (60 desktop tests pass). Backend tests cover drawer openings: the permission, offline sync, the flag for someone not allowed, the audit entry, the shift detail, and the label test page; 935 pass. The frontend covers receipt lines, the printer and drawer decisions, and recording openings; 446 pass. OpenAPI and the contracts are up to date. Backend lint and import rules pass, and lint is clean on the changed files. Lint errors from before 7.5 remain in `two-step.jsx` and `provider-payment.jsx`.

### 7.7 Hardening and exit review — done (8 Dec 2026)

| Piece | What it does |
|---|---|
| Tenant isolation | The isolation fixture now also gives business A a cash drawer opening. Business B gets 404 for every detail route of A, the label template test page included, and no list or download B can reach holds any of A's ids, the drawer opening's included. Openings have no endpoint of their own: they show only in A's shift details and audit log |
| Escalation | Nobody can give `cash_management.drawer.open`, `labels.label.print` or `labels.template.manage` in a role, new or edited, without holding it themselves |
| Permission matrix | Unchanged since 7.5, which added `drawer.opened` and the drawer permission; every route, method and till event is covered, and the checked-in matrix matches the code |
| A drawer opening's sale | The till's sale id is now linked only if this business has that sale. Another business's id, or a sale the server refused, isn't linked; the opening is still kept, and its audit entry says `sale_not_found` |
| Data export 1.5 | Adds label templates and their versions, label print jobs and lines, labels marked done, cash drawer openings, and each till's receipt paper. New totals: label print jobs (count and labels) and drawer openings by reason. A 1.5 package round-trips with identical totals and an intact audit trail; a 1.4 package (no Phase 7 records, no paper setting) still imports, with tills on 80 mm |
| Demo script (doc 12) | Now Phases 2–7: 8s updated for format 1.5; new 8t **Price labels**, 8u **Receipts on paper** and 8v **The Windows desktop app** (optional); known limits on hardware support, the desktop app and refunds with the drawer |
| Out-of-date labels | Found in the rehearsal: a price that changed and went back to the printed amount still listed the label as out of date ("12.00 printed, 12.00 now"). A label is now out of date only when its amount differs from the current price too (§5.3 updated) |

Rehearsed on freshly reset demo data (`demo.py reset`, your demo password kept, the manager's approval PIN restored), through the demo's API as in step 6.8:
- **8t:**
  - five starter templates;
  - a preview made no print job, and the printed job came out as a PDF;
  - "Phone charging" got the in-store barcode `0400000000015`;
  - the owner's price change listed Bread as out of date at Accra (12.00 printed, 99.00 now); marked done with a reason, the count went to 0;
  - a copied template whose margin was changed became version 2, while the earlier print jobs kept version 1;
  - the test page recorded nothing.
- **8u:** Till 1's paper set to 58 mm reached the cashier's till, then went back to 80 mm.
- **8s:** the download is format 1.5, holds the label records, and validates.
- **8v** needs the desktop app with a printer. It was checked end to end in 7.5 with the pretend printer; it isn't part of this rehearsal.

The rehearsal left the demo with two label print jobs, a copied template and Bread's price changed and put back: reset before showing it.

#### Exit review (§7)

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Labels from product records; preview and print are the same PDF | Met | `test_preview_is_the_same_pdf_as_the_print_and_a_reprint`; 7.2 screens; rehearsal 8t |
| 2 | Templates for A4 and thermal sizes, versioned; old jobs keep their version | Met | Five starters (two A4, three roll); `test_changing_a_layout_makes_a_new_version_and_old_jobs_keep_theirs`; rehearsal 8t |
| 3 | EAN-13, EAN-8, UPC-A, Code 128, QR drawn correctly; in-store codes restricted and unique | Met | `test_drawn_barcodes_decode_to_the_products_number`, the check-digit tests, `test_in_store_codes_are_in_the_within_a_company_range`; S10 §3 |
| 4 | Labels out of date after any price change until reprinted or marked done | Met | The two out-of-date tests (product edit and pricing assistant), the marked-done test, and the new price-goes-back test; rehearsal 8t |
| 5 | Desktop app passes the Electron security checklist automatically; no remote content | Met | `electron/test/security.test.js` and the fuses test (60 desktop tests) |
| 6 | Desktop app offline: sale, restart, one sync, no duplicates | Met | 7.4 end-to-end check against the trial local server |
| 7 | Every device in `hardware-matrix.md` tested in your session; no claims beyond it | **Open** | Waiting on your hardware session (doc 23). The matrix is empty, and the app and docs name no supported model |
| 8 | A printer problem never blocks or loses a sale; reprints; every drawer opening audited | Met with the pretend printer | 7.5 checks and tests; to confirm on real hardware in doc 23 §5 and §8 |
| 9 | Isolation, permission matrix and escalation cover every new endpoint; export 1.5 round-trips; demo script updated and rehearsed | Met | This step |

Tests: backend 948 passed (30 skipped: tests that need PostgreSQL, and calls to Paystack test mode that are switched off by default), including 2 new export tests, 3 escalation cases, the unlinked-sale test and the label price-goes-back test. Lint, import rules and OpenAPI are unchanged and clean. The frontend and desktop app weren't changed in 7.7.

**Phase 7 stays open** until your hardware session (7.6, doc 23) fills in the matrix (criterion 7) and confirms criterion 8 on real devices. Phase 3 also stays open until your usability sessions and phone checks are done.
