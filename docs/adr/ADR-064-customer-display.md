# ADR-064: The customer display (second screen)

**Status:** **Accepted** on 15 Dec 2026, with the defaults of doc 29 §8, which the product owner accepted that day. Logo on receipts added to the scope the same day.
**Builds on:**
- ADR-062 (module switches);
- doc 22 (the desktop app and hardware bridge; customer displays were out of scope there);
- doc 11 (the offline till);
- doc 29.

## Problem
- Shops want a screen facing the customer: the shop's identity and promotions when idle, then the items, total, payment and change during a sale.
- It must work offline, must never slow or block a sale, and must never show what the customer shouldn't see.
- The desktop app refuses to open extra windows (`setWindowOpenHandler` denies), so the way a second window is opened has to be decided.
- The business has no logo and no promotions today.

## Decision

### 1. Two windows of the same app, joined by a browser channel
- The till sends a snapshot through `BroadcastChannel`; the display only draws it. No server is involved, so it works offline and adds no delay.
- The display can send exactly one message: "send me the current snapshot". It cannot change a sale.
- The channel sits behind a tiny interface, so a later tablet or phone display over the network can send the same snapshot.

### 2. The snapshot is built from an allow-list
- Only named fields are sent: items (name, quantity, line price), discounts, total, payments, change or amount still to pay, a phase, and a Paystack QR address while paying.
- The customer's name or balance, staff names, cost prices, stock levels, receipt numbers and cashier warnings are **never** sent.
- A test fails if a field outside the list reaches the snapshot. A field added to the cart later is not sent by accident.

### 3. The desktop app opens the display itself
- The till window asks main through a checked IPC call (`display.open`, `display.close`). Main opens one window on the first display that is not the till's, full screen, and remembers the choice.
- The display window has **no preload, no node access** and a locked address. It receives messages and nothing else. The security test checks each.
- In a browser the till has a **Customer screen** button; the cashier places the window by hand.

### 4. A per-till switch, off by default
- It is a display module under ADR-062: plan, switch and permission. With it off, the till shows no button and the desktop app opens nothing.

### 5. The logo and promotions live in the business record
- `Organisation.display_logo` holds one image as a data URL, resized in the browser to at most 600 px wide, 300 KB at most. `DisplaySlide` holds promotions: a picture, or a headline with a line of text, with optional start and end dates, a position and an on/off switch.
- No file storage is needed on a shared server. The images travel with the business in export and move, and are copied to each till so the idle screen works offline.
- Slides are **posters, not discounts**: no price, no rule. The till never applies one.
- A new permission, `organisations.display.manage`, held by owners and general managers by default. Changes are audited. Both tables are per business and covered by the isolation tests.

### 6. The logo also prints on receipts
- The same logo is printed at the top of receipts: on screen, shared and printed, at 58 and 80 mm. It is turned into a one-colour image sized to the paper; a raw ESC/POS printer gets it as a raster image.
- A receipt with no logo is unchanged. Any failure to draw the logo prints the receipt without it: a receipt is never held back for a picture.
- The logo is cached on the till like the other receipt details, so offline receipts show it.

## What was rejected
- **The server relaying snapshots:** needs the internet, adds delay, and sends customer-facing data through a server for nothing.
- **A page opening the window itself in the desktop app:** it would mean lifting the window-open ban for pages. The main process opens it instead.
- **Uploaded files for images:** needs file storage and backups on a shared server, and complicates export and move. Small resized images in the record avoid both.
- **Showing the customer's name:** the owner decided against it.
- **A tablet or phone as the display now:** it needs a network channel and a pairing and security design; left to a later phase.

## Consequences
- The export format gets a new minor version (logo and slides). Older packages import with no logo and no slides.
- Receipt layouts, text output and tests (step 7.3's work) gain an optional logo block.
- The desktop security test grows by one window.
- A business with many large slides makes its first sync bigger; the size limits keep that small.
