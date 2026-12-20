"use client";

import { SkeletonTable } from "@/components/skeleton";
import { ArrowUpDown, ClipboardCheck, Download, FileUp, History, ListPlus, MoreHorizontal, Pencil, Plus, Search, Tags } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { ActionMenu } from "@/components/action-menu";
import { DataTable } from "@/components/data-table";
import { Dialog } from "@/components/dialog";
import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { formatAmount, formatMoney } from "@/domain/money";
import { trailHref } from "@/features/audit/audit-logic";
import { formatQuantity } from "@/features/checkout/cart";
import { StaleLabelsNotice } from "@/features/labels/stale-labels-notice";
import { BatchSelect, batchValue } from "@/features/stock/batch-select";
import { useBatchesOn } from "@/features/stock/batches-on";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import { Categories } from "./categories";
import { CategorySelect } from "./category-select";
import { downloadFile } from "./download-file";
import { ImportItems } from "./import-items";
import { QuickAddProduct } from "./quick-add";
import { StockFields } from "./stock-fields";
import { compareVariants, hasSizes, needsDefaultName, parseCodes, variantLabel } from "./variant-logic";
import { ReorderVariants } from "./reorder-variants";

/**
 * Products, prices and stock counts for managers. Changes are made on the server (online
 * only, doc 11 §2); tills receive them on their next sync.
 */
export function Products() {
  const { till, online, syncNow } = useSync();
  const batchesOn = useBatchesOn();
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
  const [panel, setPanel] = useState(null); // null | "add" | "categories" | "import"
  const [fileError, setFileError] = useState("");
  const [open, setOpen] = useState(null); // { key, mode: "edit" | "size" | "count" }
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
          setState({ loading: false, products: products.results, more: Boolean(products.next), onHand });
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

  const canEdit = can("catalogue.product.edit");
  const canImport = can("catalogue.product.create") && online;
  const stockQuery = can("inventory.stock.adjust") && branchId ? `&branch=${branchId}` : "";
  async function save(path, name) {
    setFileError("");
    try {
      await downloadFile(path, name);
    } catch (err) {
      setFileError(errorMessage(err));
    }
  }
  const canCost = can("catalogue.cost.view");
  const canHistory = can("audit.event.view");
  const rows = (state.products ?? []).map((product) => ({ key: product.id, product, variant: null }));
  // What a row stands for: a size, or a product with its only variant.
  const unitOf = ({ product, variant }) => variant ?? (hasSizes(product) ? null : product);
  const variantId = ({ product, variant }) => (variant ? variant.id : product.variant_id);
  const onHand = (row) => {
    if (!row.product.track_stock) return null;
    if (unitOf(row)) return state.onHand.get(variantId(row)) ?? null;
    const counted = row.product.variants.map((v) => state.onHand.get(v.id)).filter((v) => v != null);
    return counted.length ? String(counted.reduce((sum, v) => sum + Number(v), 0)) : null;
  };
  const priceText = (row) => {
    const unit = unitOf(row);
    if (unit) return formatMoney(unit.price, unit.currency);
    const prices = row.product.variants.map((v) => v.price).sort((x, y) => Number(x) - Number(y));
    const low = formatMoney(prices[0], row.product.currency);
    const high = formatMoney(prices.at(-1), row.product.currency);
    return low === high ? low : `${low} to ${high}`;
  };
  const costText = (row) => {
    const cost = unitOf(row)?.cost_price;
    return cost ? formatMoney(cost, row.product.currency) : "";
  };
  const nameOf = ({ product, variant }) => (variant ? variantLabel(product, variant) : product.name);
  const toggle = (key, mode) => setOpen((o) => (o?.key === key && o.mode === mode ? null : { key, mode }));
  const done = () => {
    setOpen(null);
    reload();
  };

  const columns = [
    {
      id: "name",
      header: "Product",
      className: "w-full min-w-40 [overflow-wrap:anywhere]",
      sortValue: (row) => row.product.name,
      cell: (row) => {
        const { product, variant } = row;
        const sized = !variant && hasSizes(product);
        const sku = unitOf(row)?.sku;
        const forSale = variant ? variant.is_active : product.is_active;
        return (
          <span className="block">
            <span className="font-medium">{variant ? variant.name : product.name}</span>
            {!forSale && <span className={`ml-2 ${pill} bg-muted text-muted-foreground`}>Not for sale</span>}
            <span className="block text-xs text-muted-foreground">
              {sized && <span className="mr-2">{product.variants.length} variants</span>}
              {sku && <span className="mr-2 font-mono">{sku}</span>}
              {!variant && categoryNames.get(product.category) && (
                <span className="lg:hidden">{categoryNames.get(product.category)}</span>
              )}
            </span>
            {/* On a phone the price and stock columns are stacked here. */}
            <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 sm:hidden">
              <span className="font-medium tabular-nums">{priceText(row)}</span>
              <StockBadge row={row} value={onHand(row)} withWord />
            </span>
          </span>
        );
      },
    },
    // Columns with nothing to show are left out.
    categories.length > 0 && {
      id: "category",
      header: "Category",
      hideBelow: "lg",
      sortValue: (row) => categoryNames.get(row.product.category),
      cell: (row) =>
        !row.variant && categoryNames.get(row.product.category) ? (
          <span className={`${pill} bg-secondary text-secondary-foreground`}>{categoryNames.get(row.product.category)}</span>
        ) : null,
    },
    {
      id: "price",
      header: "Price",
      numeric: true,
      hideBelow: "sm",
      sortValue: (row) => Number(unitOf(row)?.price ?? Math.min(...row.product.variants.map((v) => Number(v.price)))),
      cell: (row) => priceText(row),
    },
    ...(canCost && (state.products ?? []).some((p) => p.cost_price || p.variants?.some((v) => v.cost_price))
      ? [{ id: "cost", header: "Cost", numeric: true, hideBelow: "lg", cell: (row) => <span className="text-muted-foreground">{costText(row)}</span> }]
      : []),
    {
      id: "stock",
      header: "Stock",
      numeric: true,
      hideBelow: "sm",
      sortValue: (row) => (onHand(row) == null ? null : Number(onHand(row))),
      cell: (row) => <StockBadge row={row} value={onHand(row)} />,
    },
  ].filter(Boolean);

  const actions = (row) => {
    const { key, product, variant } = row;
    const sized = hasSizes(product);
    const name = nameOf(row);
    const is = (mode) => open?.key === key && open.mode === mode;
    const ids = variant ? [variant.id] : [product.id, product.variant_id, ...(product.variants ?? []).map((v) => v.id)];
    return [
      canEdit && { label: "Edit", name: `Edit ${name}`, icon: Pencil, active: is("edit"), onClick: () => toggle(key, "edit") },
      // Shown but off where it cannot apply, so the icons line up from row to row.
      can("inventory.stock.adjust") && Boolean(branchId) && {
        label: !product.track_stock ? "Stock is not counted" : !variant && sized ? "Count each variant" : "Count stock",
        name: `Count stock of ${name}`, icon: ClipboardCheck, active: is("count"),
        disabled: !product.track_stock || (!variant && sized),
        onClick: () => toggle(key, "count"),
      },
      canEdit && !variant && {
        label: "Add a variant", name: `Add a variant of ${name}`, icon: ListPlus, active: is("size"),
        onClick: () => toggle(key, "size"),
      },
      canEdit && !variant && sized && {
        label: "Reorder variants", name: `Reorder variants of ${name}`, icon: ArrowUpDown, active: is("order"),
        onClick: () => toggle(key, "order"),
      },
      canHistory && {
        label: "History", name: `History of ${name}`, icon: History,
        href: trailHref({ targetType: ["product", "variant"], targetId: ids, label: name }),
      },
    ].filter(Boolean);
  };

  // The row whose edit, variant or count form is open: a product, or one of its variants.
  const openRow = (() => {
    if (!open) return null;
    for (const product of state.products ?? []) {
      if (product.id === open.key) return { key: product.id, product, variant: null };
      const variant = product.variants?.find((v) => v.id === open.key);
      if (variant) return { key: variant.id, product, variant };
    }
    return null;
  })();
  const rowFormTitle = { edit: "Edit", size: "Add a variant", count: "Count stock", order: "Reorder variants" }[open?.mode] ?? "";
  const rowForm = () => {
    const { product, variant } = openRow;
    if (open.mode === "count") {
      const id = variantId(openRow);
      return <CountStock variantId={id} label={nameOf(openRow)} branchId={branchId} onHand={state.onHand.get(id) ?? null} onDone={done}
        tracked={batchesOn && Boolean(product.track_batches)} />;
    }
    if (open.mode === "order") return <ReorderVariants product={product} onDone={done} />;
    if (open.mode === "size") return <AddSize product={product} canCost={canCost} onDone={done} />;
    return variant ? (
      <EditSize product={product} variant={variant} canCost={canCost} onDone={done} />
    ) : (
      <EditProduct product={product} categories={categories} canCost={canCost} onDone={done} />
    );
  };

  const filtered = Boolean(search.trim() || categoryFilter);
  return (
    <section className="grid gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="mr-auto text-2xl font-semibold sm:text-[1.75rem]">Products and stock</h1>
        <span className="flex w-full gap-2 sm:w-auto">
          {can("catalogue.product.create") && (
            <Button className="flex-1 sm:flex-none" aria-expanded={panel === "add"}
              onClick={() => setPanel((p) => (p === "add" ? null : "add"))}>
              <Plus aria-hidden="true" />
              Add a product
            </Button>
          )}
          <ActionMenu
            label="More"
            ariaLabel="More product actions"
            icon={MoreHorizontal}
            chevron={false}
            items={[
              canEdit && { label: "Categories", icon: Tags, onClick: () => setPanel((p) => (p === "categories" ? null : "categories")) },
              canImport && { label: "Import from a file…", icon: FileUp, onClick: () => setPanel("import") },
              canImport && { group: "Export all products", label: "Excel (.xlsx)", icon: Download, separatorBefore: true, onClick: () => save(`/api/v1/item-exports?file=xlsx${stockQuery}`, "items.xlsx") },
              canImport && { group: "Export all products", label: "CSV (.csv)", icon: Download, onClick: () => save(`/api/v1/item-exports?file=csv${stockQuery}`, "items.csv") },
              canImport && { group: "Blank import template", label: "Excel (.xlsx)", icon: Download, separatorBefore: true, onClick: () => save("/api/v1/item-imports?file=xlsx", "items-template.xlsx") },
              canImport && { group: "Blank import template", label: "CSV (.csv)", icon: Download, onClick: () => save("/api/v1/item-imports?file=csv", "items-template.csv") },
            ]}
          />
        </span>
      </div>
      {/* Step 7.2: after a price edit, labels that now show an old price (doc 22 §5.3). */}
      <StaleLabelsNotice check={version} />
      <Dialog open={panel === "add"} onClose={() => setPanel((p) => (p === "add" ? null : p))} title="Add a product"
        description="Tills receive new products the next time they sync." className="w-[min(36rem,calc(100vw-1.5rem))]">
        <QuickAddProduct
          categories={categories}
          canCost={canCost}
          canStock={can("inventory.stock.adjust") && Boolean(branchId)}
          canEditCategories={canEdit}
          canAddVariants={canEdit}
          branchId={branchId}
          branchName={branchName}
          onCreated={reload}
          onClose={() => setPanel(null)}
        />
      </Dialog>
      <FormError>{fileError}</FormError>
      <Dialog open={panel === "import"} onClose={() => setPanel((p) => (p === "import" ? null : p))} title="Import products from a file"
        description="Add many products at once from an Excel or CSV file." className="max-h-[92dvh] w-[min(40rem,calc(100vw-1.5rem))] overflow-y-auto">
        <ImportItems
          canEdit={canEdit}
          canStock={can("inventory.stock.adjust") && Boolean(branchId)}
          branchId={branchId}
          branchName={branchName}
          onImported={reload}
          onClose={() => setPanel(null)}
        />
      </Dialog>
      <Dialog open={panel === "categories"} onClose={() => setPanel((p) => (p === "categories" ? null : p))} title="Categories"
        description="Shown as buttons on the till, in this order." className="w-[min(34rem,calc(100vw-1.5rem))]">
        <Categories bare categories={categories} onChanged={reload} />
      </Dialog>
      <Dialog open={Boolean(openRow)} onClose={() => setOpen(null)} title={rowFormTitle} description={openRow ? nameOf(openRow) : undefined}
        className="w-[min(36rem,calc(100vw-1.5rem))]">
        {openRow && rowForm()}
      </Dialog>
      <div className="grid grid-cols-2 gap-2 sm:flex">
        <div className="relative col-span-2 sm:flex-1">
          <Search aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <label htmlFor="product-filter" className="sr-only">Find a product</label>
          <input
            id="product-filter"
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search name, SKU or barcode"
            className="h-10 w-full rounded-lg border bg-card pl-9 pr-3 text-base shadow-xs sm:text-sm"
          />
        </div>
        {categories.length > 0 && (
          <select
            aria-label="Category"
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="h-10 min-w-0 rounded-lg border bg-card pl-3 text-sm shadow-xs"
          >
            <option value="">All categories</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
                {c.is_active ? "" : " (archived)"}
              </option>
            ))}
            <option value="none">No category</option>
          </select>
        )}
        <select
          aria-label="Stock at"
          value={branchId}
          onChange={(e) => setChosenBranch(e.target.value)}
          className={`h-10 min-w-0 rounded-lg border bg-card pl-3 text-sm shadow-xs ${categories.length ? "" : "col-span-2"}`}
        >
          {branches.map((b) => (
            <option key={b.id} value={b.id}>
              Stock at {b.name}
            </option>
          ))}
        </select>
      </div>
      {state.loading && <SkeletonTable rows={6} columns={4} />}
      {state.error && <FormError>{state.error}</FormError>}
      {state.products && (
        <>
          <DataTable
            label="Products"
            columns={columns}
            rows={rows}
            rowKey={(row) => row.key}
            actions={actions}
            subRows={(row) => (hasSizes(row.product) ? [...row.product.variants].sort(compareVariants).map((v) => ({ key: v.id, product: row.product, variant: v })) : [])}
            subRowsLabel={(row) => `Variants of ${row.product.name}`}
            pageSize={25}
            pageKey={`${search}|${categoryFilter}`}
            empty={filtered ? "No products found. Try another name or category." : "No products yet. Add your first one above."}
          />
          {state.more && (
            <p className="text-sm text-muted-foreground">
              Showing the first {rows.length} products. Search or choose a category to find the others.
            </p>
          )}
        </>
      )}
    </section>
  );
}

const pill = "inline-block rounded-full px-2 py-0.5 text-xs font-medium";

/** How many are on the shelf; red at zero or below. `withWord` where there is no column heading. */
function StockBadge({ row, value, withWord = false }) {
  if (!row.product.track_stock) return <span className="text-xs text-muted-foreground">Not tracked</span>;
  if (value == null) return <span className="text-xs text-muted-foreground">Not counted</span>;
  const out = Number(value) <= 0;
  return (
    <span className={`${pill} tabular-nums ${out ? "bg-destructive/10 text-destructive" : "bg-muted"}`}>
      {formatQuantity(value)}
      {withWord && " in stock"}
    </span>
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

function EditProduct({ product, categories, canCost, onDone }) {
  const [categoryId, setCategoryId] = useState(product.category);
  const sized = hasSizes(product);
  const [counted, setCounted] = useState(product.track_stock);
  const batches = useBatchesOn();
  const { submit, error, busy } = useSubmit(async (values) => {
    await api.patch(`/api/v1/products/${product.id}`, {
      name: values.name,
      unit: values.unit,
      track_stock: counted,
      ...(batches ? { track_batches: counted && values.track_batches === "on" } : {}),
      category: categoryId,
      is_active: values.is_active === "on",
      // With variants, price, SKU, barcodes and cost belong to each one.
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
    <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
      <FormField id={`name-${p}`} name="name" label="Name" defaultValue={product.name} required />
      {!sized && (
        <FormField id={`price-${p}`} name="price" label="Selling price" inputMode="decimal"
          defaultValue={formatAmount(product.price, product.currency)} required />
      )}
      <CategorySelect id={`category-${p}`} value={categoryId} onChange={setCategoryId} categories={categories} />
      {!sized && (
        <>
          <FormField id={`sku-${p}`} name="sku" label="SKU" defaultValue={product.sku ?? ""} />
          <FormField id={`codes-${p}`} scan name="barcodes" label="Barcodes" defaultValue={product.barcodes.join(", ")} />
          {canCost && (
            <FormField id={`cost-${p}`} name="cost_price" label="Cost price" inputMode="decimal"
              defaultValue={product.cost_price ? formatAmount(product.cost_price, product.currency) : ""} />
          )}
        </>
      )}
      <StockFields idPrefix={`edit-${p}`} counted={counted} onCountedChange={setCounted}
        unit={product.unit} wasCounted={product.track_stock}
        wasBatched={product.track_batches} />
      <label className="flex items-center gap-2 self-end text-sm">
        <input type="checkbox" name="is_active" defaultChecked={product.is_active} /> For sale
      </label>
      {sized && (
        <p className="text-xs text-muted-foreground sm:col-span-2">
          Prices, SKUs, barcodes and costs are set on each variant.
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

/** Another variant (size, flavour), with its own price, SKU, barcodes, cost and stock (step 4.8). */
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
    <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2" aria-label={`Add a variant of ${product.name}`}>
      {nameFirst && (
        <FormField id={`first-${p}`} name="default_name" label={`Name of the ${product.name} sold now`}
          placeholder="e.g. 330ml or Multifruit" hint={`Its price, stock and barcodes stay as they are (${formatMoney(product.price, product.currency)}).`}
          required />
      )}
      <FormField id={`size-${p}`} name="name" label="New variant" placeholder="e.g. 500ml or Mango" required />
      <FormField id={`size-price-${p}`} name="price" label="Selling price" inputMode="decimal" required />
      <FormField id={`size-sku-${p}`} name="sku" label="SKU (optional)" hint="Leave empty to make one automatically" />
      <FormField id={`size-codes-${p}`} scan name="barcodes" label="Barcodes (optional)" hint="Separate several with commas" />
      {canCost && <FormField id={`size-cost-${p}`} name="cost_price" label="Cost price (optional)" inputMode="decimal" />}
      <div className="sm:col-span-2">
        <FormError>{error}</FormError>
      </div>
      <Button type="submit" size="sm" disabled={busy} className="sm:justify-self-start">
        {busy ? "Adding…" : "Add variant"}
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
    <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2"
      aria-label={`Edit ${variantLabel(product, variant)}`}>
      <FormField id={`vname-${v}`} name="name" label="Variant name" defaultValue={variant.name} required />
      <FormField id={`vprice-${v}`} name="price" label="Selling price" inputMode="decimal"
        defaultValue={formatAmount(variant.price, variant.currency)} required />
      <FormField id={`vsku-${v}`} name="sku" label="SKU" defaultValue={variant.sku ?? ""} />
      <FormField id={`vcodes-${v}`} scan name="barcodes" label="Barcodes" defaultValue={variant.barcodes.join(", ")} />
      {canCost && (
        <FormField id={`vcost-${v}`} name="cost_price" label="Cost price" inputMode="decimal"
          defaultValue={variant.cost_price ? formatAmount(variant.cost_price, variant.currency) : ""} />
      )}
      {variant.is_default ? (
        <p className="self-end text-xs text-muted-foreground">
          The first variant is for sale while the product is.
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

function CountStock({ variantId, label, branchId, onHand, onDone, tracked = false }) {
  const [batch, setBatch] = useState("");
  const { submit, error, busy } = useSubmit(async (values) => {
    await api.post("/api/v1/stock-adjustments", {
      ...(tracked ? { batch: batchValue(batch) } : {}),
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
      className="grid gap-3 sm:grid-cols-2">
      {tracked && (
        <div className="sm:col-span-2">
          <BatchSelect id={`batch-${p}`} variant={variantId} branch={branchId} value={batch} onChange={setBatch} />
          <p className="mt-1 text-xs text-muted-foreground">The count is of this batch only.</p>
        </div>
      )}
      <FormField id={`count-${p}`} name="counted" label="Counted quantity" inputMode="decimal"
        hint={tracked ? undefined : onHand === null ? "First count becomes opening stock" : `Recorded: ${formatQuantity(onHand)}`} required />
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
      <Button type="submit" disabled={busy} className="sm:col-span-2">
        {busy ? "Saving…" : "Save count"}
      </Button>
      <div className="sm:col-span-2">
        <FormError>{error}</FormError>
      </div>
    </form>
  );
}
