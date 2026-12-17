"use client";

import { SkeletonList } from "@/components/skeleton";
import { useEffect, useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { errorMessage } from "@/lib/errors";
import { useSync } from "@/features/sync/sync-provider";
import { api } from "@/services/api/client";

/** Shown when this device is not a till yet: pick which register it is. Needs the internet
 * once; afterwards the device works offline as that till. */
export function ChooseRegister() {
  const { reloadTill, online } = useSync();
  const [registers, setRegisters] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.get("/api/v1/registers"), api.get("/api/v1/branches")]).then(
      ([registerPage, branchPage]) => {
        if (cancelled) return;
        // Register codes repeat across branches (each branch has an "R1"), so show the branch.
        const branchNames = new Map(branchPage.results.map((b) => [b.id, b.name]));
        setRegisters(
          registerPage.results
            .filter((r) => r.is_active)
            .map((r) => ({ ...r, branchName: branchNames.get(r.branch) ?? "" })),
        );
      },
      (err) => !cancelled && setError(errorMessage(err)),
    );
    return () => {
      cancelled = true;
    };
  }, []);

  async function choose(register) {
    setBusy(register.id);
    setError("");
    try {
      await api.post("/api/v1/devices/current/register", { register: register.id });
      reloadTill();
    } catch (err) {
      setError(errorMessage(err));
      setBusy(null);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Set up this device as a till</CardTitle>
        <CardDescription>
          Choose the register this device sells from. You only do this once
          {online ? "." : ", and it needs an internet connection."}
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-2">
        {registers === null && !error && <SkeletonList rows={2} />}
        {registers?.map((register) => (
          <Button
            key={register.id}
            variant="outline"
            className="justify-start"
            disabled={busy !== null}
            onClick={() => choose(register)}
          >
            {busy === register.id
              ? "Setting up…"
              : `${register.name} (${register.code}), ${register.branchName}`}
          </Button>
        ))}
        {registers?.length === 0 && (
          <p className="text-sm text-muted-foreground">No registers you can sell at.</p>
        )}
        <FormError>{error}</FormError>
      </CardContent>
    </Card>
  );
}
