"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { errorMessage } from "@/lib/errors";
import { auth } from "@/services/api/auth";

import { AuthShell } from "./auth-shell";

export function LoginForm() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // Set when the account belongs to several businesses (error code organisation_required).
  const [organisations, setOrganisations] = useState(null);

  async function onSubmit(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      await auth.login({
        identifier: form.get("identifier"),
        password: form.get("password"),
        organisationId: form.get("organisationId"),
      });
      router.replace("/checkout/");
    } catch (err) {
      if (err.code === "organisation_required") {
        setOrganisations(err.body?.organisations || []);
      }
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <AuthShell
      title="Sign in"
      footer={
        <span>
          New here?{" "}
          <Link href="/signup/" className="font-medium underline underline-offset-4">
            Create a business
          </Link>
        </span>
      }
    >
      <form onSubmit={onSubmit} className="grid gap-4">
        <FormField id="identifier" label="Phone or email" required autoComplete="username" />
        <FormField
          id="password"
          label="Password"
          type="password"
          required
          autoComplete="current-password"
        />
        {organisations && (
          <div className="grid gap-1.5">
            <Label htmlFor="organisationId">Business</Label>
            <select
              id="organisationId"
              name="organisationId"
              required
              className="h-9 rounded-md border bg-transparent px-3 text-sm"
            >
              {organisations.map((org) => (
                <option key={org.id} value={org.id}>
                  {org.name}
                </option>
              ))}
            </select>
          </div>
        )}
        <FormError>{error}</FormError>
        <Button type="submit" disabled={busy} className="w-full">
          {busy ? "Signing in…" : "Sign in"}
        </Button>
      </form>
    </AuthShell>
  );
}
