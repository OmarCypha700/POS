"use client";

import { useCallback, useEffect, useState } from "react";

import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { formatAmount, formatMoney } from "@/domain/money";
import { AuditTrailLink } from "@/features/audit/audit-log";
import { formatQuantity } from "@/features/checkout/cart";
import { StaleLabelsNotice } from "@/features/labels/stale-labels-notice";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import { Categories } from "./categories";
import { CategorySelect } from "./category-select";
import { QuickAddProduct } from "./quick-add";
import { hasSizes, needsDefaultName, parseCodes, variantLabel } from "./variant-logic";

/**
 * Products, prices and stock counts for managers. Changes are made on the server (online
 * only, doc 11 §2); tills receive them on their next sync.
 */
export function Products() {
  const { till, online, syncNow } = useSync();
  const permissions = till.context?.permissions ?? [];
  const can = (code) => permissions.includes(code);
  const [branches, setBranches] = useState([]);
  // The person's choice, else this till's branch, else the first branch. Derived rather than
  // stored, because the till's details load after the first render.
  const [chosenBranch, setChosenBranch] = useState(null);
  const branchId = chosenBranch ?? till.context?.branch_id ?? branches[0]?.id ?? "";
  const branchName = branches.find((b) => b.id === branchId)?.name ?? "this branch";
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [categories, setCategories] = useState([]);
  const [state, setState] = useState({ loading: true });
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => {
    setVersion((v) => v + 1);
    syncNow(); // bring this device's local copy up to date too
  }, [syncNow]);

  useEffect(() => {
    let cancelled = false;
    api.get("/api/v1/branches?page_size=200").then(
      (page) => !cancelled && setBranches(page.results),
      () => {},
    );
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    api.get("/api/v1/categories?page_size=200").then(
      (page) => !cancelled && setCategories(page.results),
      () => {},
    );
    return () => {
      cancelled = true;
    };
  }, [version, online]);

  useEffect(() => {
    let cancelled = false;
    const term = encodeURIComponent(search.trim());
    const category = categoryFilter ? `&category=${categoryFilter}` : "";
    const stockUrl = branchId ? `/api/v1/stock-levels?branch=${branchId}&page_size=200` : null;
    const timer = setTimeout(() => {
      Promise.all([
        api.get(`/api/v1/products?page_size=200${term ? `&search=${term}` : ""}${category}`),
        stockUrl ? api.get(stockUrl) : Promise.resolve({ results: [] }),
      ]).then(
        ([products, stock]) => {
          if (cancelled) return;
          const onHand = new Map(stock.results.map((s) => [s.variant, s.on_hand]));
          setState({ loading: false, products: products.results, onHand });
        },
        (error) => !cancelled && setState({ loading: false, error: errorMessage(error) }),
      );
    }, 200);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [search, categoryFilter, branchId, version, online]);
  const categoryNames = new Map(categories.map((c) => [c.id, c.name]));

  if (!online) {
    return (
      <p className="rounded-xl border border-dashed border-input bg-card/60 px-4 py-10 text-center text-sm text-muted-foreground">
        Managing products needs an internet connection. Selling keeps working offline.
      </p>
    );
  }

  return (
    <section className="grid gap-4">
      <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Products and stock</h1>
      {/* Step 7.2: after a price edit, labels that now show an old price (doc 22 §5.3). */}
      <StaleLabelsNotice check={version} />
      {can("catalogue.product.create") && (
        <QuickAddProduct
          categories={categories}
          canCost={can("catalogue.cost.view")}
          canStock={can("inventory.stock.adjust") && Boolean(branchId)}
          canEditCategories={can("catalogue.product.edit")}
          branchId={branchId}
          branchName={branchName}
          onCreated={reload}
        />
      )}
      {can("catalogue.product.edit") && <Categories categories={categories} onChanged={reload} />}
      <div className="flex flex-wrap items-end gap-3">
        <div className="grid flex-1 gap-1.5">
          <Label htmlFor="product-filter">Find a product</Label>
          <input
            id="product-filter"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Name, SKU or barcode"
            className="h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs"
          />
        </div>
        {categories.length > 0 && (
          <div className="grid gap-1.5">
            <Label htmlFor="category-filter">Category</Label>
            <select
              id="category-filter"
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs"
            >
              <option value="">All</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                  {c.is_active ? "" : " (archived)"}
                </option>
              ))}
              <option value="none">No category</option>
            </select>
          </div>
        )}
        <div className="grid gap-1.5">
          <Label htmlFor="stock-branch">Stock at</Label>
          <select
            id="stock-branch"
            value={branchId}
            onChange={(e) => setChosenBranch(e.target.value)}
            className="h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs"
          >
            {branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
        </div>
      </div>
      {state.loading && <p className="text-sm text-muted-foreground">Loading…</p>}
      {state.error && <FormError>{state.error}</FormError>}
      {state.products && (
        <ul className="divide-y overflow-hidden rounded-xl border bg-card shadow-card" aria-label="Products">
          {state.products.map((product) => (
            <ProductRow
              key={product.id}
              product={product}
              onHand={(variantId) => state.onHand.get(variantId) ?? null}
              categoryName={categoryNames.get(product.category) ?? null}
              categories={categories}
              branchId={branchId}
              can={can}
              onChanged={reload}
            />
          ))}
          {state.products.length === 0 && (
            <li className="px-3 py-6 text-center text-sm text-muted-foreground">No products found.</li>
          )}
        </ul>
      )}
    </section>
  );
}

function useSubmit(action, onDone) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form));
    setBusy(true);
    setError("");
    try {
      await action(values);
      form.reset();
      onDone();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }
  return { submit, error, busy };
}

const blankToNull = (v) => (v === undefined || String(v).trim() === "" ? null : String(v).trim());

function ProductRow({ product, onHand, categoryName, categories, branchId, can, onChanged }) {
  // null | "edit" | "count" | "add-size" | "edit:<variant id>" | "count:<variant id>"
  const [mode, setMode] = useState(null);
  const toggle = (next) => setMode(mode === next ? null : next);
  const done = () => {
    setMode(null);
    onChanged();
  };
  const sized = hasSizes(product);
  const canEdit = can("catalogue.product.edit");
  const canCount = can("inventory.stock.adjust") && product.track_stock && Boolean(branchId);
  const stockText = (variantId) => {
    const value = onHand(variantId);
    return `Stock: ${value === null ? "not counted" : formatQuantity(value)}`;
  };
  const sizeId = mode?.includes(":") ? mode.split(":")[1] : null;
  const size = sizeId ? product.variants.find((v) => v.id === sizeId) : null;
  return (
    <li className="grid gap-2 px-3 py-2 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="font-medium">{product.name}</span>
        {!product.is_active && <span className="text-xs text-muted-foreground">(not for sale)</span>}
        {categoryName && <span className="rounded bg-muted px-1.5 text-xs">{categoryName}</span>}
        {sized ? (
          <span className="text-muted-foreground">{product.variants.length} sizes</span>
        ) : (
          <>
            {product.sku && <span className="font-mono text-xs text-muted-foreground">{product.sku}</span>}
            <span>{formatMoney(product.price, product.currency)}</span>
            {product.cost_price && (
              <span className="text-xs text-muted-foreground">cost {formatMoney(product.cost_price, product.currency)}</span>
            )}
            <span className="text-muted-foreground">
              {product.track_stock ? stockText(product.variant_id) : "No stock tracking"}
            </span>
          </>
        )}
        {sized && !product.track_stock && <span className="text-muted-foreground">No stock tracking</span>}
        <span className="ml-auto flex flex-wrap gap-1">
          {canEdit && (
            <Button size="sm" variant="outline" onClick={() => toggle("edit")}>
              Edit
            </Button>
          )}
          {canEdit && (
            <Button size="sm" variant="outline" onClick={() => toggle("add-size")}>
              Add a size
            </Button>
          )}
          {canCount && !sized && (
            <Button size="sm" variant="outline" onClick={() => toggle("count")}>
              Count stock
            </Button>
          )}
          <AuditTrailLink
            targetType={["product", "variant"]}
            targetId={[product.id, product.variant_id, ...(product.variants ?? []).map((v) => v.id)]}
            label={product.name}
          />
        </span>
      </div>
      {sized && (
        <ul className="grid gap-1 border-l-2 pl-3" aria-label={`Sizes of ${product.name}`}>
          {product.variants.map((v) => (
            <li key={v.id} className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="font-medium">{v.name}</span>
              {!v.is_active && <span className="text-xs text-muted-foreground">(not for sale)</span>}
              {v.sku && <span className="font-mono text-xs text-muted-foreground">{v.sku}</span>}
              <span>{formatMoney(v.price, v.currency)}</span>
              {v.cost_price && (
                <span className="text-xs text-muted-foreground">cost {formatMoney(v.cost_price, v.currency)}</span>
              )}
              {product.track_stock && <span className="text-muted-foreground">{stockText(v.id)}</span>}
              <span className="ml-auto flex gap-1">
                {canEdit && (
                  <Button size="sm" variant="ghost" onClick={() => toggle(`edit:${v.id}`)}
                    aria-label={`Edit ${variantLabel(product, v)}`}>
                    Edit
                  </Button>
                )}
                {canCount && (
                  <Button size="sm" variant="ghost" onClick={() => toggle(`count:${v.id}`)}
                    aria-label={`Count stock of ${variantLabel(product, v)}`}>
                    Count stock
                  </Button>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
      {mode === "edit" && (
        <EditProduct product={product} categories={categories} canCost={can("catalogue.cost.view")} onDone={done} />
      )}
      {mode === "add-size" && <AddSize product={product} canCost={can("catalogue.cost.view")} onDone={done} />}
      {mode?.startsWith("edit:") && size && (
        <EditSize product={product} variant={size} canCost={can("catalogue.cost.view")} onDone={done} />
      )}
      {mode === "count" && (
        <CountStock variantId={product.variant_id} label={product.name} branchId={branchId}
          onHand={onHand(product.variant_id)} onDone={done} />
      )}
      {mode?.startsWith("count:") && size && (
        <CountStock variantId={size.id} label={variantLabel(product, size)} branchId={branchId}
          onHand={onHand(size.id)} onDone={done} />
      )}
    </li>
  );
}

function EditProduct({ product, categories, canCost, onDone }) {
  const [categoryId, setCategoryId] = useState(product.category);
  const sized = hasSizes(product);
  const { submit, error, busy } = useSubmit(async (values) => {
    await api.patch(`/api/v1/products/${product.id}`, {
      name: values.name,
      category: categoryId,
      is_active: values.is_active === "on",
      // With sizes, price, SKU, barcodes and cost belong to each size.
      ...(sized
        ? {}
        : {
            price: values.price,
            sku: blankToNull(values.sku),
            barcodes: parseCodes(values.barcodes),
            ...(canCost ? { cost_price: blankToNull(values.cost_price) } : {}),
          }),
    });
  }, onDone);
  const p = product.id;
  return (
    <form onSubmit={submit} className="grid gap-3 rounded-md bg-muted/40 p-3 sm:grid-cols-2">
      <FormField id={`name-${p}`} name="name" label="Name" defaultValue={product.name} required />
      {!sized && (
        <FormField id={`price-${p}`} name="price" label="Selling price" inputMode="decimal"
          defaultValue={formatAmount(product.price, product.currency)} required />
      )}
      <CategorySelect id={`category-${p}`} value={categoryId} onChange={setCategoryId} categories={categories} />
      {!sized && (
        <>
          <FormField id={`sku-${p}`} name="sku" label="SKU" defaultValue={product.sku ?? ""} />
          <FormField id={`codes-${p}`} name="barcodes" label="Barcodes" defaultValue={product.barcodes.join(", ")} />
          {canCost && (
            <FormField id={`cost-${p}`} name="cost_price" label="Cost price" inputMode="decimal"
              defaultValue={product.cost_price ? formatAmount(product.cost_price, product.currency) : ""} />
          )}
        </>
      )}
      <label className="flex items-center gap-2 self-end text-sm">
        <input type="checkbox" name="is_active" defaultChecked={product.is_active} /> For sale
      </label>
      {sized && (
        <p className="text-xs text-muted-foreground sm:col-span-2">
          Prices, SKUs, barcodes and costs are set on each size.
        </p>
      )}
      <div className="sm:col-span-2">
        <FormError>{error}</FormError>
      </div>
      <Button type="submit" size="sm" disabled={busy} className="sm:justify-self-start">
        {busy ? "Saving…" : "Save changes"}
      </Button>
    </form>
  );
}

/** Another size or option, with its own price, SKU, barcodes, cost and stock (step 4.8). */
function AddSize({ product, canCost, onDone }) {
  const nameFirst = needsDefaultName(product);
  const { submit, error, busy } = useSubmit(async (values) => {
    await api.post(`/api/v1/products/${product.id}/variants`, {
      name: values.name,
      price: values.price,
      sku: blankToNull(values.sku),
      barcodes: parseCodes(values.barcodes),
      ...(nameFirst ? { default_name: values.default_name } : {}),
      ...(canCost ? { cost_price: blankToNull(values.cost_price) } : {}),
    });
  }, onDone);
  const p = product.id;
  return (
    <form onSubmit={submit} className="grid gap-3 rounded-md bg-muted/40 p-3 sm:grid-cols-2" aria-label={`Add a size of ${product.name}`}>
      {nameFirst && (
        <FormField id={`first-${p}`} name="default_name" label={`Size ${product.name} is sold in now`}
          placeholder="e.g. 330ml" hint={`Its price, stock and barcodes stay as they are (${formatMoney(product.price, product.currency)}).`}
          required />
      )}
      <FormField id={`size-${p}`} name="name" label="New size or option" placeholder="e.g. 500ml" required />
      <FormField id={`size-price-${p}`} name="price" label="Selling price" inputMode="decimal" required />
      <FormField id={`size-sku-${p}`} name="sku" label="SKU (optional)" />
      <FormField id={`size-codes-${p}`} name="barcodes" label="Barcodes (optional)" hint="Separate several with commas" />
      {canCost && <FormField id={`size-cost-${p}`} name="cost_price" label="Cost price (optional)" inputMode="decimal" />}
      <div className="sm:col-span-2">
        <FormError>{error}</FormError>
      </div>
      <Button type="submit" size="sm" disabled={busy} className="sm:justify-self-start">
        {busy ? "Adding…" : "Add size"}
      </Button>
    </form>
  );
}

function EditSize({ product, variant, canCost, onDone }) {
  const { submit, error, busy } = useSubmit(async (values) => {
    await api.patch(`/api/v1/products/${product.id}/variants/${variant.id}`, {
      name: values.name,
      price: values.price,
      sku: blankToNull(values.sku),
      barcodes: parseCodes(values.barcodes),
      ...(variant.is_default ? {} : { is_active: values.is_active === "on" }),
      ...(canCost ? { cost_price: blankToNull(values.cost_price) } : {}),
    });
  }, onDone);
  const v = variant.id;
  return (
    <form onSubmit={submit} className="grid gap-3 rounded-md bg-muted/40 p-3 sm:grid-cols-2"
      aria-label={`Edit ${variantLabel(product, variant)}`}>
      <FormField id={`vname-${v}`} name="name" label="Size or option" defaultValue={variant.name} required />
      <FormField id={`vprice-${v}`} name="price" label="Selling price" inputMode="decimal"
        defaultValue={formatAmount(variant.price, variant.currency)} required />
      <FormField id={`vsku-${v}`} name="sku" label="SKU" defaultValue={variant.sku ?? ""} />
      <FormField id={`vcodes-${v}`} name="barcodes" label="Barcodes" defaultValue={variant.barcodes.join(", ")} />
      {canCost && (
        <FormField id={`vcost-${v}`} name="cost_price" label="Cost price" inputMode="decimal"
          defaultValue={variant.cost_price ? formatAmount(variant.cost_price, variant.currency) : ""} />
      )}
      {variant.is_default ? (
        <p className="self-end text-xs text-muted-foreground">
          The first size is for sale while the product is.
        </p>
      ) : (
        <label className="flex items-center gap-2 self-end text-sm">
          <input type="checkbox" name="is_active" defaultChecked={variant.is_active} /> For sale
        </label>
      )}
      <div className="sm:col-span-2">
        <FormError>{error}</FormError>
      </div>
      <Button type="submit" size="sm" disabled={busy} className="sm:justify-self-start">
        {busy ? "Saving…" : "Save changes"}
      </Button>
    </form>
  );
}

/** Why stock was adjusted (step 4.6). The server refuses a reason that goes the wrong way. */
export const ADJUST_REASONS = [
  { value: "adjustment", label: "Recount" },
  { value: "damaged", label: "Damaged" },
  { value: "expired", label: "Expired" },
  { value: "theft", label: "Theft or loss" },
  { value: "found", label: "Found" },
  { value: "correction", label: "Correction of a mistake" },
];

function CountStock({ variantId, label, branchId, onHand, onDone }) {
  const { submit, error, busy } = useSubmit(async (values) => {
    await api.post("/api/v1/stock-adjustments", {
      variant: variantId,
      branch: branchId,
      counted_quantity: values.counted,
      reason: values.reason || "adjustment",
      note: values.note || "",
    });
  }, onDone);
  const p = variantId;
  return (
    <form onSubmit={submit} aria-label={`Count stock of ${label}`}
      className="grid gap-3 rounded-md bg-muted/40 p-3 sm:grid-cols-[10rem_10rem_1fr_auto] sm:items-end">
      <FormField id={`count-${p}`} name="counted" label="Counted quantity" inputMode="decimal"
        hint={onHand === null ? "First count becomes opening stock" : `Recorded: ${formatQuantity(onHand)}`} required />
      <div className="grid gap-1.5">
        <Label htmlFor={`reason-${p}`}>Reason</Label>
        <select id={`reason-${p}`} name="reason" defaultValue="adjustment"
          className="h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs">
          {ADJUST_REASONS.map((r) => (
            <option key={r.value} value={r.value}>
              {r.label}
            </option>
          ))}
        </select>
      </div>
      <FormField id={`note-${p}`} name="note" label="Note (optional)" placeholder="e.g. water damage in the store room" />
      <Button type="submit" size="sm" disabled={busy}>
        {busy ? "Saving…" : "Save count"}
      </Button>
      <div className="sm:col-span-4">
        <FormError>{error}</FormError>
      </div>
    </form>
  );
}
