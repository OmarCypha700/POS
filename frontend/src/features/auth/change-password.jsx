"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/errors";
import { auth } from "@/services/api/auth";
import { staffApi } from "@/services/api/staff";

import { AuthShell } from "./auth-shell";

/**
 * Signed in with a password someone else made (the first password after a business moved,
 * step 9.2): nothing else opens until the person has chosen their own.
 */
export function ChangePasswordPage() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!auth.isSignedIn()) router.replace("/login/");
    else if (!auth.needsNewPassword()) router.replace("/checkout/");
  }, [router]);

  async function onSubmit(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = form.get("new-password");
    if (password !== form.get("again")) return setError("The two new passwords are not the same.");
    setBusy(true);
    setError("");
    try {
      await staffApi.changeMyPassword(form.get("current-password"), password);
      await auth.passwordChanged();
      router.replace(auth.needsTwoStepSetup() ? "/two-step-setup/" : "/checkout/");
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  async function signOut() {
    await auth.logout().catch(() => {});
    router.replace("/login/");
  }

  return (
    <AuthShell
      title="Choose your password"
      footer={
        <button type="button" className="underline underline-offset-4" onClick={signOut}>
          Sign out
        </button>
      }
    >
      <form onSubmit={onSubmit} className="grid gap-4">
        <p className="text-sm text-muted-foreground">
          You signed in with a password that was made for you. Choose your own to carry on.
        </p>
        <FormField
          id="current-password"
          label="The password you were given"
          type="password"
          required
          autoComplete="current-password"
        />
        <FormField
          id="new-password"
          label="New password"
          type="password"
          required
          autoComplete="new-password"
        />
        <FormField id="again" label="New password again" type="password" required autoComplete="new-password" />
        <FormError>{error}</FormError>
        <Button type="submit" disabled={busy} className="w-full">
          {busy ? "Saving…" : "Save and carry on"}
        </Button>
      </form>
    </AuthShell>
  );
}
