"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { Plus, Trash2 } from "lucide-react";

import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";
import { useBatchesOn } from "@/features/stock/batches-on";

import { CategorySelect, NEW_CATEGORY } from "./category-select";
import { StockFields } from "./stock-fields";

const blankToNull = (v) => (v === undefined || String(v).trim() === "" ? null : String(v).trim());
const codes = (v) => (blankToNull(v) ? String(v).split(",").map((c) => c.trim()).filter(Boolean) : []);

const MAX_VARIANTS = 50; // the server's limit

/** What the form says about each thing sold: one, or one per variant row. */
function readVariants(values, rows, canCost) {
  return (rows ?? [null]).map((row) => {
    const field = (name) => values[row === null ? name : `v${row}-${name}`];
    return {
      name: String(field("name") ?? "").trim(),
      openingStock: blankToNull(field("opening_stock")),
      fields: {
        price: field("price"),
        sku: blankToNull(field("sku")),
        barcodes: codes(field("barcodes")),
        ...(canCost && blankToNull(field("cost_price")) ? { cost_price: field("cost_price") } : {}),
      },
    };
  });
}

/** The saved variant for a typed name (the server tidies spaces). */
function variantNamed(product, name) {
  const tidy = (text) => text.trim().replace(/\s+/g, " ").toLowerCase();
  return product.variants.find((v) => tidy(v.name) === tidy(name));
}

function VariantRow({ row, number, canCost, withStock, onRemove }) {
  const field = (name) => ({ id: `new-v${row}-${name}`, name: `v${row}-${name}`, autoComplete: "off" });
  return (
    <fieldset className="grid min-w-0 gap-3 border p-3 sm:col-span-2 sm:grid-cols-2">
      <legend className="px-1 text-sm">Variant {number}</legend>
      <FormField {...field("name")} label="Name" placeholder="e.g. Mango or 500ml" maxLength={100} required />
      <FormField {...field("price")} label="Selling price" inputMode="decimal" required />
      <FormField {...field("barcodes")} scan label="Barcodes (optional)" />
      {withStock && <FormField {...field("opening_stock")} label="Opening stock (optional)" inputMode="decimal" />}
      <details className="sm:col-span-2">
        <summary className="cursor-pointer text-sm text-muted-foreground">SKU{canCost ? " and cost" : ""}</summary>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <FormField {...field("sku")} label="SKU (optional)" hint="Leave empty to make one automatically" />
          {canCost && <FormField {...field("cost_price")} label="Cost price (optional)" inputMode="decimal" />}
        </div>
      </details>
      {onRemove && (
        <Button type="button" size="sm" variant="ghost" className="justify-self-start text-muted-foreground" onClick={onRemove}>
          <Trash2 aria-hidden="true" />
          Remove variant {number}
        </Button>
      )}
    </fieldset>
  );
}

/**
 * Add a product fast (step 3.2): name, price, category and opening stock are all most shops
 * need. SKU, barcodes and cost are under "More details". Shown in a dialog. After saving, the form stays open
 * with the same category so the next product can be typed straight away.
 */
export function QuickAddProduct({ categories, canCost, canStock, canEditCategories, canAddVariants, branchId, branchName, onCreated, onClose }) {
  const nameRef = useRef(null);
  const [categoryId, setCategoryId] = useState(null);
  const [newCategory, setNewCategory] = useState("");
  const [counted, setCounted] = useState(true);
  const batches = useBatchesOn();
  // Variant rows, by number; null for a product sold one way only.
  const [rows, setRows] = useState(null);
  const nextRow = useRef(2);
  const [error, setError] = useState("");
  const [added, setAdded] = useState("");
  const [busy, setBusy] = useState(false);
  const creatingCategory = categoryId === NEW_CATEGORY;

  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form));
    setBusy(true);
    setError("");
    setAdded("");
    try {
      let category = categoryId;
      if (creatingCategory) {
        if (!blankToNull(newCategory)) throw new Error("Enter a name for the new category.");
        category = (await api.post("/api/v1/categories", { name: newCategory })).id;
      }
      const sold = readVariants(values, rows, canCost);
      const [first, ...others] = sold;
      const product = await api.post("/api/v1/products", {
        name: values.name,
        category,
        unit: values.unit,
        track_stock: counted,
        ...(batches ? { track_batches: counted && values.track_batches === "on" } : {}),
        ...first.fields,
        ...(rows ? { variant_name: first.name, more_variants: others.map((v) => ({ name: v.name, ...v.fields })) } : {}),
      });
      let stockNote = "";
      for (const [i, row] of sold.entries()) {
        if (!canStock || !counted || !row.openingStock) continue;
        try {
          await api.post("/api/v1/stock-adjustments", {
            variant: i === 0 ? product.variant_id : variantNamed(product, row.name).id,
            branch: branchId,
            counted_quantity: row.openingStock,
          });
        } catch (stockError) {
          stockNote += ` Opening stock of ${rows ? row.name : "it"} was not saved (${errorMessage(stockError)}); use Count stock.`;
        }
      }
      form.reset();
      setRows(null);
      setCounted(true); // on by default, so the next product is not silently left uncounted
      if (creatingCategory) {
        setCategoryId(category); // keep adding to the category just created
        setNewCategory("");
      }
      setAdded(`Added ${product.name}.${stockNote}`);
      onCreated();
      nameRef.current?.focus();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
        <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
          <FormField id="new-name" name="name" label="Name" required ref={nameRef} autoComplete="off" autoFocus />
          {!rows && (
            <FormField id="new-price" name="price" label="Selling price" inputMode="decimal" required autoComplete="off" />
          )}
          <CategorySelect
            id="new-category"
            value={categoryId}
            onChange={setCategoryId}
            categories={categories}
            allowNew={canEditCategories}
          />
          {creatingCategory && (
            <FormField
              id="new-category-name"
              label="New category name"
              value={newCategory}
              onChange={(e) => setNewCategory(e.target.value)}
              maxLength={60}
              autoComplete="off"
              autoFocus
            />
          )}
          <StockFields idPrefix="new" counted={counted} onCountedChange={setCounted} />
          {canStock && counted && !rows && (
            <FormField id="new-stock" name="opening_stock" label={`Opening stock at ${branchName} (optional)`}
              inputMode="decimal" autoComplete="off" />
          )}
          {canAddVariants && (
            <label className="flex items-center gap-2 text-sm sm:col-span-2">
              <input type="checkbox" checked={Boolean(rows)} onChange={(e) => setRows(e.target.checked ? [0, 1] : null)} />
              Sold in variants (sizes or flavours), each with its own price and stock
            </label>
          )}
          {rows?.map((row, i) => (
            <VariantRow key={row} row={row} number={i + 1} canCost={canCost} withStock={canStock && counted}
              onRemove={rows.length > 2 ? () => setRows(rows.filter((r) => r !== row)) : null} />
          ))}
          {rows && rows.length < MAX_VARIANTS && (
            <Button type="button" variant="outline" className="sm:col-span-2 sm:justify-self-start"
              onClick={() => setRows([...rows, nextRow.current++])}>
              <Plus aria-hidden="true" />
              Add another variant
            </Button>
          )}
          {!rows && (
          <details className="sm:col-span-2">
            <summary className="cursor-pointer text-sm text-muted-foreground">More details (SKU, barcodes{canCost ? ", cost" : ""})</summary>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <FormField id="new-sku" name="sku" label="SKU (optional)" hint="Leave empty to make one automatically" autoComplete="off" />
              <FormField id="new-barcodes" scan name="barcodes" label="Barcodes (optional)" hint="Separate several with commas" autoComplete="off" />
              {canCost && <FormField id="new-cost" name="cost_price" label="Cost price (optional)" inputMode="decimal" autoComplete="off" />}
            </div>
          </details>
          )}
          <div className="grid gap-2 sm:col-span-2">
            <FormError>{error}</FormError>
            {added && (
              <p role="status" className="text-sm text-success">
                {added}{" "}
                <Link href="/checkout/" className="font-medium underline underline-offset-2">
                  Sell it at the till
                </Link>
              </p>
            )}
          </div>
          <div className="flex gap-2 sm:col-span-2">
            <Button type="submit" disabled={busy} className="flex-1 sm:flex-none">
              {busy ? "Saving…" : "Add product"}
            </Button>
            {onClose && (
              <Button type="button" variant="outline" onClick={onClose}>
                Close
              </Button>
            )}
          </div>
        </form>
  );
}
