# 30 — Batch and Expiry Tracking Plan

**Date:** 20 December 2026
**Status:** Accepted by the product owner on 20 December 2026, with the suggestions in §8. Decision record: ADR-066. Progress in §9.
**Builds on:** the stock ledger (Phase 4, doc 16), the offline till (doc 11), sync (doc 06, including the shared-till scope), module switches (doc 27, ADR-062)

## 1. Goal

A pharmacy, or any shop selling perishable goods, can see **which batch** of a product it holds, **when each batch expires**, and **which sales each batch went into**. The till does not sell expired stock.

> A pharmacy receives Paracetamol 500mg twice: batch A12 (expires March 2027, 40 boxes) and batch B07 (expires November 2027, 60 boxes). The cashier scans a box; the till takes it from A12, the earlier one. In February the expiry list shows A12 with 6 boxes left. Later the maker recalls B07: the manager types `B07` and sees the boxes left in each branch and every receipt that included it.

This covers batches and expiry only. It does **not** make the system a pharmacy system: prescriptions, controlled-medicine registers and dispensing labels are separate work. Check what your regulator requires.

## 2. Where things stand

- There is no batch or expiry anywhere. The only trace is **Expired** as a reason for a stock adjustment.
- The product requirements (doc 01) say batch and expiry tracking SHOULD be supported.
- Every stock change already goes through one function, `inventory.record_movement()`, which adds to an append-only ledger and updates one total per product and branch (`StockLevel`). This is the right place to add batches.
- A delivery, a transfer and a stocktake each allow a product **only once**. Batches need the same product more than once.
- A sale line records the product, not where the stock came from.

## 3. Scope

| In | Out (for now) |
|---|---|
| Batch number and expiry date recorded on delivery | Serial numbers (one per item) |
| Stock by batch, and a list of what is expiring | Prescriptions, patient records, controlled-medicine registers |
| Earliest-expiry-first selling, expired stock blocked at the till | Scanning GS1 DataMatrix (product, batch and expiry in one scan). Worth doing later |
| Batch-aware returns, transfers, stocktakes and write-offs | Price reductions for stock near expiry |
| Recall by batch number | Sending recall messages to customers |
| Switched on per business, then per product | Supplier returns |

## 4. How it works

### 4.1 Two switches

- **Module "Batches and expiry"**, per business, **off by default** (`starts_off=True`). Without that flag every existing business would get it, because new modules start on.
- **`track_batches` on a product**, like today's `track_stock`. A pharmacy also sells soap and toothbrushes, and the cashier should not be asked about batches for those.

A new pharmacy should start with the module on. Business types can currently only switch modules **off** (`BUSINESS_TYPE_OFF`), so this needs a matching "switched on for this type" list, used only when a business is created.

### 4.2 Data

| Change | Detail |
|---|---|
| New `Batch` | product variant, batch number, expiry date. One per business, variant and number |
| New `BatchLevel` | batch, branch, quantity on hand. Versioned, because it syncs to tills |
| `StockMovement` | a new, optional batch link |
| `StockLevel` | **unchanged**: still the total. Reports, reorder points and screens that use it keep working |

`record_movement()` gains an optional batch and updates the total and the batch together, in one transaction.

**Stock with no batch** is the total minus the sum of the batches. It is worked out, not stored. Stock that existed before the switch was turned on appears here, and is never guessed into a batch.

Expiry is a date. Packs that show only a month are saved as the last day of that month. Stock is usable through its expiry date and expired from the next day.

### 4.3 Receiving

For a product that tracks batches, each delivery line asks for the batch number, expiry date and quantity. The same product may appear on several lines with different batches; the "listed twice" check moves from product to product-and-batch. A batch number already on file with a **different** expiry date is refused, so a typing mistake is caught.

A date already past is refused. A date inside the "expiring soon" window is accepted with a warning.

### 4.4 Starting off: the opening count

When a product starts tracking batches, its stock has no batch. An **opening batch count** lists what is on the shelf by batch and date, and moves that quantity out of "no batch". Anything left over is shown until someone counts it or writes it off.

### 4.5 Selling

- The till picks the batch that expires first and shows it on the line. The cashier can choose another (§8, question 1).
- Expired batches can't be picked (§8, question 2).
- A sale of more than one batch holds is split across batches: one sale line, several stock movements.
- The sale event becomes **version 9** and carries the batches per line.
- A sale without batches (an older till, or one that had none to show) is allocated by the server, earliest expiry first.

**The server never refuses a sale** that has already happened. As with `negative_stock` today, it records it and flags it for a manager:

| Flag | When |
|---|---|
| `expired_batch_sold` | The batch had expired on the date of the sale |
| `batch_short` | Two tills sold the same units offline, so the batch went below zero |
| `batch_unknown` | The till named a batch the server does not have |

Blocking expired stock is the **till's** job. It works from its own copy and its own clock.

### 4.6 Returns and voids

Returned stock goes back to the batch it was sold from, read from the sale's own stock movements. Today it goes back to the product only. A return that is not restocked is written off against the same batch. Expired stock returned by a customer is always written off.

### 4.7 Transfers, stocktakes, adjustments

- **Transfers:** each line names a batch, so the batch arrives in the other branch with its date.
- **Stocktakes:** the count sheet has one row per batch, plus one for "no batch". The rule of one line per product becomes one per product and batch.
- **Adjustments:** choosing a batch is required for a tracked product. Writing off expired stock starts from the expiry list, with the batch and quantity filled in.

### 4.8 Seeing it

- **Stock:** open a product to see quantity by batch.
- **Expiry list:** expired, and expiring in 30, 60 and 90 days, by branch, with the cost value at risk for people allowed to see costs.
- **Notice:** a count of expired and soon-to-expire batches for stock managers.
- **Recall:** search a batch number; see what is left in each branch and the sales it went into. The ledger already records the sale behind every movement, so this needs no new link on sale lines.

### 4.9 Offline and sync

Batches and their quantities join the till's catalogue, so the till can pick a batch and block expired stock without a connection. They follow the shared-till rule: a till holds its own branch's quantities and **no cost prices**. The offline database version goes up, and the sale is saved with its batches so the till's own quantities fall straight away.

### 4.10 Permissions

No new permission to begin with: whoever can see stock can see batches, and whoever can receive, transfer, count or adjust can do the same with batches. A cashier sees batches only at checkout.

## 5. Stages

| Stage | What | Done when |
|---|---|---|
| 1. Record | Switches, batch data, receiving, opening count, stock by batch, expiry list | A delivery with two batches of one product shows both, with dates; the totals match today's |
| 2. Sell | Earliest-expiry picking, blocking at the till, sale v9, server allocation and flags, returns and voids, sync | An offline till sells from the earliest batch, refuses an expired one, and the server agrees after syncing |
| 3. Control | Transfers, stocktakes, adjustments, recall | A batch can be followed from delivery to sale, branch move, count and recall |

Each stage can be tested on its own, but **a pharmacy should not rely on it until all three are done**. Until then, stock moved in other ways would slip into "no batch". The module stays marked as a preview until stage 3 is finished.

This is larger than the variants work. Stage 2 is the riskiest, because it changes the sale.

## 6. Risks

| Risk | What limits it |
|---|---|
| The cashier hands over a different box from the one the till chose | The batch is shown on the line; regular stocktakes by batch. No software can fully prevent this |
| Wrong date typed at receiving | A batch number with a conflicting date is refused; past dates refused |
| Till clock wrong, so expired stock is sold or good stock blocked | The server checks again on sync and flags it |
| Batch totals drift from the product total | Both change in one transaction; a check command reports any difference |
| Slower checkout | No questions for products that don't track batches; the batch is picked automatically |
| A very long list of old, empty batches on the till | Only batches with stock are sent |

## 7. Tests and other files

- Server: allocation order, splitting, expiry boundary, two offline tills, returns, the "no batch" remainder, every movement path, and that a business with the module off behaves exactly as today.
- Till: picking, blocking offline, the database upgrade, and no costs on a till.
- To update with the code: `contracts/openapi.yaml`, `contracts/errors.json`, the sale v9 schema, the permission matrix, `migration/entities.py` (so moving a business carries batches), and the demo data.
- Deployment needs a database migration. On PythonAnywhere, run `migrate` after loading the site's WSGI file, so it reads the database the site uses (`demo.py manage` may read another), then reload.

## 8. Decisions for you

| # | Question | Suggested |
|---|---|---|
| 1 | May a cashier choose a different batch from the earliest-expiring one? | Yes, among batches that haven't expired; record it |
| 2 | Is an expired batch blocked outright, or sellable with a manager's PIN? | Blocked outright |
| 3 | How many days count as "expiring soon"? | 90, changeable in Settings |
| 4 | Is a batch number required, or is the expiry date enough? | Both for medicines. Without a number, a recall can't be traced |
| 5 | What happens to batch data if the module is switched off? | Keep it; hide it; stock totals carry on |
| 6 | Who tries it first? | One real pharmacy branch, on a copy of its data |

## 9. Progress

**Stage 1, built 20 December 2026** (preview; not for a pharmacy to rely on yet).

In: the business switch (off by default) and the per-product switch, batch numbers and expiry dates on deliveries, the opening batch count, the batch and expiry list with filters, and moving-a-business support.

Changes from the plan at stage 1, to be done later:
- New pharmacies do **not** start with the module on yet. That waits for stage 3.

**Stage 2, built 20 December 2026** (still preview).

In: the till picks the earliest-expiring batch and shows it, the cashier may choose another that has not expired, expired-only stock is refused, sales of more than one batch are split, sale event v9, server allocation and the flags `expired_batch_sold`, `batch_short` and `batch_unknown`, returns and voids to the batch sold from (expired goods written off), batches on tills (local database version 11), the expiry notice and the "expiring soon" setting.


**Stage 3, built 20 December 2026.** All three stages are in; the preview label is gone.

In: transfers, stocktakes and adjustments name batches, a batch found on the shelf can be added to a count, write-off from the expiry list, tracing a batch number (quantity left per branch and its history), new pharmacies start with batches on, and `manage.py check_batches`, which reports batch quantities that need attention.

As built:
- A count or a removal can also be of "no batch"; nothing takes more than is there.
- A stocktake judges a batched product as a whole: stock that only moved between its rows is not a difference and needs no approval.
- Demo data has no batched products yet.
- Still to do before relying on it: a trial at one pharmacy branch on a copy of its data (§8, question 6).
