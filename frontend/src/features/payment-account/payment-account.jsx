"use client";

import { SkeletonCard } from "@/components/skeleton";
import { useCallback, useEffect, useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useSync } from "@/features/sync/sync-provider";
import { API_BASE_URL } from "@/lib/config";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import {
  checkLine,
  choicesLeft,
  keysBody,
  MODE_LABELS,
  STATUS_LABELS,
  webhookUrl,
  webhookWarning,
} from "./payment-account-logic";

const selectClass = "h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs";

/** Inputs for a provider's keys. Never filled from the server: keys are written, never read. */
function KeyInputs({ fields, values, onChange, prefix }) {
  return fields.map((field) => (
    <div key={field.name} className="grid gap-1.5">
      <Label htmlFor={`${prefix}-${field.name}`}>
        {field.label}
        {!field.required && <span className="ml-1 font-normal text-muted-foreground">(optional)</span>}
      </Label>
      <Input
        id={`${prefix}-${field.name}`}
        type="password"
        autoComplete="off"
        spellCheck={false}
        value={values[field.name] ?? ""}
        onChange={(e) => onChange({ ...values, [field.name]: e.target.value })}
        aria-describedby={`${prefix}-${field.name}-hint`}
      />
      <p id={`${prefix}-${field.name}-hint`} className="text-xs text-muted-foreground">
        {field.help}
      </p>
    </div>
  ));
}

/** The owner's own password, asked again before any key is accepted. */
function PasswordInput({ id, value, onChange }) {
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>Your password</Label>
      <Input
        id={id}
        type="password"
        autoComplete="current-password"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        aria-describedby={`${id}-hint`}
      />
      <p id={`${id}-hint`} className="text-xs text-muted-foreground">
        Asked again because these keys decide where your customers&apos; money goes.
      </p>
    </div>
  );
}

function Connect({ choices, onDone }) {
  const [provider, setProvider] = useState(choices[0]?.code ?? "");
  const chosen = choices.find((p) => p.code === provider) ?? choices[0];
  const [mode, setMode] = useState(chosen?.modes[0] ?? "test");
  const [values, setValues] = useState({});
  const [password, setPassword] = useState("");
  const [useServer, setUseServer] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const modes = chosen?.modes ?? [];
  const serverKey = chosen?.server_key_mode ?? null;
  const pickedMode = modes.includes(mode) ? mode : modes[0];

  async function submit(event) {
    event.preventDefault();
    const viaServer = useServer && serverKey;
    const { problem, credentials } = viaServer ? {} : keysBody(chosen.key_fields, values);
    if (problem) return setError(problem);
    if (!password) return setError("Enter your password.");
    setBusy(true);
    try {
      const account = await api.post(
        "/api/v1/payment-accounts",
        viaServer
          ? { provider: chosen.code, use_server_key: true, password }
          : { provider: chosen.code, mode: pickedMode, credentials, password },
      );
      setValues({});
      setPassword("");
      setError("");
      // Check the keys at once, so the owner sees whether they work.
      await api.post(`/api/v1/payment-accounts/${account.id}/check`).catch(() => null);
      onDone();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (!chosen) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Connect a payment account</CardTitle>
        <CardDescription>
          Your own account with the provider: payments go straight to you. Only the owner can do this. The keys are
          saved encrypted and never shown again.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form className="grid max-w-md gap-3" onSubmit={submit} aria-label="Connect a payment account">
          <div className="grid gap-1.5">
            <Label htmlFor="pa-provider">Provider</Label>
            <select
              id="pa-provider"
              className={selectClass}
              value={chosen.code}
              onChange={(e) => {
                setProvider(e.target.value);
                setValues({});
                setUseServer(false);
              }}
            >
              {choices.map((p) => (
                <option key={p.code} value={p.code}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="pa-mode">Mode</Label>
            <select id="pa-mode" className={selectClass} value={pickedMode} onChange={(e) => setMode(e.target.value)}>
              {modes.map((m) => (
                <option key={m} value={m}>
                  {MODE_LABELS[m] ?? m}
                </option>
              ))}
            </select>
            {!chosen.modes.includes("live") && (
              <p className="text-xs text-muted-foreground">Live mode is not available on this server yet.</p>
            )}
          </div>
          {serverKey && (
            <label className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-1"
                checked={useServer}
                onChange={(e) => setUseServer(e.target.checked)}
              />
              <span>
                Use this server&apos;s own {serverKey} key. It is set by whoever runs the server, so there is nothing to
                type.
              </span>
            </label>
          )}
          {!(useServer && serverKey) && (
            <>
              <KeyInputs fields={chosen.key_fields} values={values} onChange={setValues} prefix="pa-new" />
              <p className="text-xs text-muted-foreground">
                Where the provider offers one, use a restricted key that can take payments but not move money out, and
                never share it by message or screenshot.
              </p>
            </>
          )}
          <PasswordInput id="pa-new-password" value={password} onChange={setPassword} />
          <FormError>{error}</FormError>
          <div>
            <Button type="submit" disabled={busy}>
              {busy ? "Connecting…" : "Connect"}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function AccountCard({ account, fields, onChanged }) {
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [replacing, setReplacing] = useState(false);
  const [values, setValues] = useState({});
  const [password, setPassword] = useState("");
  const [copied, setCopied] = useState(false);
  // In the desktop app the page is app://acpos; the server is the one it was connected to.
  const pageOrigin =
    typeof window === "undefined" ? "" : (globalThis.acposDesktop?.serverOrigin ?? window.location.origin);
  const url = webhookUrl(account.webhook_path, API_BASE_URL, pageOrigin);
  const warning = webhookWarning(url);

  async function run(name, call) {
    setBusy(name);
    try {
      await call();
      setError("");
      onChanged();
      return true;
    } catch (err) {
      setError(errorMessage(err));
      return false;
    } finally {
      setBusy("");
    }
  }

  async function replace(event) {
    event.preventDefault();
    const { problem, credentials } = keysBody(fields, values);
    if (problem) return setError(problem);
    if (!password) return setError("Enter your password.");
    const ok = await run("keys", async () => {
      await api.patch(`/api/v1/payment-accounts/${account.id}`, { credentials, password });
      await api.post(`/api/v1/payment-accounts/${account.id}/check`).catch(() => null);
    });
    if (ok) {
      setValues({});
      setPassword("");
      setReplacing(false);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  const active = account.status === "active";
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          {account.provider_name}, {MODE_LABELS[account.mode] ?? account.mode}
        </CardTitle>
        <CardDescription>
          {STATUS_LABELS[account.status] ?? account.status},{" "}
          {account.key_source === "server" ? "using this server's own key" : `key ${account.credentials_hint}`}
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        <p className={`text-sm ${account.last_check_ok === false ? "text-destructive" : ""}`}>{checkLine(account)}</p>
        <div className="grid gap-1.5">
          <Label htmlFor={`wh-${account.id}`}>Webhook address</Label>
          <div className="flex gap-2">
            <Input id={`wh-${account.id}`} readOnly value={url} onFocus={(e) => e.target.select()} />
            <Button type="button" variant="outline" onClick={copy}>
              {copied ? "Copied" : "Copy"}
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">
            Paste it into the provider&apos;s dashboard as the webhook URL. A webhook only prompts the server to check:
            a payment counts only when the server&apos;s own check with the provider confirms it.
          </p>
          {warning && <p className="text-xs text-warning">{warning}</p>}
        </div>
        <FormError>{error}</FormError>
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="outline"
            disabled={!!busy}
            onClick={() => run("check", () => api.post(`/api/v1/payment-accounts/${account.id}/check`))}
          >
            {busy === "check" ? "Checking…" : "Check the keys"}
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={!!busy}
            onClick={() =>
              run("status", () =>
                api.patch(`/api/v1/payment-accounts/${account.id}`, { status: active ? "disabled" : "active" }),
              )
            }
          >
            {active ? "Turn off" : "Turn on"}
          </Button>
          {account.key_source !== "server" && (
            <Button type="button" variant="ghost" disabled={!!busy} onClick={() => setReplacing((r) => !r)}>
              Replace the keys
            </Button>
          )}
        </div>
        {active ? null : (
          <p className="text-xs text-muted-foreground">
            Turned off: tills cannot ask for new payments. Payments already asked for still finish.
          </p>
        )}
        {replacing && (
          <form className="grid max-w-md gap-3 border-t pt-3" onSubmit={replace} aria-label="Replace the keys">
            <KeyInputs fields={fields} values={values} onChange={setValues} prefix={`pa-${account.id}`} />
            <PasswordInput id={`pa-${account.id}-password`} value={password} onChange={setPassword} />
            <div>
              <Button type="submit" disabled={!!busy}>
                {busy === "keys" ? "Saving…" : "Save the new keys"}
              </Button>
            </div>
          </form>
        )}
      </CardContent>
    </Card>
  );
}

/**
 * Payment account (step 6.3): the owner connects the business's own provider account, checks
 * the keys and copies the webhook address. Keys are written, never shown again.
 */
export function PaymentAccount() {
  const { online } = useSync();
  const [accounts, setAccounts] = useState(null);
  const [providers, setProviders] = useState([]);
  const [error, setError] = useState("");
  const [changed, setChanged] = useState(0);
  const refresh = useCallback(() => setChanged((n) => n + 1), []);

  useEffect(() => {
    if (!online) return undefined;
    let cancelled = false;
    Promise.all([api.get("/api/v1/payment-accounts"), api.get("/api/v1/payment-accounts/providers")]).then(
      ([list, offered]) => {
        if (cancelled) return;
        setAccounts(list);
        setProviders(offered);
        setError("");
      },
      (err) => !cancelled && setError(errorMessage(err)),
    );
    return () => {
      cancelled = true;
    };
  }, [online, changed]);

  const choices = choicesLeft(providers, accounts);
  const fieldsFor = (code) => providers.find((p) => p.code === code)?.key_fields ?? [];
  return (
    <section className="grid gap-4">
      <div>
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Payment account</h1>
        <p className="max-w-2xl text-sm text-muted-foreground">
          Connect your own account with a payment provider so tills can ask customers to pay by mobile money. A sale
          never waits on the provider: if it cannot be reached, the cashier takes the payment another way.
        </p>
      </div>
      {!online && <p className="text-sm text-muted-foreground">Connect to the internet to manage the account.</p>}
      <FormError>{error}</FormError>
      {accounts === null && online && !error && <SkeletonCard lines={4} />}
      {accounts?.length === 0 && <p className="text-sm">No payment account is connected yet.</p>}
      {accounts?.map((account) => (
        <AccountCard key={account.id} account={account} fields={fieldsFor(account.provider)} onChanged={refresh} />
      ))}
      {accounts && choices.length > 0 && <Connect key={choices.map((c) => c.code).join()} choices={choices} onDone={refresh} />}
    </section>
  );
}
