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
import { afterSignIn, pausedMessage } from "./sign-in-logic";
import { codeProblem } from "./two-step-logic";
import { MovedTo } from "@/features/sync/moved-to";
import { movedNotice } from "@/features/sync/moved-logic";

export function LoginForm() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // Set when the account belongs to several businesses (error code organisation_required).
  const [organisations, setOrganisations] = useState(null);
  // False on a shop's local server: nobody may create a business there.
  const [signupOpen, setSignupOpen] = useState(true);
  // Step 5.5: the password was right and the account has two-step sign-in.
  const [challenge, setChallenge] = useState(null);
  // Step 9.4: the business lives elsewhere now (a device this server doesn't know).
  const [moved, setMoved] = useState(null);

  useEffect(() => {
    let live = true;
    auth.signupOpen().then((open) => live && setSignupOpen(open));
    return () => {
      live = false;
    };
  }, []);

  async function onSubmit(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    setMoved(null);
    try {
      const data = await auth.login({
        identifier: form.get("identifier"),
        password: form.get("password"),
        organisationId: form.get("organisationId"),
      });
      if (data.twoStep) {
        setChallenge(data.twoStep.challenge);
        setBusy(false);
        return;
      }
      router.replace(afterSignIn(data));
    } catch (err) {
      // Step 9.4: the notice below says it, with the way there.
      const notice = err.code === "business_moved" ? movedNotice({ movedTo: err.body?.moved_to }) : null;
      setMoved(notice);
      if (err.code === "organisation_required") {
        setOrganisations(err.body?.organisations || []);
      }
      if (!notice) {
        setError(err.code === "account_paused" ? pausedMessage(err.body?.paused_until) : errorMessage(err));
      }
      setBusy(false);
    }
  }

  if (challenge) {
    return (
      <CodeStep
        challenge={challenge}
        onSignedIn={(data) => router.replace(afterSignIn(data))}
        onStartAgain={(message) => {
          setChallenge(null);
          setError(message);
        }}
      />
    );
  }

  return (
    <AuthShell
      title="Sign in"
      footer={
        signupOpen ? (
          <span>
            New here?{" "}
            <Link href="/signup/" className="font-medium underline underline-offset-4">
              Create a business
            </Link>
          </span>
        ) : (
          <span>This is your shop&apos;s own server. Ask the owner for an account.</span>
        )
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
              className="h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs"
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
        {moved && <MovedTo notice={moved} />}
        <Button type="submit" disabled={busy} className="w-full">
          {busy ? "Signing in…" : "Sign in"}
        </Button>
      </form>
    </AuthShell>
  );
}

/** The second step: the code from the authenticator app, or a recovery code. */
function CodeStep({ challenge, onSignedIn, onStartAgain }) {
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(event) {
    event.preventDefault();
    const problem = codeProblem(code);
    if (problem) return setError(problem);
    setBusy(true);
    setError("");
    try {
      onSignedIn(await auth.loginTwoStep({ challenge, code }));
    } catch (err) {
      if (err.code === "challenge_expired") return onStartAgain(errorMessage(err));
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <AuthShell
      title="Two-step sign-in"
      footer={
        <button type="button" className="underline underline-offset-4" onClick={() => onStartAgain("")}>
          Back to the password
        </button>
      }
    >
      <form onSubmit={onSubmit} className="grid gap-4">
        <p className="text-sm text-muted-foreground">
          Open the authenticator app on your phone and type the 6-digit code it shows for Alfa Calix POS.
        </p>
        <FormField
          id="two-step-code"
          label="Code"
          value={code}
          onChange={(e) => setCode(e.target.value)}
          inputMode="text"
          autoComplete="one-time-code"
          autoFocus
          required
          hint="Lost your phone? Type one of your recovery codes instead."
        />
        <FormError>{error}</FormError>
        <Button type="submit" disabled={busy} className="w-full">
          {busy ? "Checking…" : "Sign in"}
        </Button>
      </form>
    </AuthShell>
  );
}
