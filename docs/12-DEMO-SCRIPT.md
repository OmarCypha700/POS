# 12 — Demo Script (Phases 2–3)

A 15-minute walkthrough that shows what the system does today. It was last rehearsed on 2 December 2026 (step 3.8) against freshly reset `python demo.py reset --yes` data, on a phone-sized screen (375 × 812): cashier sale with the receipt details, owner's Today and Settings.

The reset demo already has branch addresses, a phone number and a receipt message (all fictional; no TIN), so receipts look complete from the first sale. Six expense categories are seeded too.

## Before you start

1. On the demo machine:
   ```powershell
   cd "D:\POS Backend\frontend"; npm run build
   cd "D:\POS Backend\backend"; .\.venv\Scripts\python demo.py reset --yes --password "<demo password>"
   .\.venv\Scripts\python demo.py serve
   ```
2. Open **http://localhost:8000** in Chrome or Edge. Offline mode needs `localhost` or HTTPS (doc 10).
3. If a browser has used the demo before, sign out first. A reset creates a new business, so old sign-ins no longer work.

Accounts (all share the demo password): `owner@demo.test`, `manager@demo.test`, `branch@demo.test` (Kumasi only), `cashier@demo.test` (Accra Till 1 only).

## 1. A cashier sets up a till (1 min)

- Sign in as **cashier@demo.test**. The app opens on Checkout and asks which register this device is. Only **Till 1 (R1) · Accra branch** is offered, because that is the only register the cashier may sell at.
- Point out the menu: no Products or Business admin for a cashier.

## 2. Ring up a sale (2 min)

- Tap **Milo 400g** twice and type `6001002` + Enter in the search box (a barcode scanner does the same). Peak Milk is added.
- Tap **GHS 100.00** (or type it): the change is shown. **Complete sale**.
- The receipt switches to **"Sent to the server."** within a couple of seconds. **Print** works with any printer the computer has.
- **Other payment methods (step 3.1):** add **Milo 400g**, press **MoMo** (the amount owed is filled in), change it to `20`, type a reference, press **Split payment** (cash 15.00 is added for the rest), change the cash to `20`. Change shows **GHS 5.00**. The receipt lists both payments and stars the MoMo line: *recorded by the cashier, not verified by this app*. Point out that the app never checks MoMo or card payments; the cashier must look at the confirmation message or the card machine.

## 3. Keep selling with no internet (3 min)

- Stop the demo server (Ctrl+C in its window), or switch off the Wi-Fi of a phone using the HTTPS demo.
- The status line turns to **"Can't reach the server"** (or **Offline**).
- Sell **Sugar 1kg**. The receipt says **"Saved on this device. It will be sent to the server automatically."** and the status line shows **"1 sale waiting to send"**.
- **Reload the page.** The app still opens, with products and stock, and **Sales → This device** lists the sale as **Not sent yet**.
- Start the server again. Within seconds the status reads **All sales sent**, the sale shows **Sent**, and the stock on screen updates from the server.

## 4. Selling more than the shelf says (2 min)

- Sell **3 × Coca-Cola 500ml** (only 2 recorded at Accra). The cart warns **"Only 2 in stock on record"** but lets the sale through. A cashier must never be blocked from selling what is physically in the customer's hand.
- Sign out, then sign in as **manager@demo.test** and open **Needs attention**.
- Under **Flags for managers**: *"Coca-Cola 500ml went below zero (-1.000). Count it and adjust the stock."*
- Go to **Products**, press **Count stock** on Coca-Cola, enter the real count (e.g. 24) and save. Back on **Needs attention**, press **Mark resolved**. Every step is recorded in the audit log.

## 5. Managing products (1 min)

- On **Products**, use **Add a product**: type a name and price, pick **Food** as the category, enter opening stock "at Accra branch" and press Enter. It says "Added …" and stays ready for the next product with the same category. SKU, barcodes and cost are under **More details**.
- Under **Categories**, add one (e.g. "Snacks") and move it with the arrows: this is the order of the buttons on the till.
- Back on **Checkout**, the till shows the new product after the next sync (seconds), ready to sell offline. Tap **Drinks**: only drinks are shown. Type in the search box: it searches every category.

## 6. Customers who pay later (3 min)

- At **Checkout**, add two Milo, then **Add customer to sale** → **New customer**: type a name and phone and press **Save customer**. This works offline too.
- Enter cash 20, press **Split payment** and switch the new row to **Credit**: it fills in what is still owed. Complete the sale. The receipt shows "On credit" and "Now owes".
- On **Customers**, the list shows who owes what and the total. Open the customer: **Record a payment** (e.g. MoMo 15 with a reference). The balance drops at once. Unsent entries are marked "Not sent yet" until the device syncs.
- Online, the statement shows every sale and payment with the running balance. **Edit details** can set a credit limit: going past it only warns; it never stops a sale.

## 7. Money paid out (1 min)

- On **Expenses** (as the owner or a manager), enter an amount, tap a category such as **Transport**, choose **Cash** or **MoMo**, add a note and press **Save expense**. This works offline too.
- **Today on this device** shows the total and each expense; it reads "Not sent yet" until the next sync. Online, **Today, all devices** shows what reached the server and who recorded it.
- Expenses cannot be edited or deleted. That's deliberate: corrections come with returns and voids in Phase 4.
- If the demo data was created before expenses existed, add a couple of categories in the **Expense categories** card first. A fresh reset already has six.

## 8. How did today go? (1 min)

- Open **Today**. **This device** adds up the day from what was recorded here, even offline: sales and how they were paid, credit given, debts collected, expenses, **cash expected in the drawer**, and an **estimated gross profit**.
- Make a sale offline and come back: the figures change at once, with "1 record has not reached the server yet".
- Back online, the owner's card below shows the server's figures. Tap **This device only** and they match the device exactly once everything has synced. **Whole business** adds every till.
- Points: days run midnight to midnight in the business's timezone (Accra). Cash expected does not include the opening float (cash-up comes in Phase 4). Profit is an estimate from today's cost prices, and says so when some items have no cost price. Use **Previous day** to look back.

## 9. Receipts and settings (1 min)

- A new owner sees **Getting started** at the till: business details, first products, first sale. Each step ticks itself off. A brand-new till with no products says "No products yet" with a link to add the first one, and the "Added …" message links back to the till.
- **Settings → Business details on receipts**: the demo already has an address, phone and message. Change the message (for example "Thank you for buying!") or add a TIN (optional, shown as given). The next receipt shows the change, offline too.
- **Settings → This device** (every role, works offline): whether this phone or computer can sell offline: secure address, app saved for offline use, storage kept by the browser, space, installed as an app, share sheet. Use it at a shop to see at a glance whether the phone is ready. On a phone the menu is one row that scrolls sideways.
- On a receipt, **Share** opens the phone's share sheet so the customer gets it on WhatsApp. On a laptop it copies the text instead.
- **Settings → Your plan** shows usage against the plan, for example "Products 13 of 20000". Limits are plan data, and the server enforces them.

- As the owner, **Settings → Your data → Download my data** gives one zip with everything the business has recorded, plus a checked summary of the totals. Points: the data belongs to the owner and can leave at any time; the same file moves a business to its own server later; passwords are never in it.

## 10. Points to make

- Sales are never lost: each is saved on the device first and sent exactly once. Retries, reloads and server outages are all handled.
- The server is the authority: it recalculates every total, keeps the ledger of stock, and flags anything odd instead of silently changing it.
- Every business's data is isolated. Every change is audited and cannot be edited afterwards.

## Known limits to mention if asked

- MoMo, card and bank transfer are recorded, not verified; real payment checks (gateways) are Phase 6. Discounts, returns and tax are later phases. Editing a customer's details needs a connection.
- On a plain-HTTP network address the app works online only; offline needs HTTPS or localhost.
- Development and demo use SQLite; production will use PostgreSQL.
