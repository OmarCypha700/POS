# 29a — Second screen: your hardware check (step 29.7)

**Why:** everything in [doc 29](29-SECOND-SCREEN-PLAN.md) is built and tested without hardware. Four things have only been tested with pretend parts, so only you can confirm them: a real second monitor, a real till, a real Paystack QR, and the logo on real receipt printers. When this is done, exit criteria 1, 2, 7, 8 and 9 are fully met, and the monitor gets a row in [hardware-matrix.md](hardware-matrix.md).

**Who and how long:** the product owner, at the Windows PC from [doc 23](23-HARDWARE-SESSION.md) (it may be the same session). About 45 minutes. Use made-up products only. Fill in §6 as you go; photos help.

**What you need**

| Item | Notes |
|---|---|
| The Windows PC with the desktop app | Built from the committed version (`01f5a56` or later). Signed in as the owner, with a server it can reach |
| A second monitor | Any monitor or TV on HDMI, DisplayPort or USB-C. Set Windows to **Extend these displays** (Settings → System → Display) |
| Your receipt printer(s) | The ones from doc 23. A 58 mm printer too if you have one |
| A phone | To scan the payment QR |
| A Paystack **test** account | Test mode only, no real money. The server needs its test key set as an environment variable (ADR-063); on the demo server the fake provider shows the same screens but no real QR page |
| A logo file | Any PNG or JPEG of your shop, ideally with a clear background |

## 1. Get ready (5 min)

1. **Settings → Customer screen** (owner): **Add logo**; **Add promotion** twice (a headline, and a picture); **Show preview** and check the preview.
2. **Settings → Features:** turn on **Customer screen**. Then, further down, **Customer screen on this till → On for this till**.
3. Confirm Windows shows two monitors and the app is on the main one.

## 2. The screen opens on the second monitor (exit criterion 7)

| # | Do | You should see |
|---|---|---|
| 2.1 | Go to **Checkout** | The Customer screen button says **Customer screen** (not "Connect a second monitor"), and the window opens by itself, **full screen on the second monitor**, with the logo, shop name and a rotating promotion every 8 seconds |
| 2.2 | Press **Close customer screen**, then **Customer screen** | It closes, then opens again on the same monitor |
| 2.3 | Move the till window to the second monitor and reopen the customer screen | It opens on the *other* monitor, never on the till's own |
| 2.4 | Unplug the second monitor | The window closes. The till carries on, and the button says to connect a second monitor |
| 2.5 | Plug it back in | Within a few seconds the button is available again. Press it |
| 2.6 | Close the app and start it again with the monitor connected | The screen remembers its monitor |
| 2.7 | With the monitor disconnected, start the app | Nothing opens, and checkout behaves as before |

## 3. A real sale, offline (exit criteria 1 and 2)

1. Switch the PC's internet **off** (unplug the cable or turn off Wi-Fi).
2. Scan or tap two products: the screen lists them with the total. Add a discount: it shows the discount.
3. Type the cash given: it shows **Cash** and the **Change**. Complete the sale: **Thank you**, then the logo and promotions after 8 seconds.
4. Check the customer screen **never** shows a customer's name, who served, cost, stock or the receipt number.
5. Note whether the sale felt any slower than with the customer screen off (switch it off in Settings and compare).
6. Switch the internet back on.

## 4. A real Paystack QR (exit criterion 1, paying phase)

1. Online, with Paystack **test** keys on the server and the payment account connected (doc 21).
2. Tap a product, then **Online payment → QR code**. The QR appears on the till **and** on the customer screen, with "Scan to pay".
3. Scan it from the customer screen with your phone. Pay with a Paystack test card or the test mobile money.
4. The customer screen moves to **Paid** and the change, then **Thank you**.
5. Note: was the QR large enough to scan from a normal customer distance? Any glare or blur?

## 5. The logo on each receipt printer (exit criterion 8)

For each printer (80 mm and 58 mm if you have both), in each way it can print:

| # | Do | You should see |
|---|---|---|
| 5.1 | **Settings → Receipt paper**, then **Print a test receipt** through the print dialog | The logo at the top, black and white, in the middle, above the shop name |
| 5.2 | Desktop app, printer set to the **network** way (doc 23 §4): **Print a test receipt** | The logo prints as a picture at the top, about 60% of the width or less, centred, and the text below it is normal |
| 5.3 | Same printer: make a real sale and print | Same, and the cash drawer still opens |
| 5.4 | Print a **copy** of the sale | The COPY line, the logo, then the receipt |
| 5.5 | **Settings → printers**, turn off **Print the shop logo**, print again | The receipt prints without the logo, nothing else changes |
| 5.6 | Remove the logo in Settings → Customer screen, print again | The receipt is exactly as before logos existed |
| 5.7 | Switch the internet off, print a receipt | The logo is still there |

If the picture prints as stripes or garbage, a different size, or not centred, note it: the dot sizes (576 dots at 80 mm, 384 at 58 mm) and the raster command (`GS v 0`) are the things to check against the printer's manual.

## 6. Results (fill in)

| Check | Result (OK / problem) | Notes |
|---|---|---|
| Monitor: make and model, connection, resolution | | |
| 2.1 to 2.7 | | |
| 3 (offline sale, nothing private shown, not slower) | | |
| 4 (Paystack test QR scanned from the screen) | | |
| 5 printer 1: make and model, paper | | |
| 5.1 to 5.7 for printer 1 | | |
| 5 printer 2 (if any) | | |
| Anything odd | | |

## 7. After the session

- Copy the monitor and each printer's result into [hardware-matrix.md](hardware-matrix.md) (a new **Customer displays** table is there, and the receipt printer rows get the logo result in Notes).
- Send the filled-in §6 with any photos. I'll fix what failed, then mark step 29.7 and exit criteria 1, 2, 7, 8 and 9 done in doc 29.
