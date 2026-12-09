# Spike S10 — Labels, Barcodes, Printers and the Desktop App

**Date:** 6 December 2026 (step 7.0 of doc 22)
**Status:** Report for the product owner. The proposed decisions are in [ADR-053](../adr/ADR-053-labels-and-printing.md) and [ADR-054](../adr/ADR-054-desktop-app.md).
**Method:** I read official documentation, manufacturer pages and package registries only. **Nothing was installed and no printer was tried.** Where a source could not be read, this report says so. Gaps were not filled from memory. Every claim about a printer is to be confirmed in your hardware session (step 7.6).

## 1. Summary

| Question | Finding | Effect on doc 22 |
|---|---|---|
| A library for label PDFs and barcodes | **ReportLab 5.1.3** (released 1 Dec 2026). BSD licence. One pure-Python wheel, so no compiler is needed on Windows. Python 3.10 or later. Its barcode module lists **EAN13, EAN8, UPCA, Code128 and QR** | One new backend dependency covers PDFs and all five barcode types; `python-barcode` isn't needed |
| In-store barcodes | GS1 reserves **040–049** for numbers used **within a company**. **200–299** is for numbers within a **geographic region, defined by the national GS1 office**. GS1 Ghana's site publishes no rules for it | **Correction:** in-store codes use **040–049**, not "2…" as doc 05 §10 and doc 22 §5.4 said |
| Printing from the desktop app | Electron can print a page **silently to a named printer** through its Windows driver, at a custom paper size. It has **no way to send raw bytes or a PDF file** to a printer | Receipts: an HTML receipt printed silently through the driver. Raw ESC/POS only to **network** printers, over a plain network connection with no extra software. **Labels print from the PDF through the print dialog** |
| Electron version | **45.6.1** (3 Dec 2026). The three newest major versions (43–45) are supported, and a new one comes every 8 weeks | Start on 45. Expect a major upgrade about every 2 months to stay supported |
| Packaging | **Electron Forge** is the Electron project's own tool: "the recommended way to sign your app". electron-builder is community-maintained | Use Forge, with a Squirrel.Windows or WiX MSI installer |
| Code signing | Unsigned Windows apps need "multiple advanced and manual steps" to run. Ordinary (OV) certificates "no longer provide benefits". The options are EV certificates on hardware keys, or Azure Artifact Signing, which is limited to certain countries | Unsigned for your tests (D7-5). Before customers, check Azure eligibility for Ghana, or price an EV certificate |
| ESC/POS commands | Epson's reference is behind **terms of use** that limit its materials to Epson products. I didn't accept them. Search snippets confirm `ESC p` (drawer pulse) and `GS V` (cut) | The command builder follows the **tested printer's own manual**. The bytes are checked in your session |
| Printers to try | Shortlist in §6: Xprinter and Epson receipt printers; Xprinter, Zebra and TSC label printers | Your choice. Prefer a receipt printer **with a network (LAN) port** |

## 2. Labels and barcodes on the server

**ReportLab** (sources: [pypi.org/project/reportlab](https://pypi.org/project/reportlab/), [docs.reportlab.com barcode appendix](https://docs.reportlab.com/reportlab/barcode/)):
- **Version:** 5.1.3, released 1 Dec 2026. Earlier: 5.1.2 (25 Nov), 5.1.0 (22 Oct 2026).
- **Licence:** "BSD License". The exact BSD variant couldn't be read; the licence file was refused. I'll read it from the installed package before pinning.
- **Wheel:** `reportlab-5.1.3-py3-none-any.whl`, 2.0 MB, pure Python. Requires Python `>=3.10, <4`; our venv is 3.12. The optional extras (`accel`, `pycairo`, `bidi`, `shaping`) **aren't needed**.
- **Barcode types:** the appendix lists Codabar, Code11, Code128, Code128Auto, EAN13, EAN5, **EAN8**, ECC200DataMatrix, Extended39, Extended93, FIM, I2of5, ISBN, MSI, POSTNET, **QR**, Standard39, Standard93, **UPCA** and USPS_4State.
- **Not confirmed from the docs:** the widget parameters for bar width, quiet zone and human-readable text. I'll check them against the installed code in 7.1, and the layout tests will measure the output.

**The currency sign.** ReportLab's 14 built-in fonts aren't documented as containing "₵" (U+20B5). Two ways to handle it:
- **Proposed:** print **"GHS 12.50"** with the built-in fonts. This needs no font file, and it matches how receipts already show money.
- **Alternative:** embed an openly licensed font that has "₵", for example from the Noto or DejaVu families. That would be a download for you to approve, with its licence checked first.

**Barcode sizes at 203 dpi.** One printer dot is 0.125 mm (8 dots per mm, as the Xprinter, TSC and Zebra spec sheets state). Bars are drawn as whole dots, for example 2 or 3 dots for the narrowest bar. A barcode that can't fit the label at that width is refused at preview (doc 22 §5.4).

## 3. In-store barcodes (GS1)

Sources:
- the GS1 prefix table at [gs1.org/prefixes](https://gs1.org/prefixes) and GS1's RCN clarification [GSCN 23-006](https://www.gs1.org/docs/barcodes/GSCN-23-006-RCN.pdf), as quoted in search results (gs1.org refused direct reading);
- GS1 Canada's copy of the [General Specifications v17](https://www.gs1ca.org/files/GS1_General_Specifications_V17.pdf) (downloaded but not readable as text here);
- [gs1gh.org](https://www.gs1gh.org/) and its barcode and standards pages.

- **040–049:** "used to issue GS1 Restricted Circulation Numbers **within a company**". This is the range for a shop numbering its own products.
- **200–299** (and 020–029): restricted circulation **within a geographic region**, "defined by the Member Organisation". This is often used for weighed or priced items. GS1 Ghana's website doesn't publish how it uses these, so **we stay out of them.**
- **Restricted circulation numbers** are "restricted to a given geographic region or for use within a company". They must never leave the shop: not on goods sold to another business, not sent to suppliers.
- **GS1 Ghana** sells real barcodes to members: "Become a GS1 member to request unique barcodes for your business". The screen will point there for shops that supply other shops.
- **Check digit:** GS1's own page couldn't be read here. In 7.1 the calculation is tested against barcodes from real products (on packaging) and the worked examples in GS1's specification, when you or I can open it.

**Changes this makes:**
- doc 05 §10 and doc 22 §5.4 / D7-7 are corrected to "040–049, in-store only";
- an in-store EAN-13 is **"04", then 10 digits the business chooses, then the check digit**. Each business counts upward from `04 0000000001` within its own records (unique per business, already enforced by `barcode_unique_code`);
- a code copied between businesses is meaningless, which is the intended behaviour.

## 4. Electron

Sources: [releases.electronjs.org](https://releases.electronjs.org/), [electron-timelines](https://www.electronjs.org/docs/latest/tutorial/electron-timelines), [security](https://www.electronjs.org/docs/latest/tutorial/security), [web-contents](https://www.electronjs.org/docs/latest/api/web-contents), [safe-storage](https://www.electronjs.org/docs/latest/api/safe-storage), [protocol](https://www.electronjs.org/docs/latest/api/protocol), [session](https://www.electronjs.org/docs/latest/api/session), [forge-overview](https://www.electronjs.org/docs/latest/tutorial/forge-overview), [code-signing](https://www.electronjs.org/docs/latest/tutorial/code-signing), [electronforge.io](https://www.electronforge.io/), [electron.build](https://www.electron.build/), [Azure Artifact Signing overview](https://learn.microsoft.com/en-us/azure/trusted-signing/overview).

**Versions:**
- Latest stable is **45.6.1** (3 Dec 2026; Chromium 156, Node.js 24.23). 44.12.1 and 43.9.1 were released the same day.
- 46 is in alpha. "The latest three stable major versions are supported", with a new major every 8 weeks.
- So each major is supported for roughly 6 months, and **staying supported means an upgrade about every 2 months**. Auto-update (Phase 8) is what makes this workable for shops.

**Serving the app:**
- `protocol.registerSchemesAsPrivileged` (before `ready`, called once) plus `protocol.handle('app', …)` serve the bundled static export from `app://`.
- The docs' own example checks that the resolved path stays inside the bundle, and we do the same.
- Checklist item 18 asks for exactly this: "Avoid usage of the file:// protocol and prefer usage of custom protocols".

**Security checklist** (20 items, all titles read). The ones that apply, and how:

| # | Item | How |
|---|---|---|
| 1 | Only load secure content | Only `app://` and the API address (HTTPS, or the local server with a pinned certificate) |
| 2–4 | No Node integration; context isolation; process sandboxing | Window settings, checked by a test |
| 5 | Handle permission requests | Deny all (camera and others) except what a feature needs |
| 6, 8–10 | Keep `webSecurity` on; no insecure content; no experimental features; no `enableBlinkFeatures` | Window settings, checked by a test |
| 7 | Content Security Policy | Set on `app://` responses: scripts from self only, `connect-src` limited to the API address |
| 11–12 | `<webview>` | Not used; its creation is refused |
| 13–14 | Limit navigation and new windows | `will-navigate` and `setWindowOpenHandler` deny everything outside `app://` |
| 15 | `shell.openExternal` | Only `https:` links from a fixed list (for example Paystack checkout), never page-supplied text |
| 16 | Current Electron | The upgrade cadence above |
| 17 | Validate IPC senders | Every handler checks the sender's frame is `app://` and checks each argument |
| 19 | Fuses | Turn off `RunAsNode` and Node options and inspect arguments in packaged builds. The exact fuse list is read when Forge is installed |
| 20 | Don't expose Electron APIs | The preload exposes only `window.acposDesktop`'s fixed calls |

**Tokens:** on Windows, `safeStorage` keys are generated or "protected via DPAPI". That protects data "from other users on the same machine, but not from other apps running in the same userspace". The **synchronous API is deprecated and will be removed in Electron 46**, so we use `encryptStringAsync` and `decryptStringAsync` from the start.

**Local server certificate:**
- `session.setCertificateVerifyProc` receives the hostname, the certificate and Chromium's verdict, and can accept (0) or refuse (−2).
- The pinning plan (doc 22 §5.6): accept the local server only when the certificate matches the fingerprint taken at setup. Whether the certificate object carries a ready fingerprint field wasn't confirmed; if not, we hash its data ourselves. I'll check this in 7.4.

**Printing** (web-contents API):
- `print({silent: true, deviceName, pageSize, margins, …})` prints the window's page to a named printer **through its driver**. `deviceName` must be "the system-defined name". `pageSize` takes named sizes or a width and height in microns.
- `getPrintersAsync()` lists printers.
- `printToPDF` makes a PDF from a page.
- **There is no API to send raw bytes or a PDF file to a printer.**

So in the desktop app:
- **Receipts:** the 58 / 80 mm HTML layout is loaded in a hidden window and printed silently to the chosen printer. This works with any printer that has a Windows driver, USB included.
- **Raw ESC/POS:** sent over a plain TCP connection from the main process, using Node's built-in `net`, with no new dependency. **Network printers only.** Port 9100 is the usual raw printing port, but no manufacturer page I read states it, so the session confirms it.
- **USB printers with raw ESC/POS** would need a native USB or spooler module, rebuilt for every Electron upgrade. **Not proposed.** USB printers use the driver path.
- **Labels:** the label PDF from the server opens and prints **through the print dialog**, in a browser or the desktop app. Printing a PDF silently would need a second, HTML-based label renderer, or a third-party PDF printing program; both are rejected (ADR-053).

**Packaging and signing:**
- **Forge**:
  - The Electron docs describe it as "a tool for packaging and publishing Electron applications", and call it a "collection of the official Electron tools".
  - On signing, they say Forge "is the recommended way to sign your app as well as your Squirrel.Windows and WiX MSI installers".
- **electron-builder** is listed under "Alternative tooling", "maintained by members of the Electron community". The stable version is 26.
- **Unsigned apps:** "Both Windows and macOS prevent users from running unsigned applications". Users can still run them, but only "through multiple advanced and manual steps".
- **OV certificates:** since June 2023, Microsoft wants EV certificates for software signing, and OV certificates "no longer provide benefits".
  - EV keys must live on certified hardware.
  - The resellers named are DigiCert, GlobalSign, Sectigo and SSL.com. No prices are given: "Prices vary".
- **Azure Artifact Signing** (formerly Trusted Signing): the Electron docs call it "the cheapest option", and say it "is currently limited to developers in certain countries". Neither page I read lists those countries or a price. **Whether a Ghanaian business qualifies is an open question for you before customers** (D7-5).

## 5. Printer command sets

| Set | What I could read | Gap |
|---|---|---|
| **ESC/POS** (Epson, and "emulated" by Xprinter and others) | Epson's [command reference](https://download4.epson.biz/sec_pubs/pos/reference_en/escpos/index.html) asks visitors to **agree to terms of use** that say "You agree to use the Materials only with the corresponding Epson brand products". I didn't accept them, and automated reading was refused (403). Search results quote Epson's page: `ESC p` "Generate pulse" with ON and OFF times in units of 2 ms (sample `ESC "p" 0 2 20`, drawer pin 2); `GS V` "Select cut mode and cut paper" in four forms (sample `GS "V" 66 0`, partial cut) | Full byte layouts. **Use the chosen printer's own programming manual** (Xprinter publishes SDKs and manuals per model), and check the output in the session |
| **TSPL** (TSC; Xprinter label printers list "TSPL") | TSC's site lists its TE series with "TSPL-EZD" | The manual wasn't found on the pages read. Only needed if the driver path fails (D7-4) |
| **ZPL / EPL** (Zebra) | Zebra's ZD230 sheet lists ZPL II and EPL2 | As TSPL: only if needed |

Under D7-4, **labels need no printer language in Phase 7**: they print from the PDF through the driver. ESC/POS is needed only for **network** receipt printers, and only for the cut and the drawer pulse; plain text could go through the driver.

## 6. Printer shortlist for your session

These come from the manufacturers' own pages. Availability and prices in Ghana weren't checked: please ask your usual supplier. Model names vary by revision, so check the exact model on the box against the page.

| Role | Model | What its official page says | Why on the list |
|---|---|---|---|
| Receipt, 80 mm | **Xprinter XP-Q80K** ([xprintertech.com/xp-q80k](https://www.xprintertech.com/xp-q80k)) | 80 mm paper, 72 mm print width; "ESC/POS"; interfaces from USB up to USB+Serial+LAN; cash drawer output DC 24 V / 1 A; partial auto cutter; Windows driver. A second page under the same name gives different speeds and interfaces | Common, low-cost brand. **Get the USB+LAN version** so both print paths can be tested |
| Receipt, 80 mm (reference) | **Epson TM-T20III** ([Technical Reference Guide](https://files.support.epson.com/pdf/pos/bulk/tm-t20iii_trg_en_reva.pdf), [epson.eu](https://www.epson.eu/en_EU/products/printers/pos-printers/pos-printers/pc-pos-printers/epson-tm-t20iii-series/p/28271)) | Two models: USB+serial, or Ethernet (with USB); ESC/POS; RJ12 drawer kick connector with outputs on pins 2 and 5 | The original ESC/POS maker; a reference if the Xprinter behaves oddly. Interface chosen when buying |
| Receipt, 58 mm | **Xprinter XP-58IIHV** ([xprintertech.com/xp-58iihv](https://www.xprintertech.com/xp-58iihv)) | 57.5 mm paper, 48 mm print width, 203 dpi; ESC/POS; "USB / USB+Bluetooth / USB+Lan"; Windows driver | Only if a shop uses 58 mm paper; optional for the session |
| Label printer, 3 inch | **Xprinter XP-365B** ([page](https://www.xprintertech.com/xp-365b-xp-365bm-3-inch-label-printer)) | 203 dpi; 76 mm print width; media 20–82 mm; TSPL and ESC/POS; USB with LAN, Wi-Fi or Bluetooth options; Windows driver | Fits 50 × 30 and 40 × 25 mm labels; low cost |
| Label printer, 4 inch | **Xprinter XP-420B** ([page](https://www.xprintertech.com/xp-420b-thermal-label-printer.html)), or **Zebra ZD230** ([spec sheet](https://www.zebra.com/content/dam/zebra_dam/en/spec-sheets/zd230-spec-sheet-en-us.pdf)), or **TSC TE200** ([page](https://emea.tscprinters.com/en/products/te-series-4-inch-performance-desktop-printers)) | XP-420B: 203 dpi, 108 mm, TSPL/EPL/ZPL/DPL, USB. ZD230: 203 dpi, 104 mm, ZPL II and EPL2, USB standard. TE200: 203 dpi, 108 mm, USB | Only if you want wider labels; any **one** label printer is enough |
| Cash drawer | Any drawer with an **RJ11/RJ12 cable to the receipt printer**, rated for the printer's drawer output (24 V on the two above) | Matched to the printer | Opens through the printer (doc 22 §5.7) |
| Scanner | The one you already have (keyboard-wedge, USB) | — | Scans the printed labels back |
| Labels and paper | 80 mm (and/or 58 mm) thermal rolls; direct-thermal labels, 50 × 30 mm and 40 × 25 mm, with gaps; A4 sticker sheets (for example 65 or 21 per sheet) | — | For the templates in doc 22 §5.2 |

**Minimum for the session:** one 80 mm receipt printer with USB and LAN, one 3-inch label printer, one cash drawer, your scanner, and paper and labels.

## 7. Open questions

1. **Code signing before customers:** is a Ghanaian business eligible for Azure Artifact Signing, and at what price? Or what does an EV certificate cost from one of the named resellers? *(Yours to find out; I don't contact vendors.)*
2. **The drawer on USB printers:** some Windows drivers can open the drawer before or after printing. No page I read confirms this for the shortlisted models. The session will tell. If they can't, the drawer needs a network printer or a later native module.
3. **Port 9100** for raw printing on the LAN models: confirmed in the session.
4. **GS1 Ghana:** whether it reserves any of 200–299 for weighed goods in Ghana. That only matters for scales, which are out of scope.

## 8. What happens next

- ADR-053 and ADR-054 are proposed below. On your decision, **7.1 starts with your yes to download ReportLab 5.1.3** (pinned).
- **Electron and Forge** downloads wait for 7.4, and I'll state the sizes when I ask.
- `docs/hardware-matrix.md` is created empty and is filled in step 7.6.
