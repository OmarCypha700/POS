"use client";

import { Dialog } from "@/components/dialog";
import { CheckoutScreenSkeleton } from "@/components/skeleton-screens";
import { ChevronUp, Minus, Plus, Search, ShoppingBag, Split, Trash2, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { v7 as uuidv7 } from "uuid";

import { FormError } from "@/components/form-field";
import { ScanButton } from "@/components/scan-button";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { PAYMENT_METHODS, TENDER_METHODS } from "@/domain/sale";
import { ApprovalPrompt } from "@/features/approvals/approval-prompt";
import { CustomerPicker } from "@/features/customers/customer-picker";
import { GettingStarted } from "@/features/setup/getting-started";
import { IDLE_SNAPSHOT, buildSnapshot, thanksSnapshot } from "@/features/customer-display/display-snapshot";
import { CustomerScreenButton, useDisplayEnabled } from "@/features/customer-display/till-display";
import { useDisplaySender } from "@/features/customer-display/use-display-sender";
import { useNotify } from "@/features/notifications/notifications";
import { cashNeedsShift } from "@/features/shifts/shift-rule";
import { OpenDrawer, ShiftBar, ShiftUiProvider, useOpenShift, useShiftUi } from "@/features/shifts/shift-bar";
import { useSync } from "@/features/sync/sync-provider";
import { activeCategories, findByBarcode, sellableItems } from "@/offline/catalogue";
import { businessDate, planBatches, sellableBatches } from "@/offline/sales/batches";
import { expiryText } from "@/features/stock/batch-logic";
import { creditLimitWarning, getCustomer } from "@/offline/customers/customers";
import { discardHeld, holdSale, refreshHeldCart } from "@/offline/sales/held";
import { sessionStore } from "@/services/api/session-store";

import {
  addItem,
  cartTotals,
  changeQuantity,
  discountLabel,
  discountOverLimit,
  formatQuantity,
  isValidQuantity,
  removeLine, setBatch,
  setLineDiscount,
  setQuantity,
  stockLevel,
  stockWarning,
} from "./cart";
import { ChooseRegister } from "./choose-register";
import { DiscountEditor } from "./discount-editor";
import { HeldSales, useHeldCount } from "./held-sales";
import { PaymentPanel } from "./payment-panel";
import { allOutOfStock, priceRange, productTiles } from "./product-tiles";
import { ProviderPayment } from "./provider-payment";
import { gatewayAvailable } from "./provider-payment-logic";
import {
  addConfirmedPayment,
  addPayment,
  canSplit,
  hasConfirmedPayment,
  initialPayments,
  paymentSummary,
} from "./payments";
import { Receipt } from "./receipt";
import { useBarcodeScanner } from "./scanner";
import { useCompactScreen, useSaleDialog } from "./use-sale-dialog";

const STOCK_PILL = {
  ok: "bg-muted text-muted-foreground",
  low: "bg-destructive/12 font-semibold text-destructive ring-1 ring-destructive/30 ring-inset",
  out: "bg-destructive font-semibold text-status-foreground",
};

/** What is left of a product, red when it is running low or gone. */
function StockLeft({ onHand }) {
  const level = stockLevel(onHand);
  return (
    <span data-level={level} className={`rounded-full px-2 py-0.5 text-xs whitespace-nowrap tabular-nums ${STOCK_PILL[level]}`}>
      {level === "out" ? "Out of stock" : `${formatQuantity(onHand)} left`}
    </span>
  );
}

/** The variants of one product, to choose from. Out-of-stock ones are greyed, but can still be
 * sold: the count on record may be wrong or out of date (doc 11 D4). */
function VariantPicker({ tile, currency, onPick, onClose }) {
  return (
    <Dialog open={Boolean(tile)} onClose={onClose} title={tile?.name ?? ""} description="Choose one to add to the sale.">
      {/* Edge to edge, told apart by dividers rather than a card each. */}
      <ul className="-mx-4 grid divide-y border-y" aria-label={`Variants of ${tile?.name}`}>
        {tile?.options.map((item, i) => {
          const out = allOutOfStock([item]);
          return (
            <li key={item.variant_id}>
              <button
                type="button"
                data-autofocus={i === 0 ? true : undefined}
                data-out={out ? true : undefined}
                onClick={() => onPick(item)}
                className={`flex min-h-14 w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-muted focus-visible:-outline-offset-2 ${
                  out ? "bg-muted/60 text-muted-foreground" : ""
                }`}
              >
                <span className="min-w-0 font-medium [overflow-wrap:anywhere]">{item.variant_name || item.name}</span>
                <span className="flex shrink-0 flex-col items-end gap-1">
                  <span className="font-semibold tabular-nums">{formatMoney(item.price, currency)}</span>
                  {item.track_stock && item.on_hand !== null && <StockLeft onHand={item.on_hand} />}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </Dialog>
  );
}

/** Which batch the cashier should hand over; another can be chosen if there is more than one. */
function LineBatches({ line, pick, today, onChoose }) {
  if (pick.blocked) {
    return (
      <p className="text-xs text-destructive" role="alert">
        Only expired stock is on record. Remove this item.
      </p>
    );
  }
  const choices = sellableBatches(line.item.batches, today);
  return (
    <div className="grid gap-1 text-xs text-muted-foreground">
      {pick.parts.map((part) => (
        <p key={part.batch_id}>
          Batch {part.number}, expires {expiryText(part.expiry_date)}
          {pick.parts.length > 1 ? ` (${part.quantity})` : ""}
        </p>
      ))}
      {choices.length > 1 && (
        <select aria-label={`Batch of ${line.item.name}`} value={line.batch_id ?? ""}
          className="h-8 justify-self-start rounded-lg border bg-card pl-2 text-xs pointer-coarse:h-11"
          onChange={(e) => onChoose(e.target.value || null)}>
          <option value="">Earliest expiry first</option>
          {choices.map((b) => (
            <option key={b.batch_id} value={b.batch_id}>
              Batch {b.number}, {expiryText(b.expiry_date)}
            </option>
          ))}
        </select>
      )}
    </div>
  );
}

/** The till. Works fully offline from the local catalogue (doc 11 §5). */
export function Checkout() {
  const { till } = useSync();
  const router = useRouter();
  const permissions = till.context?.permissions;
  const sells = permissions?.includes("sales.sale.create");
  // Stock clerks (step 4.6) have no selling or business set-up to do: their work is Stock.
  const stockOnly =
    permissions?.includes("inventory.stock.adjust") && !permissions?.includes("organisations.register.view");

  useEffect(() => {
    // Members who do not sell land on the business screen (or Stock) instead.
    if (till.context && !sells) router.replace(stockOnly ? "/stock/" : "/dashboard/");
  }, [till.context, sells, stockOnly, router]);

  if (till.loading) return <CheckoutScreenSkeleton />;
  if (till.error) return <FormError>Could not load this device&apos;s details.</FormError>;
  if (!sells) return null;
  if (!till.context.register_id) return <ChooseRegister />;
  // Passed into the till's left column, so nothing above the sale panel can push it down.
  return (
    <ShiftUiProvider>
      <Till
        above={
          <>
            <GettingStarted />
            <CustomerScreenButton />
            <ShiftBar />
            <OpenDrawer />
          </>
        }
      />
    </ShiftUiProvider>
  );
}

function Till({ above }) {
  const { repo, till, sell, status, online } = useSync();
  const { currency, branch_id: branchId } = till.context;
  const canAddProducts = till.context.permissions?.includes("catalogue.product.create");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState([]);
  const [categories, setCategories] = useState([]);
  // One tile per product; `picking` is the product whose variants are being chosen from.
  const tiles = useMemo(() => productTiles(items), [items]);
  const [picking, setPicking] = useState(null);
  const pickingTile = tiles.find((t) => t.product_id === picking && t.options.length > 1) ?? null;
  const [categoryId, setCategoryId] = useState(null);
  const [cart, setCart] = useState([]);
  const [payments, setPayments] = useState(initialPayments);
  const [customer, setCustomer] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [receipt, setReceipt] = useState(null);
  const [salesMade, setSalesMade] = useState(0);
  // Step 4.3: discounts, approval above the seller's limit, held sales.
  const [saleDiscount, setSaleDiscount] = useState(null);
  const [editing, setEditing] = useState(null); // a variant id, "sale", or null
  const [approvalAsk, setApprovalAsk] = useState(null);
  const [showHeld, setShowHeld] = useState(false);
  const [heldVersion, setHeldVersion] = useState(0);
  const [notice, setNotice] = useState("");
  // A held sale being finished stays saved until it is completed or held again, so a reload
  // or a crashed tab cannot lose it; meanwhile it is left out of the list.
  const [resumedId, setResumedId] = useState(null);
  const heldCount = useHeldCount(heldVersion, resumedId);
  const discountLimit = till.context.discount_limit ?? null;
  const searchRef = useRef(null);
  // The cart list scrolls (about four lines show); the line just added or changed is kept in view.
  const linesRef = useRef(null);
  // Phones (step: till bottom bar): while the sale panel is scrolled out of view, a bar at the
  // bottom of the screen keeps the total and a way to pay in reach.
  const formRef = useRef(null);
  // On a small screen the sale panel is a dialog that "Pay" opens (it is beside the products
  // on a wide one).
  const compact = useCompactScreen();
  const [saleOpen, setSaleOpen] = useState(false);
  const dialog = compact && saleOpen && !receipt;
  useSaleDialog({ open: dialog, onClose: () => setSaleOpen(false), panelRef: formRef });
  const [touched, setTouched] = useState(null);
  const paymentRef = useRef(null);
  const permissions = till.context.permissions ?? [];
  const seesCustomers = permissions.includes("customers.customer.view");
  const givesCredit = permissions.includes("sales.credit.give");
  const methods = givesCredit ? TENDER_METHODS : PAYMENT_METHODS;

  // Category buttons (step 3.2); refreshed with the catalogue.
  useEffect(() => {
    let cancelled = false;
    activeCategories(repo).then((rows) => !cancelled && setCategories(rows));
    return () => {
      cancelled = true;
    };
  }, [repo, status?.catalogueSyncedAt]);
  // A category archived since it was chosen falls back to "All".
  const shownCategory = categories.some((c) => c.id === categoryId) ? categoryId : null;

  // Product list from the local catalogue; refreshed when the catalogue or stock changes.
  useEffect(() => {
    let cancelled = false;
    const timer = setTimeout(() => {
      sellableItems(repo, { branchId, search: query, categoryId: shownCategory }).then(
        (rows) => !cancelled && setItems(rows),
      );
    }, 120);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [repo, branchId, query, shownCategory, status?.catalogueSyncedAt, salesMade]);

  // Keep cart lines' stock figures current as stock changes.
  const stockById = useMemo(
    () => new Map(items.map((i) => [i.variant_id, { on_hand: i.on_hand, batches: i.batches }])),
    [items],
  );
  const lines = cart.map((line) =>
    stockById.has(line.item.variant_id)
      ? { ...line, item: { ...line.item, ...stockById.get(line.item.variant_id) } }
      : line,
  );
  // Doc 30: which batch each line will take from, and whether only expired stock is left.
  const batchesOn = till.context?.batches_on === true;
  const today = businessDate(till.context?.timezone);
  const picks = lines.map((line) =>
    batchesOn && line.item.track_batches && isValidQuantity(line.quantity)
      ? planBatches(line.item.batches, {
          quantity: line.quantity,
          today,
          onHand: line.item.on_hand,
          chosen: line.batch_id,
        })
      : null,
  );

  const totals = cartTotals(lines, "0", currency, saleDiscount);
  const discountOver = discountOverLimit(totals, discountLimit);
  const payment = paymentSummary(totals.total, payments, currency, { customer });
  const overLimit = customer && creditLimitWarning(customer, customer.owed, payment.credit);
  const allValid = lines.every((line) => isValidQuantity(line.quantity));
  const canComplete =
    lines.length > 0 && allValid && payment.canComplete && !totals.discount_error && !busy &&
    !picks.some((pick) => pick?.blocked);
  // Owner's rule: a cash sale needs an open shift, or no drawer count would include it.
  const { loading: shiftLoading, shift: openShift } = useOpenShift();
  const { show: showShiftDialog } = useShiftUi();
  const notify = useNotify();
  // The Digital button goes straight to the provider when the business has a payment account and
  // this till is online and allowed to use it; otherwise it is recorded by hand.
  const [providerOpen, setProviderOpen] = useState(false);
  const [providerBusy, setProviderBusy] = useState(false);
  const providerAvailable = gatewayAvailable(till.context, online) && lines.length > 0 && Number(payment.due) > 0;
  const closeProvider = useCallback(() => setProviderOpen(false), []);
  // The customer screen (doc 29): told what the sale looks like, never able to change it.
  const [qrUrl, setQrUrl] = useState(null);
  const [thanksTotal, setThanksTotal] = useState(null);
  const displayOn = useDisplayEnabled();
  useDisplaySender(
    displayOn,
    lines.length
      ? buildSnapshot({ cart: lines, totals, payment, currency, qrUrl })
      : thanksTotal !== null
        ? thanksSnapshot({ total: thanksTotal, currency })
        : IDLE_SNAPSHOT,
  );
  const needsShift = !shiftLoading && cashNeedsShift(till.context, Boolean(openShift), payment.entries);

  function add(item) {
    setCart((current) => addItem(current, item));
    setTouched({ id: item.variant_id, at: Date.now() });
    setError("");
  }

  useEffect(() => {
    const list = linesRef.current;
    const row = touched && list?.querySelector(`[data-line="${CSS.escape(touched.id)}"]`);
    if (!row) return;
    if (row.offsetTop < list.scrollTop) list.scrollTop = row.offsetTop;
    else if (row.offsetTop + row.offsetHeight > list.scrollTop + list.clientHeight) {
      list.scrollTop = row.offsetTop + row.offsetHeight - list.clientHeight;
    }
  }, [touched]);

  // A payment added by "Split" is brought into view when the sale panel is full.
  const paymentCount = useRef(1);
  useEffect(() => {
    const area = paymentRef.current;
    if (area && payments.length > paymentCount.current) area.scrollTop = area.scrollHeight;
    paymentCount.current = payments.length;
  }, [payments.length]);

  // A scanner works wherever the focus is on the till (step 4.8), not only in the search box.
  const onCodeScanned = async (code) => {
    const scanned = await findByBarcode(repo, code, { branchId });
    if (!scanned) {
      setNotice(`No product has the barcode ${code}.`);
      return;
    }
    if (receipt) setReceipt(null); // scanning after a sale starts the next one
    setPicking(null); // the barcode already says which variant
    add(scanned);
    setNotice("");
  };
  useBarcodeScanner(onCodeScanned, { enabled: !approvalAsk });

  /** Tapping a tile: add it, or ask which variant first. */
  function choose(tile) {
    if (tile.options.length > 1) setPicking(tile.product_id);
    else add(tile.options[0]);
  }

  async function onSearchKey(event) {
    if (event.key !== "Enter") return;
    event.preventDefault();
    const scanned = await findByBarcode(repo, query, { branchId });
    if (scanned) add(scanned);
    else if (tiles.length === 1) choose(tiles[0]);
    else return;
    setQuery("");
  }

  function resetSale() {
    setCart([]);
    setPayments(initialPayments());
    setCustomer(null);
    setSaleDiscount(null);
    setEditing(null);
    setProviderOpen(false);
    setThanksTotal(null);
  }

  async function finish(approvals, saleId) {
    setBusy(true);
    setError("");
    try {
      const sale = await sell(lines, payments, customer?.id ?? null, { saleDiscount, approvals, saleId });
      setReceipt(sale);
      setSaleOpen(false);
      resetSale();
      setThanksTotal(totals.total);
      await dropResumed();
      setNotice("");
      setSalesMade((n) => n + 1);
    } catch (err) {
      setError(err.message || "The sale could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  function complete(event) {
    event.preventDefault();
    if (!canComplete) return;
    if (needsShift) {
      setError("Open a shift before taking cash, so the drawer count includes this sale.");
      showShiftDialog("open");
      return;
    }
    if (!discountOver) {
      finish([]);
      return;
    }
    // Above the seller's own limit (D5): a manager approves first (step 4.2's prompt). Without
    // internet, a manager set up on this till signs the approval here (step 4.5); the
    // signature names the sale, so its id is made now.
    const saleId = uuidv7();
    setApprovalAsk({
      saleId,
      ask: {
        action: "sales.discount",
        summary: `Discount of ${formatMoney(totals.discount_total, currency)} (up to ${totals.max_discount_percent}% on an item) on a sale of ${formatMoney(totals.subtotal, currency)}`,
        amount: totals.discount_total,
        before: { total: totals.subtotal },
        after: { discount_percent: totals.max_discount_percent, total: totals.total },
      },
      sign: {
        record_id: saleId,
        target_type: "sale",
        target_id: saleId,
        amount: totals.discount_total,
        currency,
        percent: totals.max_discount_percent,
        requested_by: sessionStore.getSession()?.membership_id,
      },
    });
  }

  async function dropResumed() {
    if (!resumedId) return;
    await discardHeld(repo, resumedId);
    setResumedId(null);
    setHeldVersion((n) => n + 1);
  }

  async function hold() {
    if (!lines.length) return;
    await holdSale(repo, { context: till.context, cart: lines, customer, saleDiscount, total: totals.total });
    await dropResumed();
    resetSale();
    setSaleOpen(false);
    setNotice("Sale held. Find it under Held sales.");
    setHeldVersion((n) => n + 1);
  }

  async function continueHeld(held) {
    const taken = await repo.get("held_sales", held.id);
    if (!taken) return;
    setResumedId(taken.id);
    const current = new Map(
      (await sellableItems(repo, { branchId })).map((item) => [item.variant_id, item]),
    );
    const refreshed = refreshHeldCart(taken.cart, current);
    setCart(refreshed.cart);
    setSaleDiscount(taken.sale_discount);
    setCustomer(taken.customer ? ((await getCustomer(repo, taken.customer.id)) ?? null) : null);
    setPayments(initialPayments());
    setShowHeld(false);
    setHeldVersion((n) => n + 1);
    const notes = [];
    if (refreshed.repriced.length) notes.push(`Price changed since it was held: ${refreshed.repriced.join(", ")}.`);
    if (refreshed.removed.length) notes.push(`No longer sold, taken off: ${refreshed.removed.join(", ")}.`);
    setNotice(notes.join(" "));
  }

  function newSale() {
    setReceipt(null);
    setThanksTotal(null);
    setTimeout(() => searchRef.current?.focus(), 0);
  }

  function openSale(withHeld = false) {
    setSaleOpen(true);
    if (withHeld) setShowHeld(true);
  }

  const approval = approvalAsk && (
    <ApprovalPrompt
      ask={approvalAsk.ask}
      sign={approvalAsk.sign}
      onApproved={(approval) => {
        const { saleId } = approvalAsk;
        setApprovalAsk(null);
        finish(approval ? [approval] : [], saleId);
      }}
      onClose={() => setApprovalAsk(null)}
    />
  );

  const columns = receipt
    ? ""
    : `md:grid-cols-[minmax(0,1fr)_22rem] xl:grid-cols-[minmax(0,1fr)_24rem] till:grid-rows-[minmax(0,1fr)] ${
        lines.length > 0 || heldCount > 0 ? "pb-24 md:pb-0" : ""
      }`;

  return (
    <div className={`grid gap-5 till:min-h-0 till:flex-1 ${columns}`}>
      {approval}
      <VariantPicker
        tile={pickingTile}
        currency={currency}
        onClose={() => setPicking(null)}
        onPick={(item) => {
          add(item);
          setPicking(null);
          setQuery("");
        }}
      />
      {/* On wider screens this column scrolls and the sale panel beside it holds still. */}
      <div className="grid min-w-0 content-start gap-4 till:min-h-0 till:overflow-y-auto till:px-1 till:pb-1 till:[scrollbar-width:thin]">
      {above}
      {receipt ? (
        <Receipt sale={receipt} onNewSale={newSale} />
      ) : (
      <section aria-labelledby="products-heading" className="grid content-start gap-3">
        <h1 id="products-heading" className="sr-only">
          Products
        </h1>
        {notice && !dialog && <p role="status" className="text-sm text-warning md:hidden">{notice}</p>}
        <Label htmlFor="product-search" className="sr-only">Search or scan</Label>
        <div className="relative">
          <Search aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3.5 size-5 -translate-y-1/2 text-muted-foreground" />
          <Input
            id="product-search"
            ref={searchRef}
            className="h-12 rounded-xl pl-11 pr-12 text-base md:text-base"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={onSearchKey}
            placeholder="Search or scan an item"
            autoComplete="off"
            autoFocus
          />
          <ScanButton onScan={onCodeScanned} className="absolute top-1/2 right-2 -translate-y-1/2" />
        </div>
        {categories.length > 0 && (
          <div className="-mx-1 flex gap-1.5 overflow-x-auto px-1 pb-1 [scrollbar-width:none]" role="group" aria-label="Categories">
            {[{ id: null, name: "All" }, ...categories].map((category) => (
              <Button
                key={category.id ?? "all"}
                type="button"
                size="sm"
                className="h-9 rounded-full px-4 pointer-coarse:h-11"
                variant={shownCategory === category.id ? "default" : "outline"}
                aria-pressed={shownCategory === category.id}
                onClick={() => setCategoryId(category.id)}
              >
                {category.name}
              </Button>
            ))}
          </div>
        )}
        {query && shownCategory && (
          <p className="text-xs text-muted-foreground">Searching all categories.</p>
        )}
        {/* As many tiles a row as fit, so folding the sidebar away shows more of them. */}
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(9.5rem,1fr))] gap-2.5" aria-label="Products">
          {tiles.map((tile) => {
            const [first] = tile.options;
            const grouped = tile.options.length > 1;
            const out = grouped && allOutOfStock(tile.options);
            return (
              <li key={tile.product_id}>
                <button
                  type="button"
                  onClick={() => choose(tile)}
                  aria-haspopup={grouped ? "dialog" : undefined}
                  className={`group flex h-full min-h-24 w-full flex-col items-start gap-3 rounded-2xl border p-3 text-left text-sm shadow-card transition-[border-color,box-shadow,transform] duration-150 hover:-translate-y-px hover:border-primary/35 hover:shadow-lift active:translate-y-0 active:scale-[0.98] ${
                    out ? "border-dashed bg-muted text-muted-foreground" : "bg-card"
                  }`}
                >
                  <span className="line-clamp-2 leading-snug font-medium">{tile.name}</span>
                  <span className="mt-auto flex w-full flex-wrap items-end justify-between gap-x-2 gap-y-1">
                    <span className="text-base font-semibold tabular-nums">{priceRange(tile.options, currency)}</span>
                    {grouped ? (
                      out ? (
                        <StockLeft onHand="0" />
                      ) : (
                        <span className="rounded-full bg-secondary px-2 py-0.5 text-xs whitespace-nowrap text-secondary-foreground">
                          {tile.options.length} options
                        </span>
                      )
                    ) : (
                      first.track_stock && first.on_hand !== null && <StockLeft onHand={first.on_hand} />
                    )}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
        {items.length === 0 && (
          <p className="rounded-2xl border border-dashed border-input bg-card/60 px-4 py-10 text-center text-sm text-muted-foreground">
            {query ? (
              "No product matches."
            ) : shownCategory ? (
              "No products in this category."
            ) : canAddProducts ? (
              <>
                No products yet.{" "}
                <Link href="/products/" className="font-medium text-foreground underline underline-offset-2">
                  Add your first product
                </Link>
                ; it appears here straight away.
              </>
            ) : (
              "No products on this device yet. They download automatically when online."
            )}
          </p>
        )}
      </section>
      )}
      </div>

      {!receipt && dialog && (
        <button type="button" tabIndex={-1} aria-label="Close the sale" onClick={() => setSaleOpen(false)}
          className="no-print fixed inset-0 z-40 animate-in cursor-default bg-foreground/40 duration-200 fade-in-0 md:hidden" />
      )}
      {!receipt && (
      <form ref={formRef} onSubmit={complete} aria-labelledby="cart-heading"
        role={dialog ? "dialog" : undefined} aria-modal={dialog ? "true" : undefined} tabIndex={dialog ? -1 : undefined}
        className={`flex scroll-mt-20 flex-col gap-3 self-start rounded-2xl border bg-card p-4 shadow-card max-md:pb-0 md:sticky md:top-20 till:static till:h-full till:min-h-0 till:self-stretch till:gap-2.5 till:overflow-y-auto till:p-3.5 till-short:gap-1.5 till-short:p-3 ${
          saleOpen
            ? "max-md:fixed max-md:inset-x-0 max-md:bottom-0 max-md:z-50 max-md:max-h-[94dvh] max-md:animate-in max-md:overflow-y-auto max-md:overscroll-contain max-md:rounded-b-none max-md:rounded-t-3xl max-md:border-x-0 max-md:border-b-0 max-md:duration-200 max-md:slide-in-from-bottom-8 squat:max-h-dvh squat:rounded-t-none outline-none"
            : "max-md:hidden"
        }`}>
        {/* Phones: the title and the close button on one line, the item count and Held sales under
            them. Wider screens keep the title and count on the left, Held sales on the right. */}
        <div className="grid shrink-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2 gap-y-1.5 md:flex md:justify-between">
          <div className="contents md:flex md:items-baseline md:gap-2">
            <h2 id="cart-heading" className="text-lg font-semibold max-md:col-start-1 max-md:row-start-1">
              Current sale
            </h2>
            {lines.length > 0 && (
              <span className="text-sm font-normal text-muted-foreground max-md:col-start-1 max-md:row-start-2" data-testid="cart-count">
                {lines.length} {lines.length === 1 ? "item" : "items"}
              </span>
            )}
          </div>
          <div className="contents md:flex md:items-center md:gap-1.5">
            <Button type="button" size="sm" variant="outline" onClick={() => setShowHeld((v) => !v)}
              aria-expanded={showHeld} className="max-md:col-start-2 max-md:row-start-2">
              Held sales{heldCount > 0 ? ` (${heldCount})` : ""}
            </Button>
            <Button type="button" size="icon-sm" variant="ghost" aria-label="Close the sale"
              className="justify-self-end md:hidden max-md:col-start-2 max-md:row-start-1"
              onClick={() => setSaleOpen(false)}>
              <X aria-hidden="true" />
            </Button>
          </div>
        </div>
        {showHeld && (
          <div className="shrink-0 till:max-h-48 till:overflow-y-auto">
            <HeldSales version={heldVersion} cartEmpty={lines.length === 0} excludeId={resumedId}
              onContinue={continueHeld} onClose={() => setShowHeld(false)} />
          </div>
        )}
        {notice && <p role="status" className="text-sm text-warning">{notice}</p>}
        {lines.length === 0 && (
          <div className="grid shrink-0 place-items-center gap-2 rounded-xl bg-muted/60 px-4 py-8 text-center text-sm text-muted-foreground till:flex-1">
            <ShoppingBag aria-hidden="true" className="size-7 text-primary/60" />
            Tap a product to add it.
          </div>
        )}
        <ul
          ref={linesRef}
          aria-label="Items in this sale"
          tabIndex={lines.length > 4 ? 0 : undefined}
          className={`relative -mx-1 grid max-h-[18.5rem] max-md:max-h-none shrink-0 content-start gap-2 overflow-y-auto overscroll-contain px-1 [scrollbar-width:thin] ${
            lines.length > 0 ? "till:max-h-none till:min-h-[5.5rem] till:flex-1 till:basis-0" : "till:hidden"
          }`}
        >
          {lines.map((line, i) => {
            const warning = stockWarning(line);
            const id = `qty-${line.item.variant_id}`;
            return (
              <li key={line.item.variant_id} data-line={line.item.variant_id} className="grid gap-1.5 border-b pb-3 text-sm last:border-b-0 last:pb-1 till-short:gap-1 till-short:pb-1.5">
                <div className="flex justify-between gap-2">
                  <span className="font-medium">{line.item.name}</span>
                  <span>{formatMoney(totals.line_totals[i], currency)}</span>
                </div>
                {line.discount && totals.line_discounts[i] !== undefined && (
                  <div className="flex justify-between gap-2 text-success">
                    <span>Discount {discountLabel(line.discount, currency)}</span>
                    <span>−{formatMoney(totals.line_discounts[i], currency)}</span>
                  </div>
                )}
                <div className="flex items-center gap-1">
                  <Button type="button" size="icon-sm" variant="outline" aria-label={`One less ${line.item.name}`}
                    onClick={() => {
                      setCart((c) => changeQuantity(c, line.item.variant_id, -1));
                      setTouched({ id: line.item.variant_id, at: Date.now() });
                    }}>
                    <Minus />
                  </Button>
                  <label htmlFor={id} className="sr-only">Quantity of {line.item.name}</label>
                  <Input
                    id={id}
                    className="h-8 w-16 text-center tabular-nums pointer-coarse:h-11"
                    inputMode="decimal"
                    value={line.quantity}
                    aria-invalid={!isValidQuantity(line.quantity)}
                    onChange={(e) => setCart((c) => setQuantity(c, line.item.variant_id, e.target.value))}
                  />
                  <Button type="button" size="icon-sm" variant="outline" aria-label={`One more ${line.item.name}`}
                    onClick={() => {
                      setCart((c) => changeQuantity(c, line.item.variant_id, 1));
                      setTouched({ id: line.item.variant_id, at: Date.now() });
                    }}>
                    <Plus />
                  </Button>
                  <span className="ml-1 text-muted-foreground">× {formatMoney(line.item.price, currency)}</span>
                  <Button type="button" size="sm" variant="ghost" className="ml-auto"
                    aria-label={`Discount on ${line.item.name}`}
                    onClick={() => setEditing(editing === line.item.variant_id ? null : line.item.variant_id)}>
                    %
                  </Button>
                  <Button type="button" size="icon-sm" variant="ghost" aria-label={`Remove ${line.item.name}`}
                    className="text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                    onClick={() => setCart((c) => removeLine(c, line.item.variant_id))}>
                    <Trash2 />
                  </Button>
                </div>
                {editing === line.item.variant_id && (
                  <DiscountEditor id={`discount-${line.item.variant_id}`} label={`Discount on ${line.item.name}`}
                    current={line.discount} currency={currency}
                    onCancel={() => setEditing(null)}
                    onApply={(discount) => {
                      setCart((c) => setLineDiscount(c, line.item.variant_id, discount));
                      setEditing(null);
                    }} />
                )}
                {totals.discount_error?.lineNo === i + 1 && (
                  <p className="text-xs text-destructive" role="alert">{totals.discount_error.message}</p>
                )}
                {warning && <p className="text-xs text-warning">{warning}</p>}
                {picks[i] && (
                  <LineBatches line={line} pick={picks[i]} today={today}
                    onChoose={(batchId) => setCart((c) => setBatch(c, line.item.variant_id, batchId))} />
                )}
              </li>
            );
          })}
        </ul>

        {lines.length > 0 && (
          <div className="grid shrink-0 gap-1 text-sm till-short:gap-0">
            {totals.discount_total !== totals.subtotal && Number(totals.discount_total) > 0 && (
              <p className="flex justify-between text-muted-foreground">
                <span>Before discounts</span>
                <span>{formatMoney(totals.subtotal, currency)}</span>
              </p>
            )}
            <div className="flex items-center justify-between gap-2">
              <Button type="button" size="sm" variant="ghost" className="-ml-2 till-short:h-7"
                onClick={() => setEditing(editing === "sale" ? null : "sale")}>
                {saleDiscount ? `Sale discount ${discountLabel(saleDiscount, currency)}` : "Discount on the whole sale"}
              </Button>
              {saleDiscount && !totals.discount_error && (
                <span className="text-success">−{formatMoney(totals.sale_discount, currency)}</span>
              )}
            </div>
            {editing === "sale" && (
              <DiscountEditor id="discount-sale" label="Discount on the whole sale" current={saleDiscount}
                currency={currency} onCancel={() => setEditing(null)}
                onApply={(discount) => {
                  setSaleDiscount(discount);
                  setEditing(null);
                }} />
            )}
            {totals.discount_error && totals.discount_error.lineNo === null && (
              <p className="text-xs text-destructive" role="alert">{totals.discount_error.message}</p>
            )}
            {Number(totals.discount_total) > 0 && (
              <p className={discountOver ? "text-warning" : "text-muted-foreground"}
                data-testid="discount-limit">
                {discountOver
                  ? `Up to ${totals.max_discount_percent}% off an item: above your limit of ${discountLimit}%. A manager approves it when you complete the sale.`
                  : `Discounts ${formatMoney(totals.discount_total, currency)}${discountLimit === null ? "" : `, your limit ${discountLimit}%`}`}
              </p>
            )}
          </div>
        )}

        {/* Wider screens: the total sits under the items, as before. */}
        <p className="hidden md:flex shrink-0 items-baseline justify-between gap-3 rounded-xl bg-highlight/15 px-4 py-3 ring-1 ring-highlight/40 ring-inset till:py-2 till-short:py-1">
          <span className="font-medium">Total</span>
          <span data-testid="cart-total" className="text-3xl font-semibold tracking-tight tabular-nums till-short:text-2xl">
            {formatMoney(totals.total, currency)}
          </span>
        </p>

        {/* How it is paid. When the panel is full (a split payment, say) this part scrolls,
            and the total and the buttons stay in view. */}
        <div ref={paymentRef} className="grid content-start gap-3 till:min-h-0 till:gap-2.5 till:pb-px till:overflow-y-auto till-short:gap-1.5 till:[scrollbar-width:thin]">
        {seesCustomers && (
          <CustomerPicker
            customer={customer}
            currency={currency}
            canCreate={permissions.includes("customers.customer.create")}
            onChange={async (chosen) => {
              // Re-read so what they owe includes anything recorded since the list loaded.
              setCustomer(chosen ? ((await getCustomer(repo, chosen.id)) ?? chosen) : null);
            }}
          />
        )}
        <PaymentPanel
          methods={methods}
          payments={payments}
          onChange={setPayments}
          total={totals.total}
          currency={currency}
          summary={payment}
          disabled={lines.length === 0}
          confirmedBy={till.context.payment_gateway?.name}
          provider={
            providerAvailable
              ? {
                  available: true,
                  name: till.context.payment_gateway.name,
                  open: providerOpen,
                  locked: providerBusy,
                  onOpen: () => setProviderOpen(true),
                  onClose: closeProvider,
                }
              : null
          }
          providerSlot={
            providerAvailable && providerOpen ? (
              <ProviderPayment
                key={salesMade}
                gateway={till.context.payment_gateway}
                currency={currency}
                registerId={till.context.register_id}
                due={payment.due}
                online={online}
                onActive={setProviderBusy}
                onQr={setQrUrl}
                onClose={closeProvider}
                onPaid={(row) => {
                  setPayments((current) => addConfirmedPayment(current, row));
                  notify({
                    title: "Payment confirmed",
                    body: `${formatMoney(row.amount, currency)} by ${till.context.payment_gateway?.name ?? "the provider"}`,
                    tone: "success",
                  });
                }}
              />
            ) : null
          }
        />
        </div>
        {/* Phones: the total and the buttons that finish the sale stay pinned at the bottom of the
            panel while it is on screen. Wider screens show them in the normal flow, stacked. */}
        <div className="grid shrink-0 gap-3 till:sticky till:bottom-0 till:gap-2 till:bg-card max-md:sticky max-md:bottom-0 max-md:z-10 max-md:-mx-4 max-md:border-t max-md:bg-[inherit] max-md:px-4 max-md:pt-3 max-md:pb-[max(1rem,env(safe-area-inset-bottom))] squat:max-md:pt-2 squat:max-md:pb-2">
          <p className="flex items-baseline justify-between gap-3 rounded-xl bg-highlight/15 px-4 py-3 ring-1 ring-highlight/40 ring-inset squat:py-1 md:hidden">
            <span className="font-medium">Total</span>
            <span className="text-2xl font-semibold tracking-tight tabular-nums squat:text-xl">
              {formatMoney(totals.total, currency)}
            </span>
          </p>
          {lines.length > 0 && payment.problem && <FormError>{payment.problem}</FormError>}
          {canComplete && needsShift && (
            <p className="text-sm text-warning" data-testid="shift-needed">
              Cash needs an open shift.{" "}
              <button type="button" className="font-medium underline underline-offset-2" onClick={() => showShiftDialog("open")}>
                Open shift
              </button>
            </p>
          )}
          {overLimit && !payment.problem && (
            <p className="text-sm text-warning" data-testid="credit-limit-warning">
              This takes {customer.name} to {formatMoney(overLimit.after, currency)}, over their credit
              limit of {formatMoney(overLimit.limit, currency)}. You can still complete the sale.
            </p>
          )}
          <FormError>{error}</FormError>
          {/* Split, finish and hold on one line. */}
          <div className="flex gap-2">
            <Button
              type="button"
              size="lg"
              variant="outline"
              className="gap-1.5 px-3 text-sm till-short:h-10 squat:h-11"
              aria-label="Split payment"
              title="Split payment: add another way to pay"
              disabled={!canSplit(lines.length, totals.total)}
              onClick={() => setPayments(addPayment(payments, totals.total, currency))}
            >
              <Split aria-hidden="true" />
              Split
            </Button>
            <Button type="submit" size="lg" className="min-w-0 flex-1 px-3 leading-tight whitespace-normal till-short:h-10 till-short:text-sm squat:h-11" disabled={!canComplete}>
              {busy ? "Saving…" : discountOver ? "Ask a manager and complete" : "Complete sale"}
            </Button>
            <Button
              type="button"
              size="lg"
              variant="outline"
              className="px-3 text-sm till-short:h-10 squat:h-11"
              aria-label="Hold sale"
              disabled={lines.length === 0 || busy || hasConfirmedPayment(payments)}
              title={hasConfirmedPayment(payments) ? "A payment confirmed by the provider is on this sale: complete it." : "Hold sale"}
              onClick={hold}
            >
              Hold
            </Button>
          </div>
        </div>
      </form>
      )}

      {!receipt && !dialog && (lines.length > 0 || heldCount > 0) && (
        <div
          role="region"
          aria-label="Sale total"
          className="no-print fixed inset-x-0 bottom-0 z-30 animate-in border-t bg-card px-4 pt-2.5 pb-[max(0.625rem,env(safe-area-inset-bottom))] shadow-lift duration-200 fade-in-0 slide-in-from-bottom-4 md:hidden"
        >
          <div className="mx-auto flex max-w-xl items-center gap-3">
            {lines.length > 0 ? (
              <>
                <button type="button" onClick={() => openSale()} className="grid min-w-0 flex-1 cursor-pointer justify-items-start text-left">
                  <span className="text-xs text-muted-foreground">
                    Total, {lines.length} {lines.length === 1 ? "item" : "items"}
                  </span>
                  <span className="truncate text-xl leading-tight font-semibold tracking-tight tabular-nums"
                    data-testid="bar-total">
                    {formatMoney(totals.total, currency)}
                  </span>
                </button>
                <Button type="button" size="lg" onClick={() => openSale()}>
                  <ChevronUp aria-hidden="true" />
                  Pay
                </Button>
              </>
            ) : (
              <Button type="button" size="lg" variant="outline" className="w-full" onClick={() => openSale(true)}>
                Held sales ({heldCount})
              </Button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
