"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { errorMessage } from "@/lib/errors";
import { auth } from "@/services/api/auth";
import { twoStepApi } from "@/services/api/two-step";

import { AuthShell } from "./auth-shell";
import { codeProblem, keyGroups, recoveryCodesText, requiredForText } from "./two-step-logic";

function useRun() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (work) => {
    setBusy(true);
    setError("");
    try {
      return await work();
    } catch (err) {
      setError(errorMessage(err));
      return null;
    } finally {
      setBusy(false);
    }
  };
  return { run, error, setError, busy };
}

/**
 * Setting up two-step sign-in (step 5.5): the password, then the key into the authenticator
 * app and its first code, then the recovery codes, shown once.
 */
export function TwoStepSetup({ account = "", business = "", onDone, onCancel }) {
  const [password, setPassword] = useState("");
  const [setup, setSetup] = useState(null);
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState(null);
  const { run, error, setError, busy } = useRun();

  async function start(event) {
    event.preventDefault();
    const result = await run(() => twoStepApi.setup(password));
    if (result) {
      setPassword("");
      setSetup(result);
    }
  }

  async function confirm(event) {
    event.preventDefault();
    const problem = codeProblem(code, { appOnly: true });
    if (problem) return setError(problem);
    const result = await run(() => twoStepApi.confirm(code));
    if (result) setCodes(result.recovery_codes);
  }

  if (codes) return <RecoveryCodes codes={codes} account={account} business={business} onDone={onDone} />;

  if (setup) {
    return (
      <form onSubmit={confirm} className="grid gap-4">
        <ol className="grid list-decimal gap-2 pl-5 text-sm">
          <li>
            On your phone, open an authenticator app (Google Authenticator, Microsoft Authenticator or
            another). Install one from the app store if you have none.
          </li>
          <li>
            Add an account, choose <b>Enter a setup key</b> and type this key (time-based):
            <p className="mt-1 select-all break-all rounded-md border bg-muted px-3 py-2 font-mono text-base tracking-wider">
              {keyGroups(setup.secret)}
            </p>
            <span className="text-xs text-muted-foreground">
              On a phone with the app already installed you can{" "}
              <a href={setup.otpauth_uri} className="underline underline-offset-4">
                open it in the app
              </a>{" "}
              instead.
            </span>
          </li>
          <li>Type the 6-digit code the app now shows.</li>
        </ol>
        <FormField
          id="two-step-first-code"
          label="Code from the app"
          value={code}
          onChange={(e) => setCode(e.target.value)}
          inputMode="numeric"
          autoComplete="one-time-code"
          required
        />
        <FormError>{error}</FormError>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" disabled={busy}>
            Turn on two-step sign-in
          </Button>
          {onCancel && (
            <Button type="button" variant="outline" onClick={onCancel}>
              Cancel
            </Button>
          )}
        </div>
      </form>
    );
  }

  return (
    <form onSubmit={start} className="grid max-w-xs gap-3">
      <FormField
        id="two-step-password"
        label="Your password"
        type="password"
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        autoComplete="current-password"
        required
      />
      <FormError>{error}</FormError>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={busy}>
          Continue
        </Button>
        {onCancel && (
          <Button type="button" variant="outline" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}

/** The recovery codes, shown once, with a step that says they were saved. */
function RecoveryCodes({ codes, account, business, onDone }) {
  const [saved, setSaved] = useState(false);

  function download() {
    const blob = new Blob([recoveryCodesText(codes, { account, business })], { type: "text/plain" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = "alfa-calix-recovery-codes.txt";
    link.click();
    URL.revokeObjectURL(link.href);
  }

  return (
    <div className="grid gap-4">
      <p className="text-sm">
        <b>Save these recovery codes.</b> If you lose your phone, each one signs you in once instead of
        the code from the app. They are shown only now.
      </p>
      <ul aria-label="Recovery codes" className="grid grid-cols-2 gap-x-6 gap-y-1 font-mono text-base sm:w-fit">
        {codes.map((code) => (
          <li key={code} className="select-all">
            {code}
          </li>
        ))}
      </ul>
      <div className="no-print flex flex-wrap gap-2">
        <Button type="button" variant="outline" onClick={download}>
          Save as a file
        </Button>
        <Button type="button" variant="outline" onClick={() => window.print()}>
          Print
        </Button>
      </div>
      <label className="no-print flex items-center gap-2 text-sm">
        <input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} />
        I have saved these codes somewhere safe, away from my phone
      </label>
      <Button type="button" className="no-print w-fit" disabled={!saved} onClick={onDone}>
        Done
      </Button>
    </div>
  );
}

/**
 * The whole page shown to someone the business requires to use two-step sign-in, before
 * they can do anything else.
 */
export function TwoStepSetupPage() {
  const router = useRouter();
  const [me, setMe] = useState(null);

  useEffect(() => {
    if (!auth.isSignedIn()) {
      router.replace("/login/");
      return;
    }
    let live = true;
    auth
      .me()
      .then((data) => {
        if (!live) return;
        if (!data.two_step?.setup_required) router.replace("/checkout/");
        else setMe(data);
      })
      .catch(() => live && router.replace("/login/"));
    return () => {
      live = false;
    };
  }, [router]);

  async function done() {
    await auth.twoStepSetUp();
    router.replace("/checkout/");
  }

  async function signOut() {
    await auth.logout().catch(() => {});
    router.replace("/login/");
  }

  return (
    <AuthShell
      title="Set up two-step sign-in"
      footer={
        <button type="button" className="underline underline-offset-4" onClick={signOut}>
          Sign out
        </button>
      }
    >
      {me && (
        <div className="grid gap-4">
          <p className="text-sm text-muted-foreground">
            {me.organisation?.name} asks people who can change important settings to sign in with a code
            from their phone as well as the password. It takes two minutes; after that you go straight
            in.
          </p>
          <TwoStepSetup account={me.user?.email || me.user?.phone || ""} business={me.organisation?.name} onDone={done} />
        </div>
      )}
    </AuthShell>
  );
}

/** Settings → My sign-in: two-step on or off, recovery codes. */
export function TwoStepCard({ business = "" }) {
  const [state, setState] = useState(null);
  const [mode, setMode] = useState(""); // "" | setup | codes | off
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [newCodes, setNewCodes] = useState(null);
  const [notice, setNotice] = useState("");
  const { run, error, setError, busy } = useRun();

  const load = useCallback(async () => {
    const result = await run(() => twoStepApi.status());
    if (result) setState(result);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    load();
  }, [load]);

  function reset(message = "") {
    setMode("");
    setPassword("");
    setCode("");
    setNotice(message);
    setError("");
  }

  function start(next) {
    reset();
    setMode(next);
  }

  async function submit(event) {
    event.preventDefault();
    const problem = codeProblem(code);
    if (problem) return setError(problem);
    if (mode === "codes") {
      const result = await run(() => twoStepApi.renewCodes(password, code));
      if (result) {
        reset();
        setNewCodes(result.recovery_codes);
      }
    } else {
      const result = await run(() => twoStepApi.disable(password, code).then(() => true));
      if (result) {
        reset("Two-step sign-in is off.");
        load();
      }
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Two-step sign-in</CardTitle>
        <CardDescription>
          Sign in with a code from an authenticator app on your phone as well as your password, so a
          password alone is not enough. Asked only when you sign in, never while selling.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        {!state && <FormError>{error}</FormError>}
        {state && !state.enabled && mode !== "setup" && (
          <div className="grid gap-2">
            <p className="text-sm">
              Off.{state.required ? " This business requires it for you: you will be asked to set it up at your next sign-in." : ""}
            </p>
            {notice && <p role="status" className="text-sm">{notice}</p>}
            <Button type="button" className="w-fit" onClick={() => start("setup")}>
              Set up two-step sign-in
            </Button>
          </div>
        )}
        {state && mode === "setup" && (
          <TwoStepSetup
            business={business}
            onCancel={() => reset()}
            onDone={() => {
              reset("Two-step sign-in is on.");
              load();
            }}
          />
        )}
        {newCodes && (
          <RecoveryCodes codes={newCodes} business={business} onDone={() => {
              setNewCodes(null);
              load();
            }} />
        )}
        {state?.enabled && !newCodes && (
          <div className="grid gap-3">
            <p className="text-sm">
              On. {state.recovery_codes_left} of 10 recovery codes left.
              {state.required ? " This business requires it for you." : ""}
            </p>
            {notice && <p role="status" className="text-sm">{notice}</p>}
            {!mode && (
              <div className="flex flex-wrap gap-2">
                <Button type="button" variant="outline" onClick={() => start("codes")}>
                  New recovery codes
                </Button>
                {!state.required && (
                  <Button type="button" variant="outline" onClick={() => start("off")}>
                    Turn off
                  </Button>
                )}
              </div>
            )}
            {(mode === "codes" || mode === "off") && (
              <form onSubmit={submit} className="grid max-w-xs gap-3">
                <p className="text-sm text-muted-foreground">
                  {mode === "codes"
                    ? "New codes replace the old ones, which stop working."
                    : "You will sign in with the password alone."}
                </p>
                <FormField
                  id="two-step-manage-password"
                  label="Your password"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="current-password"
                  required
                />
                <FormField
                  id="two-step-manage-code"
                  label="Code from the app (or a recovery code)"
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  autoComplete="one-time-code"
                  required
                />
                <FormError>{error}</FormError>
                <div className="flex flex-wrap gap-2">
                  <Button type="submit" disabled={busy}>
                    {mode === "codes" ? "Make new codes" : "Turn off two-step sign-in"}
                  </Button>
                  <Button type="button" variant="outline" onClick={() => reset()}>
                    Cancel
                  </Button>
                </div>
              </form>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

/** Settings (owner): require two-step sign-in for people with powerful permissions. */
export function TwoStepRequirementCard() {
  const [state, setState] = useState(null);
  const [notice, setNotice] = useState("");
  const { run, error, busy } = useRun();

  useEffect(() => {
    let live = true;
    run(() => twoStepApi.requirement()).then((result) => live && result && setState(result));
    return () => {
      live = false;
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const on = Boolean(state?.permissions?.length);

  async function change(permissions) {
    const result = await run(() => twoStepApi.setRequirement(permissions));
    if (result) {
      setState(result);
      setNotice(
        permissions.length
          ? "Saved. People already signed in stay signed in; they set it up at their next sign-in."
          : "Not required any more. People who set it up keep using it.",
      );
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Require two-step sign-in</CardTitle>
        <CardDescription>
          For people who can {requiredForText(state?.permissions?.length ? state.permissions : state?.suggested)}.
          Cashiers are not asked. Tills that are already signed in keep selling.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        {state && (
          <>
            <p className="text-sm">{on ? "Required." : "Not required."}</p>
            {on && state.members.length > 0 && (
              <ul className="grid gap-1 text-sm" aria-label="People who must use two-step sign-in">
                {state.members.map((m) => (
                  <li key={m.membership_id}>
                    {m.display_name}: {m.set_up ? "set up" : "not set up yet (asked at their next sign-in)"}
                  </li>
                ))}
              </ul>
            )}
            {notice && <p role="status" className="text-sm">{notice}</p>}
            <Button
              type="button"
              variant={on ? "outline" : "default"}
              className="w-fit"
              disabled={busy}
              onClick={() => change(on ? [] : state.suggested)}
            >
              {on ? "Stop requiring it" : "Require two-step sign-in"}
            </Button>
          </>
        )}
        <FormError>{error}</FormError>
      </CardContent>
    </Card>
  );
}
