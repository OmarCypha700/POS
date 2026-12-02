"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { PAYMENT_METHODS, TENDER_METHODS } from "@/domain/sale";
import { CustomerPicker } from "@/features/customers/customer-picker";
import { GettingStarted } from "@/features/setup/getting-started";
import { useSync } from "@/features/sync/sync-provider";
import { activeCategories, findByBarcode, sellableItems } from "@/offline/catalogue";
import { creditLimitWarning, getCustomer } from "@/offline/customers/customers";

import {
  addItem,
  cartTotals,
  changeQuantity,
  formatQuantity,
  isOutOfStock,
  isValidQuantity,
  removeLine,
  setQuantity,
  stockWarning,
} from "./cart";
import { ChooseRegister } from "./choose-register";
import { PaymentPanel } from "./payment-panel";
import { initialPayments, paymentSummary } from "./payments";
import { Receipt } from "./receipt";

/** The till. Works fully offline from the local catalogue (doc 11 §5). */
export function Checkout() {
  const { till } = useSync();
  const router = useRouter();
  const sells = till.context?.permissions?.includes("sales.sale.create");

  useEffect(() => {
    // Members who do not sell land on the business screen instead.
    if (till.context && !sells) router.replace("/dashboard/");
  }, [till.context, sells, router]);

  if (till.loading) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (till.error) return <FormError>Could not load this device&apos;s details.</FormError>;
  if (!sells) return null;
  if (!till.context.register_id) return <ChooseRegister />;
  return (
    <div className="grid gap-4">
      <GettingStarted />
      <Till />
    </div>
  );
}

function Till() {
  const { repo, till, sell, status } = useSync();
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
  const searchRef = useRef(null);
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

  const totals = cartTotals(lines, "0", currency);
  const payment = paymentSummary(totals.total, payments, currency, { customer });
  const overLimit = customer && creditLimitWarning(customer, customer.owed, payment.credit);
  const allValid = lines.every((line) => isValidQuantity(line.quantity));
  const canComplete = lines.length > 0 && allValid && payment.canComplete && !busy;

  function add(item) {
    setCart((current) => addItem(current, item));
    setError("");
  }

  async function onSearchKey(event) {
    if (event.key !== "Enter") return;
    event.preventDefault();
    const scanned = await findByBarcode(repo, query, { branchId });
    if (scanned) add(scanned);
    else if (items.length === 1) add(items[0]);
    else return;
    setQuery("");
  }

  async function complete(event) {
    event.preventDefault();
    if (!canComplete) return;
    setBusy(true);
    setError("");
    try {
      const sale = await sell(lines, payments, customer?.id ?? null);
      setReceipt(sale);
      setCart([]);
      setPayments(initialPayments());
      setCustomer(null);
      setSalesMade((n) => n + 1);
    } catch (err) {
      setError(err.message || "The sale could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  function newSale() {
    setReceipt(null);
    setTimeout(() => searchRef.current?.focus(), 0);
  }

  if (receipt) return <Receipt sale={receipt} onNewSale={newSale} />;

  return (
    <div className="grid gap-4 md:grid-cols-[1fr_22rem]">
      <section aria-labelledby="products-heading" className="grid content-start gap-3">
        <h1 id="products-heading" className="sr-only">
          Products
        </h1>
        <Label htmlFor="product-search">Search or scan</Label>
        <Input
          id="product-search"
          ref={searchRef}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={onSearchKey}
          placeholder="Name, SKU or barcode — Enter adds it"
          autoComplete="off"
          autoFocus
        />
        {categories.length > 0 && (
          <div className="flex flex-wrap gap-1" role="group" aria-label="Categories">
            {[{ id: null, name: "All" }, ...categories].map((category) => (
              <Button
                key={category.id ?? "all"}
                type="button"
                size="sm"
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
        <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3" aria-label="Products">
          {items.map((item) => (
            <li key={item.variant_id}>
              <button
                type="button"
                onClick={() => add(item)}
                className="flex h-full w-full flex-col items-start rounded-md border p-3 text-left text-sm hover:bg-accent focus-visible:outline-2"
              >
                <span className="font-medium">{item.name}</span>
                <span>{formatMoney(item.price, currency)}</span>
                {item.track_stock && item.on_hand !== null && (
                  <span className="text-xs text-muted-foreground">
                    {isOutOfStock(item.on_hand) ? "Out of stock" : `${formatQuantity(item.on_hand)} in stock`}
                  </span>
                )}
              </button>
            </li>
          ))}
        </ul>
        {items.length === 0 && (
          <p className="text-sm text-muted-foreground">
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

      <form onSubmit={complete} aria-labelledby="cart-heading" className="grid content-start gap-3 rounded-md border p-3">
        <h2 id="cart-heading" className="font-semibold">
          Current sale
        </h2>
        {lines.length === 0 && <p className="text-sm text-muted-foreground">Tap a product to add it.</p>}
        <ul className="grid gap-2">
          {lines.map((line, i) => {
            const warning = stockWarning(line);
            const id = `qty-${line.item.variant_id}`;
            return (
              <li key={line.item.variant_id} className="grid gap-1 border-b pb-2 text-sm">
                <div className="flex justify-between gap-2">
                  <span className="font-medium">{line.item.name}</span>
                  <span>{formatMoney(totals.line_totals[i], currency)}</span>
                </div>
                <div className="flex items-center gap-1">
                  <Button type="button" size="sm" variant="outline" aria-label={`One less ${line.item.name}`}
                    onClick={() => setCart((c) => changeQuantity(c, line.item.variant_id, -1))}>
                    −
                  </Button>
                  <label htmlFor={id} className="sr-only">Quantity of {line.item.name}</label>
                  <Input
                    id={id}
                    className="h-8 w-20 text-center"
                    inputMode="decimal"
                    value={line.quantity}
                    aria-invalid={!isValidQuantity(line.quantity)}
                    onChange={(e) => setCart((c) => setQuantity(c, line.item.variant_id, e.target.value))}
                  />
                  <Button type="button" size="sm" variant="outline" aria-label={`One more ${line.item.name}`}
                    onClick={() => setCart((c) => changeQuantity(c, line.item.variant_id, 1))}>
                    +
                  </Button>
                  <span className="ml-1 text-muted-foreground">× {formatMoney(line.item.price, currency)}</span>
                  <Button type="button" size="sm" variant="ghost" className="ml-auto"
                    onClick={() => setCart((c) => removeLine(c, line.item.variant_id))}>
                    Remove
                  </Button>
                </div>
                {warning && <p className="text-xs text-amber-700 dark:text-amber-400">{warning}</p>}
              </li>
            );
          })}
        </ul>

        <p className="flex justify-between text-lg font-semibold">
          <span>Total</span>
          <span data-testid="cart-total">{formatMoney(totals.total, currency)}</span>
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
        />
        {lines.length > 0 && payment.problem && <FormError>{payment.problem}</FormError>}
        {overLimit && !payment.problem && (
          <p className="text-sm text-amber-700 dark:text-amber-400" data-testid="credit-limit-warning">
            This takes {customer.name} to {formatMoney(overLimit.after, currency)}, over their credit
            limit of {formatMoney(overLimit.limit, currency)}. You can still complete the sale.
          </p>
        )}
        <FormError>{error}</FormError>
        <Button type="submit" size="lg" disabled={!canComplete}>
          {busy ? "Saving…" : "Complete sale"}
        </Button>
      </form>
    </div>
  );
}
