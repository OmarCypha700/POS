"use client";

import { ArrowDown, ArrowUp } from "lucide-react";
import { useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import { reorder } from "./categories";
import { compareVariants } from "./variant-logic";

/** Move a product's variants up and down; the sales page lists them in this order. */
export function ReorderVariants({ product, onDone }) {
  const [order, setOrder] = useState(() => [...product.variants].sort(compareVariants));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const move = (index, delta) => setOrder((current) => reorder(current, index, delta) ?? current);

  async function save() {
    setBusy(true);
    setError("");
    try {
      await api.post(`/api/v1/products/${product.id}/variant-order`, { variants: order.map((v) => v.id) });
      onDone();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-3">
      <p className="text-muted-foreground">The first one is listed first on the sales page.</p>
      <ol className="-mx-4 divide-y border-y" aria-label={`Order of ${product.name}'s variants`}>
        {order.map((variant, index) => (
          <li key={variant.id} className="flex items-center gap-2 px-4 py-2">
            <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{variant.name}</span>
            <Button type="button" size="icon-sm" variant="ghost" aria-label={`Move ${variant.name} up`}
              disabled={busy || index === 0} onClick={() => move(index, -1)}>
              <ArrowUp aria-hidden="true" />
            </Button>
            <Button type="button" size="icon-sm" variant="ghost" aria-label={`Move ${variant.name} down`}
              disabled={busy || index === order.length - 1} onClick={() => move(index, 1)}>
              <ArrowDown aria-hidden="true" />
            </Button>
          </li>
        ))}
      </ol>
      <FormError>{error}</FormError>
      <Button type="button" disabled={busy} onClick={save} className="sm:justify-self-start">
        {busy ? "Saving…" : "Save order"}
      </Button>
    </div>
  );
}
