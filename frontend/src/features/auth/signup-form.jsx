"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { errorMessage } from "@/lib/errors";
import { auth } from "@/services/api/auth";

import { AuthShell } from "./auth-shell";

export function SignupForm() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [types, setTypes] = useState([]);

  useEffect(() => {
    let live = true;
    auth.businessTypes().then((found) => live && setTypes(found));
    return () => {
      live = false;
    };
  }, []);

  async function onSubmit(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const contact = String(form.get("contact") || "").trim();
    setBusy(true);
    setError("");
    try {
      await auth.signup({
        businessName: form.get("businessName"),
        ownerName: form.get("ownerName"),
        email: contact.includes("@") ? contact : null,
        phone: contact.includes("@") ? null : contact,
        password: form.get("password"),
        businessType: form.get("businessType"),
      });
      router.replace("/checkout/");
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <AuthShell
      title="Create your business"
      description="Set up your shop in a minute. After this, sales keep working offline."
      footer={
        <span>
          Already registered?{" "}
          <Link href="/login/" className="font-medium underline underline-offset-4">
            Sign in
          </Link>
        </span>
      }
    >
      <form onSubmit={onSubmit} className="grid gap-4">
        <FormField id="businessName" label="Business name" required autoComplete="organization" />
        {types.length > 0 && (
          <div className="grid gap-2">
            <Label htmlFor="businessType">Type of business (optional)</Label>
            <select
              id="businessType"
              name="businessType"
              defaultValue=""
              aria-describedby="businessType-hint"
              className="h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs"
            >
              <option value="">Choose later</option>
              {types.map((type) => (
                <option key={type.value} value={type.value}>
                  {type.label}
                </option>
              ))}
            </select>
            <p id="businessType-hint" className="text-xs text-muted-foreground">
              Sets which features start switched on. You can change them in Settings.
            </p>
          </div>
        )}
        <FormField id="ownerName" label="Your name" required autoComplete="name" />
        <FormField
          id="contact"
          label="Phone or email"
          required
          autoComplete="username"
          hint="You'll use this to sign in."
        />
        <FormField
          id="password"
          label="Password"
          type="password"
          required
          minLength={10}
          autoComplete="new-password"
          hint="At least 10 characters."
        />
        <FormError>{error}</FormError>
        <Button type="submit" disabled={busy} className="w-full">
          {busy ? "Creating your business…" : "Create business"}
        </Button>
      </form>
    </AuthShell>
  );
}
