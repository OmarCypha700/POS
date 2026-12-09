# 18 — Two-Till Rehearsal on a Local Server (step 4B.4)

**Why:** this proves Phase 4 exit criterion 4 (doc 16 §6): *two tills on a local server sell when the internet is down, and keep selling when the local server is down, through their outbox.* Afterwards every sale must have arrived **exactly once** and the books must agree.

**Who:** the product owner, with the shop's server PC and two tills. About 60 minutes, plus the install. No developer tools are needed.

**What you need**

| Item | Notes |
|---|---|
| The server PC | Installed from doc 17 alone (this is also the step 4B.3 check): `localserver.py status` says **All good**, with App and HTTPS **Running** |
| Till 1 | A Windows PC or laptop with Chrome or Edge (not the server PC) |
| Till 2 | An Android phone with Chrome. If you have an iPhone, use it as a third till or repeat with it later (doc 17 §7 has its certificate steps) |
| A Wi-Fi router | One whose internet you can cut: unplug the cable from the wall/modem into the router (its WAN or internet port), or switch off mobile data on a router that uses a SIM. The Wi-Fi itself must stay on |
| Sign-ins | The owner on Till 1; on Till 2 a cashier you add in §2 (**Staff**) |
| This page, printed or on a third screen | Fill in the results in §8 as you go |

Use made-up products only. Write times in the results table, so we can match them with the server's log if anything looks wrong.

---

## 1. Before you start (10 min)

1. On the server PC, run `localserver.py status` in PowerShell (as in doc 17 §4). Write down the **HTTPS** addresses and that it says **All good**.
2. The server PC, Till 1 and Till 2 are on the **same Wi-Fi**. The internet is **on** for now.
3. On each till, open `http://<server address>/connect/` (for example `http://192.168.1.10/connect/`). On the phone you can scan the QR code shown on Till 1's connect page.
4. Follow the steps on that page for the device: download the shop's certificate, compare its fingerprint with the one printed when the certificates were made (doc 17 §7), install it.
5. Open `https://<server address>/` on each till. There must be **no** certificate warning. If there is one, stop: the certificate is not installed correctly (note what the browser said).
6. **Install the app** on each till: Chrome/Edge menu → **Install app** (phone: **Add to Home screen**). From now on open it from the installed icon.

✔ Record: no certificate warning on either till; the app installed on both.

## 2. Set up the business for the rehearsal (10 min)

On **Till 1**, sign in as the owner.

1. **Business** → under the branch, **Add register**: name `Till 2`, code `R2`. (Setup made `Till 1`, `R1`.)
2. **Products** → **Add product**, three products, then **Count stock** on each with the **Counted quantity** below (reason **Recount**):

   | Product | Selling price | Counted quantity |
   |---|---|---|
   | Milo 400g | 35.00 | 10 |
   | Sugar 1kg | 15.00 | 5 |
   | Bread | 10.00 | 20 |

3. **Staff** → **Add a person**: name `Abena`, a phone number, a password of at least 10 characters (twice), role **Cashier**, where **Some tills** → **Till 2**. Write the password on paper for the cashier.
4. **Checkout**: when asked which register this device is, choose **Till 1 (R1)**.
5. On **Till 2** (the phone), open the installed app and sign in as **Abena**. Only **Till 2 (R2)** is offered: choose it. She has no Products, Reports or Staff in her menu.
6. If a yellow **Open the till** card appears (shifts are on for the Business plan), you can ignore it: a sale is never blocked by it. Or open a shift with 0 on each till.
7. **Settings → This device** on each till: every line has a ✓ (secure address, offline storage). Write down any ✗.

✔ Record: both tills show the three products with stock 10, 5 and 20.

## 3. Internet off: the tills sell through the server (10 min)

1. **Cut the internet** at the router (keep the Wi-Fi on). Optional check: on the phone, open any website: it fails.
2. Both tills still show **Online** and **Everything sent** at the top: they reach the server on the shop's network.
3. **Till 1** sells **2 × Milo 400g**, cash, tendered 100 → change 30. The receipt says **Sent to the server.**
4. On **Till 2**, press **Sync now** (or wait a few seconds): Milo now shows **8** in stock. *This is shared stock.*
5. **Till 2** sells **3 × Bread**, cash, tendered 50 → change 20. Receipt: **Sent to the server.**
6. On **Till 1**, Bread now shows **17** after a moment.

✔ Record: both sales sent at once; each till saw the other's stock change.

## 4. Server off: each till keeps selling (15 min)

1. On the server PC, in PowerShell **as administrator**: `.\.venv\Scripts\python localserver.py stop`. (Optional, harder test: switch the server PC off at the wall instead. Then in §5 just switch it on again.)
2. Within a few seconds both tills show **Can't reach the server**.
3. **Close the app completely on both tills and open it again** (phone: swipe it away from recent apps; PC: close the window). It must open with the products and stock. *This is the offline start that needs HTTPS.*
4. Sell, writing down each receipt number:
   - **Till 1:** **3 × Sugar 1kg**, cash, tendered 50 → change 5. Receipt: **Saved on this device. It will be sent to the server automatically.**
   - **Till 2:** **4 × Sugar 1kg**, cash, tendered 60 → no change. The cart warns about stock: Till 2 still believes there are 5, and the other till has just sold 3 that it cannot know about. **The sale goes through anyway.**
   - **Till 1:** **1 × Milo 400g**, cash, tendered 35.
   - **Till 2:** **2 × Bread**, cash, tendered 20.
5. The top line on each till says **2 waiting to send**. **Sales → This device** lists two **Not sent yet**.
6. Leave it like this for at least 2 minutes.

✔ Record: both tills reopened with no server; 4 sales saved; nothing refused.

## 5. Server back: everything arrives once (10 min)

1. On the server PC, as administrator: `.\.venv\Scripts\python localserver.py start` (or, if you switched it off, switch it on and wait about 2 minutes: the server starts by itself).
2. Within about a minute both tills show **Online** and **Everything sent**, without anyone pressing anything. **Sales → This device** shows every sale as **Sent**.
3. Press **Sync now** on both tills twice more. *Sending again must never add a sale twice.*
4. Bring the internet back at the router (it is not needed, but this is the normal state).

✔ Record: the time it took to show **Everything sent**; all sales **Sent** on both tills.

## 6. The books agree (10 min)

On **Till 1**, as the owner:

1. **Reports → Sales by till**, today. It must show:

   | Till | Sales (the number) | Net sales |
   |---|---|---|
   | Till 1 | 3 | GHS 150.00 (70 + 45 + 35) |
   | Till 2 | 3 | GHS 110.00 (30 + 60 + 20) |
   | **Total** | **6** | **GHS 260.00** |

   If a sale appears twice, or the total is not 260.00, stop and note it.
2. **Sales by product**: sold Milo 3 (net sales 105.00), Sugar 7 (105.00), Bread 5 (50.00). Total net sales 260.00, the same as by till.
3. **Sales by staff member**: the owner 3 sales (150.00), Abena 3 sales (110.00).
4. **Payment methods**: cash 260.00, nothing else.
5. **Stock on hand**: Milo **7**, Sugar **−2**, Bread **15**.
6. **Needs attention → Flags for managers**: a flag that **Sugar 1kg went below zero (-2.000)**. This is right: the two tills sold 7 while 5 were on record, because neither could see the other's sale. Nothing was lost and nobody was blocked.
7. Resolve it as a shop would: **Products → Sugar 1kg → Count stock**, counted **0** (or what is really on the shelf), reason **Recount**; then **Mark resolved** on the flag.
8. **Today**: net sales GHS 260.00.

✔ Record: every figure above, and whether each matched.

## 7. Restart and backup (5 min, optional but recommended)

1. **Restart the server PC** (Start → Power → Restart). Do not sign in to it.
2. After about 2 minutes, without signing in on the server, both tills show **Online**. Sell **1 × Bread** on Till 2: **Sent to the server.**
3. Sign in on the server PC and run `localserver.py status`: **All good**, App and HTTPS **Running**.
4. Run `localserver.py backup` (or check the next morning that the nightly backup ran: `status` shows a backup less than a day old, and `backend\logs\backup-last.log` ends without an error).

✔ Record: the server came back by itself after a restart; the till sold through it.

## 8. Results

Copy this table, fill it in, and send it back (a photo is fine).

| # | Check | Expected | Result (✔/✘, what you saw, time) |
|---|---|---|---|
| 1 | Certificate installed, no warning | Till 1 ✔, Till 2 ✔ | |
| 2 | App installed on both tills | ✔ | |
| 3 | Cashier added in Staff, signs in on Till 2, only Till 2 offered; Settings → This device all ✓ | Both tills | |
| 4 | Internet off: sales sent at once | 2 sales, **Sent to the server.** | |
| 5 | Internet off: shared stock | Milo 8 on Till 2; Bread 17 on Till 1 | |
| 6 | Server off: apps reopen offline | Both, with products and stock | |
| 7 | Server off: 4 sales saved, none refused | **2 waiting to send** on each | |
| 8 | Server back: sent by themselves | **Everything sent**, in __ seconds | |
| 9 | Sales by till | 3 + 3 = 6 sales, GHS 260.00 | |
| 10 | Sales by product = by till | 260.00 | |
| 11 | Payment methods; sales by staff member | Cash 260.00; owner 150.00, Abena 110.00 | |
| 12 | Stock on hand | Milo 7, Sugar −2, Bread 15 | |
| 13 | Negative stock flag | Sugar −2.000, resolved by a count | |
| 14 | Restart: server back without sign-in | Till 2 sale sent | |
| 15 | `status` after restart | All good, tasks Running | |

Devices used: Till 1 ____________________ (Windows version, browser), Till 2 ____________________ (phone model, Android version, Chrome version), router ____________________.

**Criterion 4 is met** when checks 4–12 all pass. Checks 1–3 and 14–15 confirm the install (step 4B.3) and are needed before Phase 4 is closed.

## 9. If something goes wrong

- **Certificate warning on a till:** the certificate is missing or was installed in the wrong place. On Android it must be installed as a **CA certificate** (doc 17 §7). Note the browser's message.
- **A till cannot reach the server with the internet off:** check the till is on the shop's Wi-Fi (not mobile data), and that Windows on the server treats the network as **Private** (`install` warns if not).
- **The app does not open with the server off:** note whether it was opened from the installed icon, and what **Settings → This device** showed in §2.
- **A sale stays Not sent yet:** open **Needs attention** on that till and note the message; do not clear the app's data.
- **Totals differ:** do not change anything. Note the figures and the times, and run `localserver.py backup` so the state is kept for us to look at.
