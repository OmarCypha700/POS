# 12 — Demo Script (Phases 2–7)

A walkthrough of what the system does today: about 15 minutes for sections 1–9, and about 20 more for the Phase 4 sections 8a–8h. Sections 1–9 were rehearsed on 2 December 2026 (step 3.8) against freshly reset `python demo.py reset --yes` data, on a phone-sized screen (375 × 812). Sections 8j–8m (Phase 5, about 10 minutes more) were rehearsed on 6 December 2026 (step 5.7) against freshly reset data: Senior cashier copied and given to Kojo Senior at Till 1, who edited a customer; the refund rule changed and picked up by his till on Sync now, then put back; the audit log as the owner and as the Kumasi branch manager, and a month's export checked intact; 10 wrong passwords for the cashier, the pause lifted from Staff, and every step in the audit log. Sections 8a–8h were rehearsed on 5 December 2026 (step 4.10) against freshly reset data: shift with a pay-out and a drop, a 5% discount, MoMo, a Fanta 500ml sale, the cashier's own void, a manager-approved return written off, a transfer received short, a stocktake approved by the Kumasi branch manager, a supplier order received in part and paid, and every report, with the stock and supplier books checked afterwards.

The reset demo already has branch addresses, a phone number and a receipt message (all fictional; no TIN), so receipts look complete from the first sale. Six expense categories are seeded too.

## Before you start

1. On the demo machine:
   ```powershell
   cd "D:\POS\frontend"; npm run build
   cd "D:\POS\backend"; .\.venv\Scripts\python demo.py reset --yes --password "<demo password>"
   .\.venv\Scripts\python demo.py serve
   ```
2. Open **http://localhost:8000** in Chrome or Edge. Offline mode needs `localhost` or HTTPS (doc 10).
3. If a browser has used the demo before, sign out first. A reset creates a new business, so old sign-ins no longer work.
4. A reset does not set a manager approval PIN. Before section 8a2, sign in as the manager and set one (section 8b, **Your profile → Approval PIN**).

Accounts (all share the demo password): `owner@demo.test`, `manager@demo.test`, `branch@demo.test` (Kumasi only), `cashier@demo.test` (Accra Till 1 only), `stock@demo.test` (stock clerk, Kumasi only).

## 1. A cashier sets up a till (1 min)

- Sign in as **cashier@demo.test**. The app opens on Checkout and asks which register this device is. Only **Till 1 (R1) · Accra branch** is offered, because that is the only register the cashier may sell at.
- Point out the menu: no Products or Business admin for a cashier.
- On a wide screen the menu can be narrowed to icons (the button by the business name), which leaves room for more products, and each group (Sell, Stock, …) folds away with its arrow. Both are remembered on that device.
- Each product card shows what is left at this branch. It turns red at **5 or fewer**, and solid red when out of stock.

## 2. Ring up a sale (2 min)

- Tap **Milo 400g** twice and type `6001002` + Enter in the search box (a barcode scanner does the same). Peak Milk is added.
- Tap **GHS 100.00** (or type it): the change is shown. **Complete sale**.
- The receipt switches to **"Sent to the server."** within a couple of seconds. **Print** works with any printer the computer has.
- **Other payment methods (step 3.1):** add **Milo 400g**, press **Digital** (then **Paid by** shows Mobile money; the amount owed is filled in), change it to `20`, type a reference, press **Split** (cash 15.00 is added for the rest), change the cash to `20`. Change shows **GHS 5.00**. The receipt lists both payments and stars the MoMo line: *recorded by the cashier, not verified by this app*. Point out that the app never checks MoMo or card payments; the cashier must look at the confirmation message or the card machine.

## 3. Keep selling with no internet (3 min)

- Stop the demo server (Ctrl+C in its window), or switch off the Wi-Fi of a phone using the HTTPS demo.
- The status line turns to **"Can't reach the server"** (or **Offline**).
- Sell **Sugar 1kg**. The receipt says **"Saved on this device. It will be sent to the server automatically."** and the status line shows **"1 sale waiting to send"**.
- **Reload the page.** The app still opens, with products and stock, and **Sales → This device** lists the sale as **Not sent yet**.
- Start the server again. Within seconds the status reads **All sales sent**, the sale shows **Sent**, and the stock on screen updates from the server.

## 4. Selling more than the shelf says (2 min)

- Sell **3 × Coca-Cola 500ml** (only 2 recorded at Accra: the card shows **2 left** in red). The cart warns **"Only 2 in stock on record"** but lets the sale through. A cashier must never be blocked from selling what is physically in the customer's hand.
- Sign out (from your initials at the top right, which show who is signed in on this till and also hold your profile and **Install app**, or at the foot of the menu), then sign in as **manager@demo.test** and open **Needs attention**.
- Under **Flags for managers**: *"Coca-Cola 500ml went below zero (-1.000). Count it and adjust the stock."*
- Go to **Products**, press the **Count stock** icon (the clipboard) on the Coca-Cola row, enter the real count (e.g. 24) and save. Back on **Needs attention**, press **Mark resolved**. Every step is recorded in the audit log.

## 5. Managing products (1 min)

- On **Products**, press **Add a product** (top of the page): type a name and price, pick **Food** as the category, enter opening stock "at Accra branch" and press Enter. It says "Added …" and stays ready for the next product with the same category. SKU, barcodes and cost are under **More details**. **Unit** and **Count stock for this item** (ticked to begin with) are on the main form, next to the category, not under More details: untick counting for a service such as a haircut, which then sells with no stock warning.
- Press **Categories** at the top of Products, add one (e.g. "Snacks") and move it with the arrows: this is the order of the buttons on the till.
- Back on **Checkout**, the till shows the new product after the next sync (seconds), ready to sell offline. Tap **Drinks**: only drinks are shown. Type in the search box: it searches every category.

## 6. Customers who pay later (3 min)

- At **Checkout**, add two Milo, then **Add customer to sale** → **New customer**: type a name and phone and press **Save customer**. This works offline too.
- Enter cash 20, press **Split** and switch the new row to **Credit**: it fills in what is still owed. Complete the sale. The receipt shows "On credit" and "Now owes".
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
- Points: days run midnight to midnight in the business's timezone (Accra). Cash expected here does not include the opening float; the shift bar (8a) does. Profit is an estimate from today's cost prices, and says so when some items have no cost price. Use **Previous day** to look back.

## 8a. Opening and closing the till (2 min)

- Shifts are on for the demo business (Business plan default). At **Checkout** a slim line above the products says **No shift open**. Tap it: a dialog **Open the till** asks for the cash in the drawer. The box takes numbers only (try typing letters or a symbol: nothing appears). Type 100 and press **Open shift**; a small notice says the shift opened. Card and mobile money sales never need a shift, but a **cash** sale does: with no shift open, pressing complete on a cash sale opens this dialog instead (**Settings → Features → Till shifts → Cash sales need an open shift**, on by default, turns that off).
- Make a cash sale. The line now reads **Shift open, Drawer GHS …** and the amount goes up by the sale less the change.
- Tap the **Shift open** line: a dialog shows the figures. Press **Cash out**, enter 10 and a reason ("Porter"). **Drop to safe** is for cash taken to the safe; no reason needed.
- In the same dialog press **Close shift**: the breakdown shows how the expected cash was worked out. Type what you counted; it says "short", "over" or "The count matches" as you type. Close.
- All of this works offline. Back online, sign in as the manager (manager@demo.test): **Shifts** lists every till's shifts with the difference; tap one for the breakdown and the cash moves. A short count is also under **Needs attention**.
- **Settings → Features** (owner or general manager): **Till shifts** is plan default, on or off. The other features have one switch each, such as **Expenses** or **Credit sales**; turning one off hides it and keeps its records. A switch that cannot be turned off yet says why, for example while a customer owes money. **Type of business** at the top of the card changes no switch by itself; it suggests the switches for that type and waits for **Use these**. New businesses can pick a type when they sign up. To show it on the demo business (every feature starts on): untick **Expenses** and it leaves the menu, then tick it again and nothing is lost. **Customers** stays greyed until **Credit sales** is off, and says so.
- Points: the server works the expected cash out again and keeps its own figure; the difference is recorded and cannot be edited.

## 8a2. Discounts and held sales (2 min)

- Sign in as the cashier (cashier@demo.test). Add Frytol Oil and Bread. Press **%** on the oil, type 5 and Apply: GHS 1.90 off, and the till shows "your limit 5%".
- Press **Hold**: the cart empties and **Held sales (1)** appears. Use it while a customer fetches money; it survives closing the browser. Open **Held sales → Continue** to bring it back (prices are refreshed).
- Press **Discount on the whole sale**, type 10: the till says the biggest discount on an item is now 14.50%, above the cashier's 5%, and the button becomes **Ask a manager and complete**. Press it: the manager types their PIN on this till (or approves on their phone, on the Approvals page). The receipt shows each discount and "You saved".
- As the general manager, **Approvals → When approval is needed**: each role's limit (cashier 5%, supervisor 10%, branch manager 20%, general manager no limit).
- Points: a supervisor can approve only up to their own limit; the server checks every discount again and flags one above the limit that has no valid approval, but never refuses the sale; held sales stay on that till and go when the shift closes.

## 8b. Manager approval (1 min)

- As the manager, open your profile (your initials at the top right) and under **Approval PIN** set a 4–6 digit PIN (it needs the account password). Simple PINs such as 1234 are refused.
- **Approvals** (managers and supervisors) shows requests from cashiers under **Waiting for you**, with the amount, who asked, from where and why. Approve or decline with a note; it moves to **Recent**, where the arrow beside it shows who decided and how (PIN on the till, or from their own device).
- **When approval is needed** (general manager): refunds and voids need approval every time by default; a cashier's own void within 5 minutes does not. Set a threshold such as "above GHS 50" if you want fewer requests.
- Points: nobody approves their own request; an approval is used once, for that exact amount; every decision is recorded with the before and after values. The till asks for approval for discounts above the limit (8a2) and for voids and returns (8c).

## 8c. Voids, returns and refunds (2 min)

- As the cashier, ring up a sale (for example Milo and Sugar) and complete it. On **Sales**, open it and press **Void sale**: within 5 minutes of their own sale a cashier needs no approval. The button shows the refund (**Void · refund GHS …**). The refund receipt has its own number; stock goes back.
- Ring up another sale. On **Sales**, type its receipt number in **Void or return: find a receipt** (this also finds sales from other tills, online). Press **Return items**, choose 1 Sugar and untick **Back on the shelf** (damaged). The button reads **Ask a manager and return · refund GHS …**; the manager types their PIN on this till.
- **Today** now shows **Refunds (2)** with a minus, **Net sales**, and the drawer's expected cash lower by the cash refunded. The shift's expected cash goes down too.
- Points: the sale is never edited, the return is added to it; an item is worth what it cost after discounts; mobile money and card are never refunded beyond what was paid that way; a written-off item shows in the stock history as returned and written off; two tills returning the same item are both recorded and flagged for the manager, never lost.

## 8d. A manager approves without internet (2 min)

- As the cashier, make a sale and return one item. The manager approves with their PIN on the till (online). This also sets up the manager's offline approval on this till: **Settings → Manager approvals without internet** now lists them, until when, and how long setting up took on this device.
- Make another sale. Turn the internet off (on the demo PC: stop the demo server; on a phone: flight mode). Return an item: the approval box says **No internet** and lists the managers set up on this till. The manager picks their name and types their PIN. A wrong PIN says how many tries are left; five lock it on this till for 15 minutes.
- The refund receipt says it will be sent automatically. Turn the internet back on: it is sent, and the server checks the manager's signature. **Approvals → Recent** shows it approved by the manager.
- Points: the PIN never leaves the till and is never stored; the till keeps a key only the PIN unlocks, for 7 days; the server checks that exactly this return, for this amount, was approved by this manager on this till. Anything that does not check out is still recorded and flagged for a manager, never lost. Changing the PIN, or **Remove** (on the till, or on **Approvals → Approving without internet**), stops a key at once.

## 8e. Moving and counting stock (3 min)

- As the general manager (manager@demo.test), open **Stock → Transfers → Send stock to another branch**. From **Accra branch** to **Kumasi branch**, add Rice and type 5, then **Send**. It shows as **In transit**, numbered TR-000001; Accra's stock has already gone down, Kumasi's has not gone up yet.
- Sign in as the stock clerk (stock@demo.test, Kumasi only). The app opens on **Stock**. Press **Receive** (the box icon) on the transfer, type 4 for the rice and try to save: it asks what happened to the missing item. Type a note and **Receive into stock**. The transfer shows "5 sent, 4 received (1 missing)" with the note.
- Still as the clerk, **Stocktakes → Start a stocktake**. The count sheet lists every product; type what is on the shelf (for example Milo 0). The difference shows as soon as the count is saved. **Finish counting**: the difference is worth more than GHS 200 at cost, so it **waits for a branch manager**, and nothing has changed in stock yet.
- Sign in as the Kumasi branch manager (branch@demo.test). The request is on **Approvals**; or open the stocktake under **Stock → Stocktakes** and press **Approve and apply** (or **Send back for recount**). Stock now matches the count, and the history shows a stocktake entry.
- **Products → Count stock** (the clipboard icon on a row) now asks for a reason: recount, damaged, expired, theft or loss, found, correction of a mistake. Damaged, expired and theft can only remove stock; found can only add it.
- Points: every change is an entry in the stock history, never an overwrite: the transfer out, the transfer in, the shortfall, the stocktake difference. Each product's stock always equals the sum of its history. The stocktake compares each count with the record at the moment it was counted, so the shop can keep selling during the count. Small differences (GHS 200 or less at cost, and no more than 10% of the counted items) are applied at once; both numbers are business settings (**Approvals → When approval is needed → Stocktake differences**).

## 8f. Suppliers and goods received (3 min)

- As the general manager (manager@demo.test), open **Suppliers → Add a supplier**: a name (for example Tema Wholesale) and, if the shop already owes them, the amount owed (for example 100). The supplier shows "You owe GHS 100.00".
- **Purchase orders → New purchase order**: pick the supplier and the branch, add Rice, 10 at GHS 48, and save as a draft. **Mark sent to supplier** (the paper-plane icon) when it goes to the supplier.
- When the delivery comes, press **Receive goods** (the box icon) on the order. The rows show what is still expected at the agreed cost; type 6 for the rice and the supplier's invoice number, then save. The order is **Partly received** (6 of 10 received), Accra's rice has gone up by 6, and the supplier now shows GHS 388.00 owed. The rice's cost price is now the received cost.
- Open the supplier and **Record payment**: try GHS 500 first; it is refused because only GHS 388.00 is owed. Record 150 by mobile money with a reference. The history lists what was owed when the supplier was added, the goods received with the invoice number, and the payment, each with the amount owed afterwards.
- Points: the app **records** supplier payments; it does not pay anyone. Every amount owed is a history entry, never an overwrite: the balance always equals the sum of the history. Goods received are stock movements, so the stock history shows where the rice came from. A partly received order can be closed with a reason when the rest will not come.

## 8g. Variants and barcode scanners (2 min)

- On **Products**, find **Fanta** (Drinks): it is sold in **330ml** and **500ml**, each with its own price, SKU, barcode, cost and stock at each branch. In a demo created before 5 Dec 2026, make one: on **Key Soap** open the **⋯** menu (or the list-with-plus icon) and press **Add a variant**; name the one it is sold in now (Small) and the new one (Large, GHS 11.00, barcode 6001020). Small keeps its price, stock and barcode; Large starts with no stock, so press **Count stock** on Large and type 8.
- At the till there is one **Fanta** tile; tapping it lists **330ml** and **500ml** with their prices and stock. One with no stock on record is greyed but can still be sold. Searching "500ml" shows that variant's own tile. A sale takes stock from that variant only; the receipt and the sales history name it.
- A new product with several variants is added in one go: **Add a product**, then tick **Sold in variants**.
- **Scanner anywhere:** with a USB or Bluetooth barcode scanner (one that types like a keyboard), scan a product while the cursor is in the cash field or nowhere at all: the item goes into the sale and the field keeps what it had. Typing a number by hand is never taken for a scan. A barcode the shop does not have says "No product has the barcode …".
- **Stock → Send stock**, stocktakes and **Suppliers** list each variant on its own ("Key Soap Large"), so each is sent, counted and ordered separately.
- Points: variants count as **one product** towards the plan's product limit. The first variant stays for sale while the product is; others can be taken off sale on their own.

## 8h. Reports and CSV (3 min)

- As the general manager (manager@demo.test), open **Reports**. **Sales by product** for today shows each product and size: sold, sales before discounts, discounts, sales, returned, refunds, net sales and an estimated profit, with a **Total** row. Press **This month** to see the whole month.
- Change the report to **Sales by staff member**, **Sales by till**, **Sales by day** and **Sales by category**: the totals are the same in each, and **Sales by day** agrees with **Today** for each day.
- **Payment methods** shows what was taken at the till by cash, mobile money, card, bank and on credit, debts paid, refunds and money in. **Discounts** and **Voids and returns** list each sale or refund with who gave it and whether a manager approved it. **Shifts** lists each till's cash-up: opening cash, expected, counted, over or short.
- **Stock on hand** shows each product and size at each branch with its value at cost; **Stock movements** lists every change with why and who.
- Press **Download CSV**: the file opens in Excel or Google Sheets with the same columns, rows and total as the screen.
- Sign in as the Kumasi branch manager (branch@demo.test): only Kumasi's figures. The cashier has no Reports.
- Points: the reports are worked out by the server from every till's records, so they need a connection; a void or return counts on the day it was made. Profit is an estimate from today's cost prices, and products without a cost are left out (the report says how many).

## 8i. Staff (2 min)

- As the general manager (manager@demo.test), open **Staff**: a table of everyone who can sign in, with each role and where it applies (the cashier only at Till 1, the branch manager only at Kumasi), their status, and quick actions on a wide screen.
- **Add a person**: a name, a phone number, a password twice, role **Cashier**, **Some tills** → Till 1. They can sign in at once with that phone and password, and see only Till 1.
- Click that person's row (or the eye icon) for their page: **Forgot their password?** sets a new one and signs them out everywhere; **Turn off access** stops them signing in at once (their sales keep their name). **Staff** at the top goes back to the table. A manager opening the owner sees no changes to make, and only an owner can make someone an owner.
- **Your profile → My password** (your initials at the top right): anyone changes their own password; their other devices are signed out.
- Do not change the demo accounts' passwords during a demo: the next demo uses them.

## 8j. Roles you make yourself (3 min)

- As the owner (owner@demo.test), open **Settings → Roles** (also linked from Staff). Your own roles come first, then the 9 built-in ones. Open **What it allows** (the eye icon) on **Cashier**: its permissions in plain words, grouped by area, and who has it and where.
- Built-in roles cannot be changed. Press **Copy** (the two-pages icon) on Cashier and name it "Senior cashier". The copy opens for changing: tick **Edit customer details and credit limits** and set the largest discount to 8%. Greyed boxes are things the owner's copy cannot give ("You cannot do this yourself" for anyone who lacks them); powerful ones (staff, roles, approval rules, all data) warn when ticked. **Save**: "It applies at once."
- On **Staff**, **Add a person** with role **Senior cashier** at **Some tills** → Till 1. In a second browser tab (http://127.0.0.1:8000, so a different sign-in), sign in as that person: the cashier's menu, only Till 1, and they can edit a customer's details, which a plain cashier cannot.
- Points: a role is enforced by the server, not only hidden on screen. A role nobody has can be deleted; one in use says "People have this role. Give them another role first."

## 8k. Approval rules (2 min)

- As the owner, open **Settings → Approval rules** (also linked from Approvals). One card per rule, each starting with a sentence ("Every void needs approval, except a cashier voiding their own sale within 5 minutes.").
- On **Refunds**, set the amount to 20, untick offline approval, set **How long a request waits for a decision** to 30 minutes and save: "Saved. Tills use it from their next sync." Each card lists the roles that may approve, read from Roles.
- At a till, press **Sync now** (an open till also checks by itself every 5 minutes): a refund over GHS 20 now asks for a manager, and without internet the manager's PIN no longer approves it.
- Put the rule back afterwards (amount 0, offline approval ticked, waiting time 10 minutes, which is the usual) so the next demo starts the same.

## 8l. Audit log and its download (3 min)

- As the general manager (manager@demo.test), open **Audit log**: every change in plain sentences, newest first, with the time, branch and device. Press the arrow beside an entry with changes ("Permission added: Edit customer details and credit limits", "Amount: 0 → 20").
- Filter by kind (**Staff and roles**), then by a person. On **All sales**, the clock icon (**History**) on a sale shows its sale, any approval and return; on **Products**, **History** shows price, cost and stock changes.
- Sign in as the Kumasi branch manager (branch@demo.test): only Kumasi's entries, and no download.
- Back as the general manager, **Download the audit log** for this month. The screen shows the zip's fingerprint (SHA-256). The zip has `audit.csv` (opens in Excel), `audit.jsonl`, `manifest.json` and `verify_audit.py`. On any PC with Python: `python verify_audit.py audit-export.zip` prints **Intact: entries 1 to N**; change one character in `audit.jsonl` and it prints **ALTERED at entry K**.
- Points: entries cannot be edited after the fact, and the download proves none was changed, removed or slipped in. It is a tamper-evident record for the business and its accountant, not a certified or regulatory archive. The download itself is logged.

## 8m. Wrong passwords (2 min)

- Sign in as the general manager: the Audit log (**Sign-in, devices and data**) shows "Kofi Asante signed in." with the device. No IP addresses are kept.
- In the second tab, type a wrong password for cashier@demo.test a few times: each is recorded ("Someone typed a wrong password for Yaw Owusu's account (3 in a row)."). After 10 in a row the account is paused for 15 minutes; even the right password is refused, and the screen says until when and who can help. A till that is already signed in keeps selling.
- As the owner or general manager, **Staff** shows "Paused until HH:MM (too many wrong passwords)". Open their row and press **Let them sign in now** (also the open-padlock icon on their row), and the cashier signs in. Every step is in the Audit log.
- Points: guessing gets nowhere, because nothing is even checked while paused. An owner's pause can be lifted only by an owner.
- After sections 8j–8m the demo has a Senior cashier role and Kojo Senior in it; reset before the next demo, or copy to a different name.

## 8m2. Messages, toasts and the bell (1 min)

- Open a shift, then save a **Cash in**: a small toast appears bottom right and fades after a few seconds (hover it to hold it; problems stay until closed). It does not appear while a dialog is open; it waits in the bell.
- Tap the **bell** in the header: it lists what happened and any notice (the licence, a change to the payment account), newest first. **×** clears one, **Clear all** clears the lot. A badge counts what is new.
- Banners such as "You connected a payment account on…" have an **×** too; clearing one hides it on this device (a licence notice comes back after a day, a payment account notice only if it changes again).
- Points: this is in the app only. Text message and email alerts come later.

## 8m3. The customer screen: logo and promotions (optional, 2 min)

The customer-facing screen is being built in steps (doc 29). So far the owner can prepare what it shows while the till is quiet.

1. As the owner, open **Settings → Customer screen**. Choose **Add logo** and pick any picture, even a large phone photo. It is shrunk to fit, and the logo appears in the box.
2. Choose **Add promotion**. Type a headline ("Fresh bread every morning") and save. Add a second one of type **Picture**. Both appear in the list as *Showing*.
3. Choose **Show preview**. The real customer screen appears below: logo, shop name, then the promotions one after another. **Hide** a promotion and the preview drops it at once; **Show** brings it back.
4. Point out: a cashier or supervisor does not see this card (only owners and general managers do), and the customer's name is never shown on this screen.
5. Try a **Picture** promotion with a date in **Until** that has passed: it stays in the list but is not shown on the screen.
6. Open **Settings → Features** and turn on **Customer screen** (it starts off). A card **Customer screen on this till** appears further down: switch it **On for this till**.
7. Go to the till. A **Customer screen** button is at the top. Press it: a window opens (drag it to the second monitor). Scan or tap two products: the window lists them with the total. Type the cash given: it shows *Cash* and the *Change*. Complete the sale: *Thank you* with the total, then back to the logo and promotions after 8 seconds.
8. Point out: the window never shows who the customer is or who served, and closing it, or having it open on the wrong monitor, never affects the sale. Switch the till off in Settings and the button disappears.
9. In the **Windows desktop app** (optional, needs two monitors) the till opens the window by itself on the second monitor when the till is switched on; with one monitor the button says to connect a second one. Unplug the second monitor and the window closes.

## 8n. Payment account (2 min)

The demo uses the **fake provider**: no real money moves, and its answers depend on the last digit of the customer's number (below). Live accounts are switched off on this server, and real provider keys never go on the demo machine.

- As the owner, open **Payment account**: "No payment account is connected yet." Choose **Fake provider (no real money)**, mode test, and type any made-up secret key and webhook secret (at least 8 characters each), then your own password: it is asked again because the keys decide where the money goes. **Connect**. The screen then shows only the last 4 characters of the key and the webhook address; the keys are never shown again, and are not in the audit log or the data download. Only the owner can do this: no other role can be given the permission. For a week afterwards every owner sees a notice at the top of the screen saying who changed the account and when.
- **Check the keys**: "The fake provider accepted the keys." **Turn off** and **Turn on** are there too: a turned-off account takes no new payments, and payments already asked for still finish.
- Points: the money goes to the business's own provider account, never through us. Keys are stored encrypted.

## 8o. Payment confirmed by the provider (3 min)

Fake provider customer numbers: ending in **1** pays (after about 5 seconds), **0** declines, **8** pays a different amount, **9** never answers, and a payment from a number ending in **3** pays but its refund is refused.

- As the cashier at Till 1, ring up a sale. Under the payments, press **Digital**: with a payment account connected and the till online it goes straight to the provider (no extra button); with none, or offline, it records MoMo, card or bank by hand as before (**Record it by hand instead** is always there). Type 0241234561 and press **Ask the customer to pay**. The till waits ("Waiting for the customer to approve on their phone…"), then shows **Paid, confirmed by the provider.** The payment becomes a locked row for exactly what the provider confirmed; complete the sale.
- Try 0241234560 (declined: nothing is counted) and 0241234568 ("The provider confirmed a different amount. It is not counted: a manager will check it.").
- Choose **QR code** instead and press **Show the QR code**: the customer scans it and pays on their own phone. (The fake provider's page goes nowhere; with a real test account it opens the provider's checkout.)
- Try 0241234569 and wait: "No answer yet. Take the payment another way." Press **Take payment another way**, take cash and complete the sale. The sale is never blocked.
- Ask once more with 0241234561 and press **Cancel** straight away, then take cash. The customer still pays a few seconds later: the server keeps checking, and the payment is listed as paid, not used (next section).
- Points: a payment counts as paid only after the **server's own check** with the provider, never because the till or a webhook says so. A repeated or forged webhook changes nothing. MoMo typed in by hand is still allowed, offline too, and stays "Recorded, not verified".

## 8p. Payments page and refunds (3 min)

- As the general manager, open **Payments** (also in **Reports**). **Payments through the provider** lists what was confirmed. **Recorded, not confirmed** lists MoMo and card typed in by hand. **Paid, not used** lists the payment confirmed after the till cancelled (section 8o): money taken but on no sale.
- On a paid-not-used payment: **Attach to a sale** (type the sale's receipt number and why; "The sale itself is not changed. This is recorded in the audit log.") or **Refund through the provider** (amount and why the money goes back).
- **Fetch settlements**: the fake provider pays out each day's payments the next morning and reports no fees, so **Settlements** shows payments, gross and net, and **Settlement differences** is empty.
- Void a sale paid through the provider (section 8c): the reverse screen offers **Send it back through Fake provider (no real money)**. The refund shows on **Refunds through the provider** with its own status. A refused refund (number ending in 3) is shown as refused, never as done; close it with **Close the refund** and a note.
- Points: confirmed and recorded payments are told apart on every screen, report, receipt and the data download. A failure at the provider never blocks or loses a sale.

## 8q. Payment fees (2 min)

- As the owner, open **Payment fees**: "No fees entered yet. Until you enter some, no fees are counted." **Enter fees**: way of paying Card, **Rate (%)** 2, **First day it applies**, **Where you checked** ("Example only: made-up rate for the demo") and **Day you checked**. **Save fees**.
- **Try a payment mix**: for example half card, half cash (**No fee (e.g. cash)**), then **Work it out**: the expected fee on a price and the price that keeps the amount you get.
- In **Reports → What payments cost**, fees the provider reported come first; the rest are worked out from your schedule and marked as estimates. A schedule checked over 6 months ago says "Checked over 6 months ago: check again".
- Points: **we never invent a provider's fee**; every fee figure comes from what you typed, with where and when you checked it. Use made-up numbers in a demo, and say so.

## 8r. Pricing assistant (3 min)

- As the general manager, open **Pricing assistant**. The **Payment mix** starts from the last 30 days of real sales (all cash on fresh demo data). Change it to half Card (the schedule from 8q) and half cash.
- **How to set the prices**: **Keep the profit amount**, **Round up to the next** 0.10. **Which products**: all. Press **Suggest prices**. Each product shows its **Cost**, **Suggested** price and **Margin after fees**; products without a cost price are listed and left out with the reason.
- Choose some new prices, type **Why the prices should change**, and press **Ask a manager to approve N new prices**. Nothing changes yet. The person who ran it sees no approve button.
- Sign in as the owner, open the run and press **Approve and apply**. The new prices go to every till at its next sync; a price someone changed by hand since the run is left alone and says so. Every price change is in the Audit log with the run number.
- Points: one price for every way of paying, **no surcharge** on card or MoMo. It is planning help, applied only after someone else approves. The price-change rule cannot be turned off (**Settings → Approval rules**).

## 8s. Moving the data (1 min)

- As the owner, **Settings → Your data → Download my data**. The package (format 1.5) holds payments, webhook events (without their raw body or signature), refunds, settlements, fee schedules and pricing runs, and from Phase 7 label templates, label print jobs, labels marked done, cash drawer openings and each till's receipt paper.
- Points: provider keys are never in it. On a new system the payment account arrives turned off ("Moved from another system: enter the keys again, then turn it on."), and the owner types the keys again.

## 8t. Price labels (4 min)

- As the general manager, open **Labels**. Under **Print labels**: **Template** "A4 sheet, 21 shelf labels (63.5 × 38.1 mm)", **Prices for** Accra. **Add products**: find two or three products and set the copies. Press **Preview**: the PDF shows in the page, "Nothing is recorded yet."
- Press **Print N labels**. The print job is recorded ("Print job 1 recorded: …"), and the PDF is shown with **Print**, which opens the print dialog. Say "Print at actual size (100 %)", then cancel the dialog in a demo. **Recent prints** lists the job with the template, branch and who printed it.
- If a chosen product has no barcode, the page offers **Give these products barcodes**: in-store codes starting **04**, unique in this business, "only work in your own shops".
- As the owner, change the price of one of the printed products (**Products** → the product → price). Back on **Labels** as the manager: **Out of date at Accra: 1**, with the printed and the current price. Either **Add it to print** and print again, or tick it and **Mark 1 done without reprinting** with a reason ("For example: price written on by hand"). The count goes to 0.
- **Label templates**: **Copy** a starter, **Change** the sizes on the copy (it becomes version 2; earlier print jobs keep the version they used), and **Test page**: one label per barcode type at that size, nothing recorded.
- Points: labels always come from the product records and print from a PDF through the normal print dialog, on any printer. Barcodes are checked when drawn. Out-of-date labels come from real price changes (product edits and the pricing assistant), not from guesswork.

## 8u. Receipts on paper (1 min)

- At Till 1, **Settings → Receipt paper at this till**: 80 mm or 58 mm, **Print a test receipt**. In the print dialog choose the receipt printer and turn **Headers and footers** off.
- Make a sale, press **Print** on the receipt, then **Print a copy**: the copy starts with **COPY · printed again …**.
- Points: the paper receipt has exactly what the screen shows. Any browser can print it; no special software is needed.
- With a shop logo set (Settings → Customer screen), it appears at the top of the receipt on screen and on paper, also offline and on copies. Without a logo the receipt is as before. In the desktop app with a network receipt printer, the logo is sent as a picture; **Settings → printers → Print the shop logo** turns it off for a printer that cannot take pictures.

## 8v. The Windows desktop app (optional, 3 min)

Only on a PC with the desktop app installed (doc 22 §12, 7.4) and signed in to the demo or the shop's server.

- It's the same till, offline included, in its own window. Sign-in is kept encrypted by Windows. For a shop's own server it trusts only that server's certificate, by the fingerprint typed at setup.
- **Settings → Receipt printer and cash drawer on this computer**: receipts can print straight to a printer with no dialog, or to a network receipt printer that also cuts and opens the **cash drawer** on cash sales.
- On **Checkout**, **Open drawer** (supervisors and up) opens it without a sale, with a note. Every opening, offline too, is listed on the shift (**Shifts**) and in the **Audit log**.
- Switch the receipt printer off and make a sale: it completes, and the till says **Receipt not printed: …** with **Print again**.
- Points: a printer problem never blocks or loses a sale. Only the devices in `docs/hardware-matrix.md` are supported, and only after they were tried in a recorded session; don't promise other models.

## 8w. Moving a business (optional, 10 min)
Needs two installations and the commands of [26-MOVE-RUNBOOK](26-MOVE-RUNBOOK.md); rehearse it before showing it. It is staff work on the servers: there is no move button in the app.
- Sell on a till, then **rehearse**: `export_business` on the old server, `import_package … --report` on the new one. Show "Imported and reconciled".- `freeze_business` on the old server and keep selling: the till says **N held by the server while your data moves**. Then `export_business --since`, `apply_delta` and `finish_move` (it shows the owner's first password once), `keep_report` and `mark_moved`.- The till says **This business has moved to …**. A browser till gets a link; the desktop app gets **Switch server** and asks first. Sign in at the new address, sell, then `export_business --held-only` and `apply_held`.- As the owner, **Settings → Move report**: the totals on both servers side by side, **Everything matches**, then **Print** or **Download the file**.- Points: no sale is lost or counted twice; passwords and PINs never travel, so people set new ones; the old server keeps a read-only copy for 30 days, and the move can be undone in that time. Moves have been rehearsed on one PC, not yet between real servers.
## 9. Receipts and settings (1 min)

- A new owner sees **Getting started** at the till: business details, first products, first sale. Each step ticks itself off. A brand-new till with no products says "No products yet" with a link to add the first one, and the "Added …" message links back to the till.
- **Settings → Business details on receipts**: the demo already has an address, phone and message. Change the message (for example "Thank you for buying!") or add a TIN (optional, shown as given). The next receipt shows the change, offline too.
- **Settings → This device** (every role, works offline): whether this phone or computer can sell offline: secure address, app saved for offline use, storage kept by the browser, space, installed as an app, share sheet. Use it at a shop to see at a glance whether the phone is ready. On a phone the menu opens from the button at the top left.
- On a receipt, **Share** opens the phone's share sheet with the receipt as a **PDF** (with the shop logo) so the customer gets it on WhatsApp. On a laptop or in the desktop app it saves the PDF instead, to attach by hand. It is built on the device, so it works offline.
- Email and SMS alerts (needs a Brevo key on the server, ADR-065; the demo has none): connecting or changing the payment account emails every owner, and texts those with a phone number. `manage.py send_messages` sends them.
- **Settings → Your plan** shows usage against the plan, for example "Products 13 of 20000". Limits are plan data, and the server enforces them.

- As the owner, **Settings → Your data → Download my data** gives one zip with everything the business has recorded, plus a checked summary of the totals. Points: the data belongs to the owner and can leave at any time; the same file moves a business to its own server later; passwords are never in it.

## 10. Points to make

- Sales are never lost: each is saved on the device first and sent exactly once. Retries, reloads and server outages are all handled.
- The server is the authority: it recalculates every total, keeps the ledger of stock, and flags anything odd instead of silently changing it.
- Every business's data is isolated. Every change is audited and cannot be edited afterwards.

## Known limits to mention if asked

- MoMo and card typed in by hand, and bank transfers, are recorded, not verified; only payments asked through the business's payment account are confirmed by the provider (the demo uses the fake provider; Paystack is built but tried only in test mode, and live mode stays off until Paystack answers our questions, doc 21). A refund of a payment typed in by hand is still done outside the app. Payment fees are only what the owner enters. We make no claim of regulatory compliance. Exchanges are a return then a new sale. Offline approval works only on a till where the manager has approved with their PIN while online in the last 7 days, and only in browsers that can sign (Settings → This device). Tax is a later step. Two-step sign-in (authenticator codes) was built in Phase 5 and is switched off for now, waiting for the owner's decision on the approach. Editing a customer's details needs a connection, and so do transfers, stocktakes, stock adjustments, everything on Suppliers and the Reports page (back-office work, decision D9). Reports are on screen and CSV; there is no PDF yet (D14). Supplier returns, credit notes and deposits are not in yet; a goods receipt cannot be edited (fix the stock with an adjustment). A supplier paid in cash from the till should also be recorded as a pay-out on the shift; the two are not linked.
- On a plain-HTTP network address the app works online only; offline needs HTTPS or localhost.
- Labels print through the print dialog only, never silently. Which receipt printers, label printers, drawers and scanners are supported is decided only by the owner's hardware session (`docs/hardware-matrix.md`, doc 23); until then, no model is promised. The desktop app is for Windows, unsigned for tests (Windows warns on first run), and has no automatic updates yet (Phase 8). A cash refund doesn't open the drawer by itself: use **Open drawer**, which is recorded.
- Development and demo use SQLite; production will use PostgreSQL (the tests already run on both).
