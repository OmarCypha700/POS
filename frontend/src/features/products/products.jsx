"use client";

import { useCallback, useEffect, useState } from "react";

import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { formatAmount, formatMoney } from "@/domain/money";
import { formatQuantity } from "@/features/checkout/cart";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import { Categories } from "./categories";
import { CategorySelect } from "./category-select";
import { QuickAddProduct } from "./quick-add";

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
      <p className="rounded-md border px-3 py-6 text-center text-sm text-muted-foreground">
        Managing products needs an internet connection. Selling keeps working offline.
      </p>
    );
  }

  return (
    <section className="grid gap-4">
      <h1 className="text-2xl font-semibold">Products and stock</h1>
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
            className="h-9 rounded-md border bg-transparent px-3 text-sm"
          />
        </div>
        {categories.length > 0 && (
          <div className="grid gap-1.5">
            <Label htmlFor="category-filter">Category</Label>
            <select
              id="category-filter"
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="h-9 rounded-md border bg-transparent px-3 text-sm"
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
            className="h-9 rounded-md border bg-transparent px-3 text-sm"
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
        <ul className="divide-y rounded-md border" aria-label="Products">
          {state.products.map((product) => (
            <ProductRow
              key={product.id}
              product={product}
              onHand={state.onHand.get(product.variant_id) ?? null}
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
const codes = (v) => (blankToNull(v) ? String(v).split(",").map((c) => c.trim()).filter(Boolean) : []);

function ProductRow({ product, onHand, categoryName, categories, branchId, can, onChanged }) {
  const [mode, setMode] = useState(null); // null | "edit" | "count"
  const done = () => {
    setMode(null);
    onChanged();
  };
  return (
    <li className="grid gap-2 px-3 py-2 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="font-medium">{product.name}</span>
        {!product.is_active && <span className="text-xs text-muted-foreground">(not for sale)</span>}
        {categoryName && <span className="rounded bg-muted px-1.5 text-xs">{categoryName}</span>}
        {product.sku && <span className="font-mono text-xs text-muted-foreground">{product.sku}</span>}
        <span>{formatMoney(product.price, product.currency)}</span>
        {product.cost_price && (
          <span className="text-xs text-muted-foreground">cost {formatMoney(product.cost_price, product.currency)}</span>
        )}
        <span className="text-muted-foreground">
          {product.track_stock ? `Stock: ${onHand === null ? "not counted" : formatQuantity(onHand)}` : "No stock tracking"}
        </span>
        <span className="ml-auto flex gap-1">
          {can("catalogue.product.edit") && (
            <Button size="sm" variant="outline" onClick={() => setMode(mode === "edit" ? null : "edit")}>
              Edit
            </Button>
          )}
          {can("inventory.stock.adjust") && product.track_stock && branchId && (
            <Button size="sm" variant="outline" onClick={() => setMode(mode === "count" ? null : "count")}>
              Count stock
            </Button>
          )}
        </span>
      </div>
      {mode === "edit" && (
        <EditProduct product={product} categories={categories} canCost={can("catalogue.cost.view")} onDone={done} />
      )}
      {mode === "count" && <CountStock product={product} branchId={branchId} onHand={onHand} onDone={done} />}
    </li>
  );
}

function EditProduct({ product, categories, canCost, onDone }) {
  const [categoryId, setCategoryId] = useState(product.category);
  const { submit, error, busy } = useSubmit(async (values) => {
    await api.patch(`/api/v1/products/${product.id}`, {
      name: values.name,
      category: categoryId,
      price: values.price,
      sku: blankToNull(values.sku),
      barcodes: codes(values.barcodes),
      is_active: values.is_active === "on",
      ...(canCost ? { cost_price: blankToNull(values.cost_price) } : {}),
    });
  }, onDone);
  const p = product.id;
  return (
    <form onSubmit={submit} className="grid gap-3 rounded-md bg-muted/40 p-3 sm:grid-cols-2">
      <FormField id={`name-${p}`} name="name" label="Name" defaultValue={product.name} required />
      <FormField id={`price-${p}`} name="price" label="Selling price" inputMode="decimal"
        defaultValue={formatAmount(product.price, product.currency)} required />
      <CategorySelect id={`category-${p}`} value={categoryId} onChange={setCategoryId} categories={categories} />
      <FormField id={`sku-${p}`} name="sku" label="SKU" defaultValue={product.sku ?? ""} />
      <FormField id={`codes-${p}`} name="barcodes" label="Barcodes" defaultValue={product.barcodes.join(", ")} />
      {canCost && (
        <FormField id={`cost-${p}`} name="cost_price" label="Cost price" inputMode="decimal"
          defaultValue={product.cost_price ? formatAmount(product.cost_price, product.currency) : ""} />
      )}
      <label className="flex items-center gap-2 self-end text-sm">
        <input type="checkbox" name="is_active" defaultChecked={product.is_active} /> For sale
      </label>
      <div className="sm:col-span-2">
        <FormError>{error}</FormError>
      </div>
      <Button type="submit" size="sm" disabled={busy} className="sm:justify-self-start">
        {busy ? "Saving…" : "Save changes"}
      </Button>
    </form>
  );
}

function CountStock({ product, branchId, onHand, onDone }) {
  const { submit, error, busy } = useSubmit(async (values) => {
    await api.post("/api/v1/stock-adjustments", {
      variant: product.variant_id,
      branch: branchId,
      counted_quantity: values.counted,
      note: values.note || "",
    });
  }, onDone);
  const p = product.id;
  return (
    <form onSubmit={submit} className="grid gap-3 rounded-md bg-muted/40 p-3 sm:grid-cols-[10rem_1fr_auto] sm:items-end">
      <FormField id={`count-${p}`} name="counted" label="Counted quantity" inputMode="decimal"
        hint={onHand === null ? "First count becomes opening stock" : `Recorded: ${formatQuantity(onHand)}`} required />
      <FormField id={`note-${p}`} name="note" label="Note (optional)" placeholder="e.g. damaged, recount" />
      <Button type="submit" size="sm" disabled={busy}>
        {busy ? "Saving…" : "Save count"}
      </Button>
      <div className="sm:col-span-3">
        <FormError>{error}</FormError>
      </div>
    </form>
  );
}
