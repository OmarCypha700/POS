"use client";

import { ChevronUp, Minus, Plus, Search, ShoppingBag, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { v7 as uuidv7 } from "uuid";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { PAYMENT_METHODS, TENDER_METHODS } from "@/domain/sale";
import { ApprovalPrompt } from "@/features/approvals/approval-prompt";
import { CustomerPicker } from "@/features/customers/customer-picker";
import { GettingStarted } from "@/features/setup/getting-started";
import { OpenDrawer, ShiftBar } from "@/features/shifts/shift-bar";
import { useSync } from "@/features/sync/sync-provider";
import { activeCategories, findByBarcode, sellableItems } from "@/offline/catalogue";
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
  isOutOfStock,
  isValidQuantity,
  removeLine,
  setLineDiscount,
  setQuantity,
  stockWarning,
} from "./cart";
import { ChooseRegister } from "./choose-register";
import { DiscountEditor } from "./discount-editor";
import { HeldSales, useHeldCount } from "./held-sales";
import { PaymentPanel } from "./payment-panel";
import { ProviderPayment } from "./provider-payment";
import { gatewayAvailable } from "./provider-payment-logic";
import { addConfirmedPayment, hasConfirmedPayment, initialPayments, paymentSummary } from "./payments";
import { Receipt } from "./receipt";
import { useBarcodeScanner } from "./scanner";

/** Soft tints for product tiles, picked by name so a product keeps its colour. */
const TILE_TINTS = [
  "bg-primary/12 text-primary",
  "bg-highlight/22 text-highlight-foreground dark:text-highlight",
  "bg-chart-3/12 text-chart-3",
  "bg-chart-4/14 text-chart-4",
  "bg-chart-5/12 text-chart-5",
];

function tileTint(name = "") {
  let hash = 0;
  for (const ch of name) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  return TILE_TINTS[hash % TILE_TINTS.length];
}

function initials(name = "") {
  const words = name
    .replace(/[^\p{L}\p{N}\s]/gu, "")
    .split(/\s+/)
    .filter(Boolean);
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase() || "?";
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

  if (till.loading) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (till.error) return <FormError>Could not load this device&apos;s details.</FormError>;
  if (!sells) return null;
  if (!till.context.register_id) return <ChooseRegister />;
  return (
    <div className="grid gap-4">
      <GettingStarted />
      <ShiftBar />
      <OpenDrawer />
      <Till />
    </div>
  );
}

function Till() {
  const { repo, till, sell, status, online } = useSync();
  const { currency, branch_id: branchId } = till.context;
  const canAddProducts = till.context.permissions?.includes("catalogue.product.create");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState([]);
  const [categories, setCategories] = useState([]);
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
  const [panelInView, setPanelInView] = useState(true);
  const [touched, setTouched] = useState(null);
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
  const stockById = useMemo(() => new Map(items.map((i) => [i.variant_id, i.on_hand])), [items]);
  const lines = cart.map((line) =>
    stockById.has(line.item.variant_id)
      ? { ...line, item: { ...line.item, on_hand: stockById.get(line.item.variant_id) } }
      : line,
  );

  const totals = cartTotals(lines, "0", currency, saleDiscount);
  const discountOver = discountOverLimit(totals, discountLimit);
  const payment = paymentSummary(totals.total, payments, currency, { customer });
  const overLimit = customer && creditLimitWarning(customer, customer.owed, payment.credit);
  const allValid = lines.every((line) => isValidQuantity(line.quantity));
  const canComplete =
    lines.length > 0 && allValid && payment.canComplete && !totals.discount_error && !busy;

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

  // A scanner works wherever the focus is on the till (step 4.8), not only in the search box.
  useBarcodeScanner(
    async (code) => {
      const scanned = await findByBarcode(repo, code, { branchId });
      if (!scanned) {
        setNotice(`No product has the barcode ${code}.`);
        return;
      }
      if (receipt) setReceipt(null); // scanning after a sale starts the next one
      add(scanned);
      setNotice("");
    },
    { enabled: !approvalAsk },
  );

  async function onSearchKey(event) {
    if (event.key !== "Enter") return;
    event.preventDefault();
    const scanned = await findByBarcode(repo, query, { branchId });
    if (scanned) add(scanned);
    else if (items.length === 1) add(items[0]);
    else return;
    setQuery("");
  }

  function resetSale() {
    setCart([]);
    setPayments(initialPayments());
    setCustomer(null);
    setSaleDiscount(null);
    setEditing(null);
  }

  async function finish(approvals, saleId) {
    setBusy(true);
    setError("");
    try {
      const sale = await sell(lines, payments, customer?.id ?? null, { saleDiscount, approvals, saleId });
      setReceipt(sale);
      resetSale();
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
    setTimeout(() => searchRef.current?.focus(), 0);
  }

  useEffect(() => {
    const form = formRef.current;
    if (!form || typeof IntersectionObserver === "undefined") return undefined;
    const observer = new IntersectionObserver(([entry]) => setPanelInView(entry.isIntersecting));
    observer.observe(form);
    return () => observer.disconnect();
  }, [receipt]);

  function goToPayment() {
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    formRef.current?.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "start" });
  }

  if (receipt) return <Receipt sale={receipt} onNewSale={newSale} />;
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

  return (
    <div className={`grid gap-5 md:grid-cols-[1fr_22rem] xl:grid-cols-[1fr_24rem] ${lines.length > 0 ? "pb-24 md:pb-0" : ""}`}>
      {approval}
      <section aria-labelledby="products-heading" className="grid content-start gap-3">
        <h1 id="products-heading" className="sr-only">
          Products
        </h1>
        <Label htmlFor="product-search" className="sr-only">Search or scan</Label>
        <div className="relative">
          <Search aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3.5 size-5 -translate-y-1/2 text-muted-foreground" />
          <Input
            id="product-search"
            ref={searchRef}
            className="h-12 rounded-xl pl-11 text-base md:text-base"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={onSearchKey}
            placeholder="Search or scan: name, SKU or barcode"
            autoComplete="off"
            autoFocus
          />
        </div>
        {categories.length > 0 && (
          <div className="-mx-1 flex gap-1.5 overflow-x-auto px-1 pb-1 [scrollbar-width:none]" role="group" aria-label="Categories">
            {[{ id: null, name: "All" }, ...categories].map((category) => (
              <Button
                key={category.id ?? "all"}
                type="button"
                size="sm"
                className="h-9 rounded-full px-4"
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
        <ul className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 xl:grid-cols-4" aria-label="Products">
          {items.map((item) => (
            <li key={item.variant_id}>
              <button
                type="button"
                onClick={() => add(item)}
                className="group flex h-full w-full flex-col items-start gap-3 rounded-2xl border bg-card p-3 text-left text-sm shadow-card transition-[border-color,box-shadow,transform] duration-150 hover:-translate-y-px hover:border-primary/35 hover:shadow-lift active:translate-y-0 active:scale-[0.98]"
              >
                <span aria-hidden="true" className={`grid size-10 place-items-center rounded-xl font-heading text-base font-semibold ${tileTint(item.name)}`}>
                  {initials(item.name)}
                </span>
                <span className="line-clamp-2 leading-snug font-medium">{item.name}</span>
                <span className="mt-auto flex w-full items-end justify-between gap-2">
                  <span className="text-base font-semibold tabular-nums">{formatMoney(item.price, currency)}</span>
                  {item.track_stock && item.on_hand !== null && (
                    <span className={`text-xs ${isOutOfStock(item.on_hand) ? "font-medium text-destructive" : "text-muted-foreground"}`}>
                      {isOutOfStock(item.on_hand) ? "Out of stock" : `${formatQuantity(item.on_hand)} left`}
                    </span>
                  )}
                </span>
              </button>
            </li>
          ))}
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

      <form ref={formRef} onSubmit={complete} aria-labelledby="cart-heading" className="flex scroll-mt-20 flex-col gap-3 self-start rounded-2xl border bg-card p-4 shadow-card max-md:overflow-clip md:sticky md:top-20">
        <div className="flex items-center justify-between gap-2">
          <h2 id="cart-heading" className="flex items-baseline gap-2 text-lg font-semibold">
            Current sale{" "}
            {lines.length > 0 && (
              <span className="font-sans text-sm font-normal text-muted-foreground" data-testid="cart-count">
                {lines.length} {lines.length === 1 ? "item" : "items"}
              </span>
            )}
          </h2>
          <Button type="button" size="sm" variant="outline" onClick={() => setShowHeld((v) => !v)}
            aria-expanded={showHeld}>
            Held sales{heldCount > 0 ? ` (${heldCount})` : ""}
          </Button>
        </div>
        {showHeld && (
          <HeldSales version={heldVersion} cartEmpty={lines.length === 0} excludeId={resumedId}
            onContinue={continueHeld} onClose={() => setShowHeld(false)} />
        )}
        {notice && <p role="status" className="text-sm text-warning">{notice}</p>}
        {lines.length === 0 && (
          <div className="grid place-items-center gap-2 rounded-xl bg-muted/60 px-4 py-8 text-center text-sm text-muted-foreground">
            <ShoppingBag aria-hidden="true" className="size-7 text-primary/60" />
            Tap a product to add it.
          </div>
        )}
        <ul
          ref={linesRef}
          aria-label="Items in this sale"
          tabIndex={lines.length > 4 ? 0 : undefined}
          className="relative -mx-1 grid max-h-[18.5rem] shrink-0 content-start gap-2 overflow-y-auto overscroll-contain px-1 [scrollbar-width:thin]"
        >
          {lines.map((line, i) => {
            const warning = stockWarning(line);
            const id = `qty-${line.item.variant_id}`;
            return (
              <li key={line.item.variant_id} data-line={line.item.variant_id} className="grid gap-1.5 border-b pb-3 text-sm last:border-b-0 last:pb-1">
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
                    className="h-8 w-16 text-center tabular-nums"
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
              </li>
            );
          })}
        </ul>

        {lines.length > 0 && (
          <div className="grid gap-1 text-sm">
            {totals.discount_total !== totals.subtotal && Number(totals.discount_total) > 0 && (
              <p className="flex justify-between text-muted-foreground">
                <span>Before discounts</span>
                <span>{formatMoney(totals.subtotal, currency)}</span>
              </p>
            )}
            <div className="flex items-center justify-between gap-2">
              <Button type="button" size="sm" variant="ghost" className="-ml-2"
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
        <p className="hidden md:flex items-baseline justify-between gap-3 rounded-xl bg-highlight/15 px-4 py-3 ring-1 ring-highlight/40 ring-inset">
          <span className="font-medium">Total</span>
          <span data-testid="cart-total" className="text-3xl font-semibold tracking-tight tabular-nums">
            {formatMoney(totals.total, currency)}
          </span>
        </p>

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
        />
        {gatewayAvailable(till.context, online) && lines.length > 0 && Number(payment.due) > 0 && (
          <ProviderPayment
            key={salesMade}
            gateway={till.context.payment_gateway}
            currency={currency}
            registerId={till.context.register_id}
            due={payment.due}
            online={online}
            disabled={busy}
            onPaid={(row) => setPayments((current) => addConfirmedPayment(current, row))}
          />
        )}
        {/* Phones: the total and the buttons that finish the sale stay pinned at the bottom of the
            panel while it is on screen. Wider screens show them in the normal flow, stacked. */}
        <div className="grid gap-3 max-md:sticky max-md:bottom-0 max-md:z-10 max-md:-mx-4 max-md:-mb-4 max-md:border-t max-md:bg-[inherit] max-md:px-4 max-md:pt-3 max-md:pb-4">
          <p className="flex items-baseline justify-between gap-3 rounded-xl bg-highlight/15 px-4 py-3 ring-1 ring-highlight/40 ring-inset md:hidden">
            <span className="font-medium">Total</span>
            <span className="text-3xl font-semibold tracking-tight tabular-nums">
              {formatMoney(totals.total, currency)}
            </span>
          </p>
          {lines.length > 0 && payment.problem && <FormError>{payment.problem}</FormError>}
          {overLimit && !payment.problem && (
            <p className="text-sm text-warning" data-testid="credit-limit-warning">
              This takes {customer.name} to {formatMoney(overLimit.after, currency)}, over their credit
              limit of {formatMoney(overLimit.limit, currency)}. You can still complete the sale.
            </p>
          )}
          <FormError>{error}</FormError>
          <div className="flex gap-2 md:grid md:gap-3">
            <Button type="submit" size="lg" className="flex-1" disabled={!canComplete}>
              {busy ? "Saving…" : discountOver ? "Ask a manager and complete" : "Complete sale"}
            </Button>
            <Button
              type="button"
              size="lg"
              variant="outline"
              className="md:h-10 md:rounded-lg md:text-sm"
              disabled={lines.length === 0 || busy || hasConfirmedPayment(payments)}
              title={hasConfirmedPayment(payments) ? "A payment confirmed by the provider is on this sale: complete it." : undefined}
              onClick={hold}
            >
              Hold sale
            </Button>
          </div>
        </div>
      </form>

      {lines.length > 0 && !panelInView && (
        <div
          role="region"
          aria-label="Sale total"
          className="no-print fixed inset-x-0 bottom-0 z-40 animate-in border-t bg-card px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] shadow-lift duration-200 fade-in-0 slide-in-from-bottom-4 md:hidden"
        >
          <div className="mx-auto flex max-w-xl items-center gap-3">
            <div className="grid min-w-0 flex-1">
              <span className="text-xs text-muted-foreground">
                Total, {lines.length} {lines.length === 1 ? "item" : "items"}
              </span>
              <span className="truncate text-2xl leading-tight font-semibold tracking-tight tabular-nums"
                data-testid="bar-total">
                {formatMoney(totals.total, currency)}
              </span>
            </div>
            <Button type="button" size="lg" onClick={goToPayment}>
              <ChevronUp aria-hidden="true" />
              Pay
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
