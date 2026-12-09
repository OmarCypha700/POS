# 23 — Hardware Session: Printers, Drawer and Scanner (step 7.6)

**Why:** a device counts as supported only once it has been tried in a recorded session (PRD §7.9, ADR-053, [hardware-matrix.md](hardware-matrix.md)). Step 7.5 was checked only against a pretend printer. This session tries the real devices: receipts, labels, the cash drawer and the scanner, with the test pages and real sales. Phase 7's hardware criterion is met when the matrix lists what worked, the connection and settings used, and what didn't.

**Who:** the product owner, at one Windows PC with the hardware. About 2 hours, plus driver installs. No developer tools are needed. Use made-up products only.

**What you need**

| Item | Notes |
|---|---|
| A Windows 10 or 11 PC | The till for this session. It needs a USB port free for each device, and the shop's network (cable or Wi-Fi) |
| The desktop app | `AlfaCalixPOS-Setup.exe` from us (built from this version). It's unsigned for now, so Windows SmartScreen warns: **More info → Run anyway** (D7-5) |
| A server for it to use | The shop's local server from doc 17 (updated to this version), or the online address we give you. Sign in as the owner |
| An 80 mm receipt printer | Ideally with **both USB and network (LAN)**, so both ways of printing can be tried (S10 §6 suggests the Xprinter XP-Q80K USB+LAN, or an Epson TM-T20III as a reference). A 58 mm printer is optional |
| A cash drawer | One that plugs into the receipt printer with an RJ11/RJ12 cable, rated for the printer's drawer output |
| A label printer | Any one, e.g. a 3-inch Xprinter XP-365B. Direct-thermal labels 50 × 30 mm and/or 40 × 25 mm, with gaps |
| An A4 printer (optional) | Your office printer, with A4 sticker sheets (65 or 21 per sheet) |
| Your barcode scanner | USB, the kind that types what it scans |
| Paper | Receipt rolls for each printer |
| Each device's box or label | You'll copy the exact make and model into the results |
| This page, printed or on a second screen | Fill in §9 as you go. Photos of the printouts help a lot |

Drivers and setup tools come from each maker's own website or the disc in the box. Download and install them yourself; check the model on the box against the page.

---

## 1. Before you start (15 min)

1. Install each printer's **Windows driver** (from the maker). In **Windows Settings → Bluetooth & devices → Printers & scanners**, each printer appears under its own name. Print Windows' own **test page** from there (printer → **Printer properties → Print Test Page**).
2. Print the receipt printer's **self-test page**. On most models: printer off, hold the **Feed** button, switch on, release. It shows the model, firmware, and for network models the **IP address**. Keep this page.
3. For the network test, plug the receipt printer into the shop's router with a network cable. Compare its IP address with the PC's (PowerShell: `ipconfig`, the **IPv4 Address** line). The first three numbers must match, e.g. `192.168.1.50` and `192.168.1.23`. If they differ, change the printer's address with the maker's tool or note it and skip §4.
4. Plug the **cash drawer's cable into the receipt printer** (the socket marked DK or DRAWER), not into the PC.
5. Install the desktop app, open it, choose your server (**In the shop**: type the fingerprint from the local server's setup page; or **Online**), and sign in as the owner. On **Checkout**, choose the register (e.g. **Till 1**).
6. Make three products for the session (**Products → Add product**): `Milo 400g` 35.00, `Sugar 1kg` 15.00, `Bread` 10.00, stock counted at 20 each. Give Milo a **real barcode** from a product you have (type the numbers under the bars). Leave Sugar and Bread without one.
7. If there's no cashier yet: **Staff → Add a person**, role **Cashier**, for this till.
8. Open a shift on this till: the yellow **Open the till** card on **Checkout**, cash in the drawer `0`, **Open shift**. (If the card doesn't show, turn shifts on in **Settings → Till shifts** first.) Drawer openings are listed on the shift in §8.

✔ Record: Windows' test page printed on each printer; the self-test page's model and firmware; the receipt printer's IP address; the app signed in.

## 2. Receipts through the print dialog (any printer) (15 min)

This is how receipts print in any browser, and the app's default.

1. **Settings → Receipt paper at this till**: choose **80 mm** (or 58 mm for a 58 mm printer), **Save**.
2. Press **Print a test receipt**. In the dialog: choose the receipt printer, **Margins: None**, turn **Headers and footers** off, scale **100 %** / **Default**. Print.
3. Check the paper: the text is not cut off on either side, the lines are straight, and the receipt isn't followed by a long blank stretch.
4. Make a sale of **2 × Milo**, cash, tendered 100. On the receipt, press **Print** and print it the same way. Then **Print a copy**: the copy says **COPY · printed again …** at the top.

✔ Record: the dialog settings that worked; anything cut off; whether the printer cut the paper by itself.

## 3. Receipts straight to the printer (USB, Windows driver) (15 min)

1. **Settings → Receipt printer and cash drawer on this computer**:
   - **How receipts print:** **Straight to a printer on this computer**;
   - **Receipt printer:** the receipt printer's name;
   - tick **Print the receipt by itself after each sale**;
   - **Save**.
2. Press **Print a test receipt** (in the card above). No dialog appears; the receipt prints.
3. Sell **1 × Bread**, cash. The receipt prints by itself, with no dialog.
4. In the printer's Windows settings (**Printing preferences**), note the paper size and any cut setting you had to change to make 2–3 come out right.

✔ Record: printed with no dialog ✔/✘; the receipt's width and length right; the paper cut ✔/✘ and how (driver setting or not at all).

## 4. Receipts on the network, and the cash drawer (20 min)

Skip this section if the printer has no network socket, and note it.

1. In the same card:
   - **How receipts print:** **Straight to a receipt printer on the shop's network**;
   - **Printer address:** the IP from the self-test page; **Port:** `9100` (unless the self-test page says otherwise);
   - tick **Print the receipt by itself after each sale**;
   - tick **A cash drawer is plugged into this printer**, and **Open it on cash sales**;
   - **Drawer connector:** **Pin 2 (most drawers)**;
   - **Save**.
2. Press **Print a test receipt** (card above). Check the test page:
   - the **ruler** of 48 numbers (32 on 58 mm) fits on one line exactly;
   - **Bold**, **Large**, and **Left / Centre / Right** look as named;
   - the paper is **cut** below the last line.
3. Press **Test the drawer**. The drawer opens. If it doesn't, change **Drawer connector** to **Pin 5**, **Save**, and try again.
4. Sell **1 × Sugar**, **cash**, tendered 20. The drawer opens and the receipt prints and cuts. Check **Change GHS 5.00** is on the paper.
5. Sell **1 × Bread** paid by **MoMo** (type any reference). The receipt prints; the drawer **stays shut**.
6. On **Checkout**, press **Open drawer**, type `Change for a customer`, **Open the drawer**. It opens; the till says **Drawer opened. This is recorded.**
7. Sign out, sign in as the **cashier**. There is **no Open drawer** button. Sell **1 × Bread** cash: the drawer still opens. Sign back in as the owner.

✔ Record: the address and port; the test page's ruler fits ✔/✘; cut ✔/✘; the drawer pin that worked; the drawer opened on the cash sale, stayed shut for MoMo, opened with **Open drawer**; the cashier had no **Open drawer**.

## 5. When the printer has a problem (10 min)

1. **Switch the receipt printer off.** Sell **1 × Bread**, cash.
   - The sale completes and the receipt shows on screen.
   - Below it: **Receipt not printed: …** with **Print again**. In network mode, also a line that the cash drawer didn't open.
2. Switch the printer on, wait for it to be ready, and press **Print again**. The receipt prints, **without** a COPY line.
3. Open the paper cover (or take the roll out) and sell once more. Note what the till says, then close it and **Print again**.
4. If you used §4, also unplug the printer's **network cable** and sell once; note the message, plug it back.

✔ Record: each sale completed ✔; the message the till showed each time (word for word, or a photo); **Print again** worked ✔/✘.

## 6. Labels (25 min)

Labels always print **through the print dialog**, from a PDF (ADR-053).

1. Set the label printer up with the maker's instructions for **labels with gaps**, and let it measure the labels (often a **calibrate** button press, or a setting in the driver). In its Windows **Printing preferences**, set the paper to the label size, e.g. **50 × 30 mm**.
2. **Labels → Label templates**: on **Shelf label 50 × 30 mm (label printer)** (or **Barcode sticker 40 × 25 mm** for that size), press **Test page**.
3. The PDF shows in the page. Press **Print**, choose the label printer, scale **Actual size** / **100 %** (never "Fit"), and print. One label per barcode type comes out: EAN-13, EAN-8, UPC-A, Code 128 and QR, each with your shop's name and today's date. If the page says some were **left out**, note which.
4. Scan each test label on the **Checkout** page (no need to click anywhere first). No product has these barcodes, so the till says **No product has the barcode …**: that number is what the scanner read. Compare it with the number printed under the bars. For the QR code it should read `ACPOS TEST QR`, for Code 128 `ACPOS-TEST-128`. Many scanners read only line barcodes, not QR: note it, that's fine.
5. On **Labels → Print labels**: template as in step 2, **Prices for** your branch; add **Milo**, **Sugar** and **Bread**, 2 copies each. **Preview**, then **Print 6 labels**, and print the PDF as in step 3.
6. Sugar and Bread have no barcode: use **Give these products barcodes** on the Labels page first, then print them again. Their new barcodes start with **04** (in-store).
7. Scan each printed label at **Checkout**: each one adds the right product to the sale. Clear the sale afterwards (or complete it).
8. If the text or barcodes are shifted, change the template: **Copy** it, then **Change** on the copy, adjust the sizes by a millimetre, and print a **Test page** again. Note what you changed.
9. **Optional, A4 sheets:** on the office printer, press **Test page** on **A4 sheet, 21 shelf labels** (or 65 stickers). Print at **Actual size**, then hold the page against a sticker sheet up to the light. If it lines up, print on the sticker sheet.

✔ Record: the label printer's driver settings that worked; each barcode type scanned ✔/✘; Milo, Sugar, Bread labels scan to the right product ✔/✘; template changes, if any; A4 alignment ✔/✘.

## 7. Scanner on its own (5 min)

1. At **Checkout**, scan Milo's real product: it's added to the sale.
2. Scan it again: the quantity goes to 2.
3. Scan the same Milo barcode from the printed label, and from the phone screen if your scanner reads screens.

✔ Record: the scanner's make and model; how it's connected; whether it needed any setting (e.g. "add Enter after scan").

## 8. Check the records (10 min)

1. **Shifts**: open this till's shift. Under **Cash drawer opened**, every opening is listed with the time and who opened it. Openings without a sale (**Test the drawer**, **Open drawer**) are in **bold**, with their note.
2. **Audit log**: the same openings appear as "… opened the cash drawer at Till 1 (…)".
3. No opening is listed for the sales in §5 where the drawer didn't open.
4. **Settings → Receipt printer and cash drawer**: set it back to how you want this PC to work day to day, and **Save**.

✔ Record: the number of openings on the shift and in the audit log, and whether they matched what you did.

## 9. Results

Fill this in and send it back (photos of the printouts are welcome). We copy it into [hardware-matrix.md](hardware-matrix.md).

**Devices**

| Device | Make and model (as on the box) | Connection used | Driver / firmware version | Paper or labels used |
|---|---|---|---|---|
| Receipt printer | | USB / network / both | | 80 / 58 mm |
| Cash drawer | | Into the receipt printer | — | — |
| Label printer | | | | ___ × ___ mm |
| A4 printer (optional) | | | | Sheet: |
| Scanner | | | — | — |

PC: Windows version ________, the installer's file date ________, server: local / online.

**Checks**

| # | Check | Expected | Result (✔/✘, what you saw) |
|---|---|---|---|
| 1 | Windows test page on each printer | Prints | |
| 2 | Receipt through the dialog (§2) | Fits the paper; dialog settings noted | |
| 3 | Reprint marked as a copy | **COPY · printed again** | |
| 4 | Straight to the printer, USB (§3) | No dialog; right size; cut noted | |
| 5 | Auto-print after a sale (§3) | Prints by itself | |
| 6 | Network test page (§4) | Ruler fits one line; styles right; cut | |
| 7 | Drawer test | Opens; pin ___ | |
| 8 | Cash sale | Drawer opens, receipt prints and cuts, change shown | |
| 9 | MoMo sale | Drawer stays shut | |
| 10 | Open drawer with a note; cashier has no button but cash sale opens | As described | |
| 11 | Printer off / no paper / cable out (§5) | Sale completes; message shown; **Print again** works, no COPY | |
| 12 | Label test page (§6) | Five barcode types; left out: ___ | |
| 13 | Each test barcode scans | Numbers match | |
| 14 | Product labels scan to the right product | Milo, Sugar, Bread | |
| 15 | In-store barcodes (04…) print and scan | ✔ | |
| 16 | A4 sheet lines up (optional) | ✔ | |
| 17 | Scanner adds products at Checkout | ✔ | |
| 18 | Openings on the shift and in the audit log | Match what you did; none for §5 failures | |

**The hardware criterion is met** when, for each device you used, checks 1–18 that apply to it are filled in, whether ✔ or ✘. A ✘ is a useful result: the matrix records what didn't work, so it isn't claimed.

## 10. If something goes wrong

- **Nothing prints, through any path:** check Windows' own test page (§1). If that fails too, it's the driver or cable, not the app.
- **The receipt is cut off at the sides through the dialog:** set **Margins: None** and scale **100 %**, and check the paper width in **Settings → Receipt paper at this till** matches the roll.
- **"Straight to a printer" says the printer isn't connected:** the printer is off, or its name in Windows changed. Choose it again in the card and **Save**.
- **The network test says the printer refused the connection or didn't answer:** check the IP address on the self-test page, the cable, and that the PC and printer are on the same network (§1 step 3). Note the exact message.
- **Strange characters on a network receipt:** note which. The app prints only plain letters, numbers and punctuation; anything else prints as `?`, and ₵ prints as "GHS".
- **The drawer doesn't open:** try **Pin 5**; check the cable is in the printer's drawer socket; check the drawer isn't locked with its key.
- **Labels drift down the roll, or print across two labels:** calibrate the printer for gaps again, and check the label size in its **Printing preferences**.
- **A barcode won't scan:** note which type and the label size. Try printing it larger (a template with more space) and note whether that fixes it.
- **Anything else:** don't clear the app's data. Note the time and the message, and take a photo of the screen.
