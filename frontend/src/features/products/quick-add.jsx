"use client";

import Link from "next/link";
import { useRef, useState } from "react";

import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import { CategorySelect, NEW_CATEGORY } from "./category-select";
import { StockFields } from "./stock-fields";

const blankToNull = (v) => (v === undefined || String(v).trim() === "" ? null : String(v).trim());
const codes = (v) => (blankToNull(v) ? String(v).split(",").map((c) => c.trim()).filter(Boolean) : []);

/**
 * Add a product fast (step 3.2): name, price, category and opening stock are all most shops
 * need. SKU, barcodes and cost are under "More details". After saving, the form stays open
 * with the same category so the next product can be typed straight away.
 */
export function QuickAddProduct({ categories, canCost, canStock, canEditCategories, branchId, branchName, onCreated, onClose }) {
  const nameRef = useRef(null);
  const [categoryId, setCategoryId] = useState(null);
  const [newCategory, setNewCategory] = useState("");
  const [counted, setCounted] = useState(true);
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
      const product = await api.post("/api/v1/products", {
        name: values.name,
        price: values.price,
        category,
        unit: values.unit,
        track_stock: counted,
        sku: blankToNull(values.sku),
        barcodes: codes(values.barcodes),
        ...(canCost && blankToNull(values.cost_price) ? { cost_price: values.cost_price } : {}),
      });
      let stockNote = "";
      if (canStock && counted && blankToNull(values.opening_stock)) {
        try {
          await api.post("/api/v1/stock-adjustments", {
            variant: product.variant_id,
            branch: branchId,
            counted_quantity: values.opening_stock,
          });
        } catch (stockError) {
          stockNote = ` Its opening stock was not saved (${errorMessage(stockError)}); use Count stock.`;
        }
      }
      form.reset();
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
    <Card>
      <CardHeader>
        <CardTitle>Add a product</CardTitle>
        <CardDescription>Tills receive new products the next time they sync.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
          <FormField id="new-name" name="name" label="Name" required ref={nameRef} autoComplete="off" autoFocus />
          <FormField id="new-price" name="price" label="Selling price" inputMode="decimal" required autoComplete="off" />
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
          {canStock && counted && (
            <FormField id="new-stock" name="opening_stock" label={`Opening stock at ${branchName} (optional)`}
              inputMode="decimal" autoComplete="off" />
          )}
          <details className="sm:col-span-2">
            <summary className="cursor-pointer text-sm text-muted-foreground">More details (SKU, barcodes{canCost ? ", cost" : ""})</summary>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <FormField id="new-sku" name="sku" label="SKU (optional)" autoComplete="off" />
              <FormField id="new-barcodes" name="barcodes" label="Barcodes (optional)" hint="Separate several with commas" autoComplete="off" />
              {canCost && <FormField id="new-cost" name="cost_price" label="Cost price (optional)" inputMode="decimal" autoComplete="off" />}
            </div>
          </details>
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
      </CardContent>
    </Card>
  );
}
