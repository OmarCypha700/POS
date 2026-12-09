"use client";

import { useCallback, useEffect, useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { forgetOfflineKey, offlineKeys } from "@/offline/approvals/offline-keys";
import { approvalsApi } from "@/services/api/approvals";

const ACTION_WORDS = { "sales.refund": "refunds", "sales.void": "voids", "sales.discount": "discounts" };

function until(iso) {
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function what(actions) {
  return actions.map((a) => ACTION_WORDS[a] ?? a).join(", ");
}

/**
 * Settings, on a till (step 4.5): managers who can approve here without internet. Works
 * offline (the list is on this till). A manager is added by approving once on this till with
 * their PIN while online; removing works offline here and tells the server when online.
 */
export function TillOfflineApprovers() {
  const { repo, online } = useSync();
  const [keys, setKeys] = useState(null);
  const [error, setError] = useState("");
  const load = useCallback(() => offlineKeys(repo).then(setKeys, () => setKeys([])), [repo]);

  useEffect(() => {
    load();
  }, [load]);

  async function remove(key) {
    setError("");
    try {
      if (online) await approvalsApi.revokeOfflineKey(key.id);
      await forgetOfflineKey(repo, key.id);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  if (keys === null) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Manager approvals without internet</CardTitle>
        <CardDescription>
          Managers who can approve on this till with their PIN when there is no internet. A manager is added for 7 days
          each time they approve here with their PIN while online.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-2 text-sm">
        {keys.length === 0 ? (
          <p className="text-muted-foreground">Nobody yet on this till.</p>
        ) : (
          <ul className="grid gap-2" aria-label="Managers who can approve offline here">
            {keys.map((key) => (
              <li key={key.id} className="flex flex-wrap items-center justify-between gap-2 border-b pb-2">
                <span>
                  <span className="font-medium">{key.name}</span>
                  <span className="block text-xs text-muted-foreground">
                    {what(key.actions)}, until {until(key.expires_at)}
                    {key.set_up_ms ? `, set up in ${(key.set_up_ms / 1000).toFixed(1)} s on this device` : ""}
                  </span>
                </span>
                <Button type="button" variant="outline" size="sm" onClick={() => remove(key)}>
                  Remove
                </Button>
              </li>
            ))}
          </ul>
        )}
        <FormError>{error}</FormError>
      </CardContent>
    </Card>
  );
}

/**
 * Approvals page (step 4.5): offline approval keys still usable. Managers who set the rules
 * see every till's; other approvers see their own. Removing one stops it working: anything a
 * till signs with it and sends later is flagged.
 */
export function OfflineKeys({ manages }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    approvalsApi.offlineKeys().then((r) => !cancelled && setRows(r), (err) => !cancelled && setError(errorMessage(err)));
    return () => {
      cancelled = true;
    };
  }, [version]);

  async function remove(id) {
    setError("");
    try {
      await approvalsApi.revokeOfflineKey(id);
      setVersion((v) => v + 1);
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Approving without internet</CardTitle>
        <CardDescription>
          {manages ? "Which managers can approve on which till without internet." : "Tills where you can approve without internet."}{" "}
          A key lasts 7 days and stops when the manager changes their PIN. Remove it if a till is lost.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-2 text-sm">
        {rows?.length === 0 && <p className="text-muted-foreground">None.</p>}
        {rows?.length > 0 && (
          <ul className="grid gap-2" aria-label="Offline approval keys">
            {rows.map((row) => (
              <li key={row.id} className="flex flex-wrap items-center justify-between gap-2 border-b pb-2">
                <span>
                  <span className="font-medium">{row.name}</span> on {row.register_name ?? row.device_name ?? "a till"}
                  <span className="block text-xs text-muted-foreground">
                    {what(row.actions)}, until {until(row.expires_at)}
                  </span>
                </span>
                <Button type="button" variant="outline" size="sm" onClick={() => remove(row.id)}>
                  Remove
                </Button>
              </li>
            ))}
          </ul>
        )}
        <FormError>{error}</FormError>
      </CardContent>
    </Card>
  );
}
