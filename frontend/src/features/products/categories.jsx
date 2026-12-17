"use client";

import { useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

/** New till order after moving the category at `index` by `delta` (−1 up, +1 down). */
export function reorder(active, index, delta) {
  const target = index + delta;
  if (target < 0 || target >= active.length) return null;
  const order = [...active];
  [order[index], order[target]] = [order[target], order[index]];
  return order.map((c, i) => ({ ...c, sort_order: i }));
}

/**
 * Categories shown as buttons on the till (step 3.2). One level only. Archiving hides a
 * category on tills; its products stay for sale under "All".
 */
export function Categories({
  categories,
  onChanged,
  endpoint = "/api/v1/categories",
  title = "Categories",
  description = "Shown as buttons on the till, in this order.",
  placeholder = "e.g. Drinks",
  bare = false, // inside a dialog that already has the title
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [editing, setEditing] = useState(null); // { id, name }
  const active = categories.filter((c) => c.is_active);
  const archived = categories.filter((c) => !c.is_active);

  async function run(action) {
    setBusy(true);
    setError("");
    try {
      await action();
      onChanged();
      return true;
    } catch (err) {
      setError(errorMessage(err));
      return false;
    } finally {
      setBusy(false);
    }
  }

  const patch = (id, body) => api.patch(`${endpoint}/${id}`, body);

  async function add(event) {
    event.preventDefault();
    if (await run(() => api.post(endpoint, { name }))) setName("");
  }

  async function rename(event) {
    event.preventDefault();
    if (await run(() => patch(editing.id, { name: editing.name }))) setEditing(null);
  }

  function move(index, delta) {
    const order = reorder(active, index, delta);
    if (!order) return;
    run(async () => {
      for (const c of order) {
        const before = active.find((a) => a.id === c.id);
        if (before.sort_order !== c.sort_order) await patch(c.id, { sort_order: c.sort_order });
      }
    });
  }

  const content = (
    <>
        {active.length > 0 && (
          <ul className="divide-y overflow-hidden rounded-xl border bg-card shadow-card" aria-label={title}>
            {active.map((category, index) => (
              <li key={category.id} className="flex flex-wrap items-center gap-2 px-3 py-1.5 text-sm">
                {editing?.id === category.id ? (
                  <form onSubmit={rename} className="flex flex-1 items-center gap-2">
                    <label htmlFor={`rename-${category.id}`} className="sr-only">New name for {category.name}</label>
                    <Input id={`rename-${category.id}`} className="h-8" value={editing.name} maxLength={60} autoFocus
                      onChange={(e) => setEditing({ ...editing, name: e.target.value })} />
                    <Button type="submit" size="sm" disabled={busy}>Save</Button>
                    <Button type="button" size="sm" variant="ghost" onClick={() => setEditing(null)}>Cancel</Button>
                  </form>
                ) : (
                  <>
                    <span className="flex-1 font-medium">{category.name}</span>
                    <Button type="button" size="sm" variant="ghost" disabled={busy || index === 0}
                      aria-label={`Move ${category.name} up`} onClick={() => move(index, -1)}>↑</Button>
                    <Button type="button" size="sm" variant="ghost" disabled={busy || index === active.length - 1}
                      aria-label={`Move ${category.name} down`} onClick={() => move(index, 1)}>↓</Button>
                    <Button type="button" size="sm" variant="outline" disabled={busy}
                      onClick={() => setEditing({ id: category.id, name: category.name })}>Rename</Button>
                    <Button type="button" size="sm" variant="outline" disabled={busy}
                      onClick={() => run(() => patch(category.id, { is_active: false }))}>Archive</Button>
                  </>
                )}
              </li>
            ))}
          </ul>
        )}
        <form onSubmit={add} className="flex flex-wrap items-end gap-2">
          <div className="grid flex-1 gap-1.5">
            <Label htmlFor="category-name">New category</Label>
            <Input id="category-name" value={name} maxLength={60} placeholder={placeholder} autoComplete="off"
              onChange={(e) => setName(e.target.value)} />
          </div>
          <Button type="submit" disabled={busy || !name.trim()}>Add category</Button>
        </form>
        {archived.length > 0 && (
          <details className="text-sm">
            <summary className="cursor-pointer text-muted-foreground">Archived ({archived.length})</summary>
            <ul className="mt-2 grid gap-1">
              {archived.map((category) => (
                <li key={category.id} className="flex items-center gap-2">
                  <span className="flex-1">{category.name}</span>
                  <Button type="button" size="sm" variant="outline" disabled={busy}
                    onClick={() => run(() => patch(category.id, { is_active: true, sort_order: active.length }))}>
                    Restore
                  </Button>
                </li>
              ))}
            </ul>
          </details>
        )}
        <FormError>{error}</FormError>
    </>
  );
  if (bare) return <div className="grid gap-3">{content}</div>;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">{content}</CardContent>
    </Card>
  );
}
