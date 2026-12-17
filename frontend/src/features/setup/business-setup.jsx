"use client";

import { CardsScreenSkeleton } from "@/components/skeleton-screens";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { FormError, FormField } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { errorMessage } from "@/lib/errors";
import { auth } from "@/services/api/auth";
import { organisationApi } from "@/services/api/organisation";


/** Business, branches and registers for the signed-in member (M1 setup screen). */
async function fetchSetup() {
  const [me, branches, registers, subscription] = await Promise.all([
    auth.me(),
    organisationApi.listBranches(),
    organisationApi.listRegisters().catch(() => []), // a stock clerk may not view registers
    organisationApi.getSubscription().catch(() => null), // not every role may view it
  ]);
  return { loading: false, me, branches, registers, subscription };
}

export function BusinessSetup() {
  const router = useRouter();
  const [state, setState] = useState({ loading: true });
  const [version, setVersion] = useState(0);
  const load = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    if (!auth.isSignedIn()) {
      router.replace("/login/");
      return undefined;
    }
    let cancelled = false;
    fetchSetup().then(
      (next) => !cancelled && setState(next),
      (err) => {
        if (cancelled) return;
        if (err.status === 401) router.replace("/login/");
        else setState({ loading: false, error: errorMessage(err) });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [router, version]);

  if (state.loading) return <CardsScreenSkeleton cards={2} />;
  if (state.error) return <FormError>{state.error}</FormError>;

  const { me, branches, registers, subscription } = state;
  const can = (code) => me.permissions.includes(code);

  return (
    <section className="grid gap-6">
      <header>
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">{me.organisation.name}</h1>
        <p className="text-sm text-muted-foreground">
          Signed in as {me.user.display_name}
          {subscription && <>, {subscription.plan_name}</>}
        </p>
      </header>

      {branches.map((branch) => (
        <BranchCard
          key={branch.id}
          branch={branch}
          registers={registers.filter((r) => r.branch === branch.id)}
          canAddRegister={can("organisations.register.create")}
          onChanged={load}
        />
      ))}

      {can("organisations.branch.create") && <AddBranchCard onChanged={load} />}
    </section>
  );
}

function BranchCard({ branch, registers, canAddRegister, onChanged }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{branch.name}</CardTitle>
        <CardDescription>Branch code {branch.code}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        <ul className="divide-y overflow-hidden rounded-xl border bg-card shadow-card">
          {registers.map((register) => (
            <li key={register.id} className="flex items-center justify-between px-3 py-2 text-sm">
              <span>{register.name}</span>
              <span className="text-muted-foreground">{register.code}</span>
            </li>
          ))}
          {registers.length === 0 && (
            <li className="px-3 py-2 text-sm text-muted-foreground">No registers yet.</li>
          )}
        </ul>
        {canAddRegister && (
          <InlineCreateForm
            idPrefix={`register-${branch.id}`}
            submitLabel="Add register"
            fields={[
              { name: "name", label: "Register name", placeholder: "Till 2" },
              { name: "code", label: "Code", placeholder: "R2" },
            ]}
            onSubmit={(values) => organisationApi.createRegister({ branch: branch.id, ...values })}
            onDone={onChanged}
          />
        )}
      </CardContent>
    </Card>
  );
}

function AddBranchCard({ onChanged }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Add a branch</CardTitle>
        <CardDescription>Another shop or location of the same business.</CardDescription>
      </CardHeader>
      <CardContent>
        <InlineCreateForm
          idPrefix="branch"
          submitLabel="Add branch"
          fields={[
            { name: "name", label: "Branch name", placeholder: "Kumasi" },
            { name: "code", label: "Code", placeholder: "KSI" },
          ]}
          onSubmit={organisationApi.createBranch}
          onDone={onChanged}
        />
      </CardContent>
    </Card>
  );
}

function InlineCreateForm({ idPrefix, fields, submitLabel, onSubmit, onDone }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function handle(event) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const values = Object.fromEntries(new FormData(formElement));
    setBusy(true);
    setError("");
    try {
      await onSubmit(values);
      formElement.reset();
      await onDone();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={handle} className="grid gap-3 sm:grid-cols-[1fr_8rem_auto] sm:items-end">
      {fields.map((field) => (
        <FormField
          key={field.name}
          id={`${idPrefix}-${field.name}`}
          name={field.name}
          label={field.label}
          placeholder={field.placeholder}
          required
        />
      ))}
      <Button type="submit" disabled={busy}>
        {busy ? "Saving…" : submitLabel}
      </Button>
      <div className="sm:col-span-3">
        <FormError>{error}</FormError>
      </div>
    </form>
  );
}
