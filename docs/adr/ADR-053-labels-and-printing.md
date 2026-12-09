# ADR-053: Labels, barcodes and printing paths

**Status:** **Accepted** by the product owner on 6 Dec 2026. Proposed in step 7.0 from spike S10 ([spikes/S10-printing.md](../spikes/S10-printing.md)).

## Problem
PRD §7.9 asks for labels from product records with a preview, common thermal sizes, barcodes, and stale-label tracking. It also rules out claims of universal printer support. ADR-027 says PDF/A4 first, with thermal printing only through tested paths. Doc 22 accepted the defaults D7-1 to D7-12. S10 checked what the libraries and Electron actually offer.

## Decision
- **One renderer:** label PDFs are made on the server with **ReportLab 5.1.3** (BSD, pure Python), pinned. Its barcode module draws **EAN-13, EAN-8, UPC-A, Code 128 and QR**. No `python-barcode`.
- **Money on labels** is printed as **"GHS 12.50"** in the built-in fonts. A font with "₵" comes only if you ask, and needs a font download and a licence check.
- **In-store barcodes** use the GS1 range for numbers **within a company: 040–049**:
  - the form is "04" + 10 digits + check digit;
  - only on request;
  - shown as in-store only.

  **200–299 is not used.** It is regional, and GS1 Ghana defines it. This corrects doc 05 §10 and doc 22 D7-7.
- **Labels print from that PDF through the print dialog**, in any browser or the desktop app. There is no silent label printing and no TSPL/ZPL in Phase 7, unless your hardware session shows the driver path is unusable.
- **Receipts:**
  - **Any browser:** the 58 / 80 mm HTML layout through the print dialog.
  - **Desktop app:** the same layout printed **silently** to the till's printer through its Windows driver.
  - **Desktop app with a network printer that is in the hardware matrix:** raw **ESC/POS** over TCP, adding the cut and drawer pulse.
- **ESC/POS** bytes come from a pure-JS builder written from the **tested printer's own manual**, with byte-for-byte tests. Epson's reference is not used, because its terms limit its materials to Epson products.
- **Supported** means listed in `docs/hardware-matrix.md` after the owner's session. Nothing else is claimed.

## Alternatives considered
1. **Labels as HTML in the browser, printed with CSS page sizes.** Works offline, but browsers scale and add margins differently, and preview and print could differ.
2. **A second label renderer for silent printing** (HTML or raw TSPL/ZPL). That means two renderers that can drift apart. It's kept as a fallback only if the session needs it.
3. **A third-party PDF printing program**, as some Node tools bundle. That is an extra program and licence on every till, for back-office work that a dialog handles.
4. **A native USB module for raw printing to USB printers.** It has to be rebuilt for each Electron upgrade, which comes every 8 weeks. USB printers use the driver instead.
5. **The 200–299 range for in-store codes.** It's regional in GS1's table and Ghana's use of it is unpublished, so it could clash with weighed-goods codes.

## Consequences
- New backend dependency: ReportLab (download needs the owner's yes, in 7.1).
- Labels need the internet (D7-1). Receipts keep working offline in every case.
- The cash drawer opens automatically only with network printers, or with USB printers whose driver can do it. The session finds out which.
- Doc 05 §10 and doc 22 §5.4 / D7-7 are corrected to 040–049.
