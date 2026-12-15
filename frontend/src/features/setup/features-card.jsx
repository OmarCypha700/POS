"use client";

import { useEffect, useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { auth } from "@/services/api/auth";
import { organisationApi } from "@/services/api/organisation";

import { featureRow, shiftsChoice, shiftsValue, suggestion } from "./features-logic";

/** Settings → Features (doc 27 §5.5): the modules of the business. Each change is saved at
 * once, and this till re-reads what it may show. */
export function FeaturesCard() {
  const { reloadTill } = useSync();
  const [features, setFeatures] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    organisationApi.getFeatures().then(
      (result) => !cancelled && setFeatures(result),
      (err) => !cancelled && setError(errorMessage(err)),
    );
    return () => {
      cancelled = true;
    };
  }, [version]);

  if (!features) return error ? <FormError>{error}</FormError> : null;

  async function save(changes) {
    setBusy(true);
    setError("");
    try {
      setFeatures(await organisationApi.setFeatures(changes));
      reloadTill();
      return true;
    } catch (err) {
      setError(errorMessage(err));
      setVersion((v) => v + 1); // show how things stand now
      return false;
    } finally {
      setBusy(false);
    }
  }

  const change = (key, choice) => save({ [key]: choice });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Features</CardTitle>
        <CardDescription>
          Use what your business needs. Turning a feature off hides it and keeps its records; turning
          it on brings them back. Other tills pick up a change at their next start.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <BusinessType features={features} busy={busy} onApply={save} />
        <ul className="divide-y" data-testid="features">
          {features.map((feature) => (
            <li key={feature.key} className="py-3 first:pt-0 last:pb-0" data-feature={feature.key}>
              {feature.key === "shifts" ? (
                <Shifts feature={feature} busy={busy} onChange={change} />
              ) : (
                <Switch feature={feature} busy={busy} onChange={change} />
              )}
            </li>
          ))}
        </ul>
        <FormError>{error}</FormError>
      </CardContent>
    </Card>
  );
}

/** The type of business. Choosing one changes no switch: it shows what that type would start
 * with, and the owner confirms (doc 27 §5.4). */
function BusinessType({ features, busy, onApply }) {
  const [types, setTypes] = useState([]);
  const [type, setType] = useState("");
  const [suggesting, setSuggesting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    Promise.all([auth.businessTypes(), organisationApi.getOrganisation()]).then(
      ([found, organisation]) => {
        if (!live) return;
        setTypes(found);
        setType(organisation.business_type);
      },
      (err) => live && setError(errorMessage(err)),
    );
    return () => {
      live = false;
    };
  }, []);

  if (!types.length) return <FormError>{error}</FormError>;

  async function choose(value) {
    setError("");
    try {
      await organisationApi.updateOrganisation({ business_type: value });
      setType(value);
      setSuggesting(true);
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  const chosen = types.find((t) => t.value === type);
  const suggested = suggesting && chosen ? suggestion(features, chosen.starts_off) : null;
  const names = (list) => list.map((f) => f.name).join(", ");

  return (
    <div className="mb-4 grid gap-2 border-b pb-4 text-sm">
      <Label htmlFor="business-type">Type of business</Label>
      <select
        id="business-type"
        value={type}
        disabled={busy}
        onChange={(e) => choose(e.target.value)}
        className="h-10 max-w-xs rounded-lg border bg-card pl-3 text-sm shadow-xs"
      >
        <option value="">Not set</option>
        {types.map((t) => (
          <option key={t.value} value={t.value}>
            {t.label}
          </option>
        ))}
      </select>
      {suggested && (
        <div role="status" className="grid gap-2 rounded-lg border p-3" data-testid="suggestion">
          {suggested.on.length + suggested.off.length === 0 ? (
            <p>Your switches already suit this type.</p>
          ) : (
            <>
              <p className="font-medium">Suggested for this type. Nothing changes until you confirm.</p>
              {suggested.off.length > 0 && <p>Turn off: {names(suggested.off)}</p>}
              {suggested.on.length > 0 && <p>Turn on: {names(suggested.on)}</p>}
            </>
          )}
          {suggested.kept.map((feature) => (
            <p key={feature.key} className="text-muted-foreground">
              {feature.name} stays on. {feature.blockers.join(" ")}
            </p>
          ))}
          {suggested.on.length + suggested.off.length > 0 && (
            <div className="flex flex-wrap gap-2">
              <Button type="button" disabled={busy}
                onClick={() => onApply(suggested.changes).then((saved) => saved && setSuggesting(false))}>
                Use these
              </Button>
              <Button type="button" variant="outline" onClick={() => setSuggesting(false)}>
                Keep as it is
              </Button>
            </div>
          )}
        </div>
      )}
      <FormError>{error}</FormError>
    </div>
  );
}

function Switch({ feature, busy, onChange }) {
  const row = featureRow(feature);
  const note = `feature-${feature.key}-note`;
  return (
    <label className="flex items-start gap-3 text-sm">
      <input
        type="checkbox"
        role="switch"
        className="mt-1 size-4 shrink-0"
        checked={row.checked}
        disabled={busy || row.disabled}
        aria-describedby={note}
        onChange={(e) => onChange(feature.key, e.target.checked)}
      />
      <span className="grid gap-0.5">
        <span className="font-medium">{feature.name}</span>
        <span id={note} className="text-muted-foreground">
          {feature.description}
          {row.note && <span className="block text-xs">{row.note}</span>}
        </span>
      </span>
    </label>
  );
}

/** Till shifts keep their three choices (step 4.1, doc 16 D3). */
function Shifts({ feature, busy, onChange }) {
  const value = shiftsValue(feature.choice);
  const options = [
    ["default", `Your plan's default (${feature.default_on ? "on" : "off"})`],
    ["on", "On: tills ask for the float and close with a count"],
    ["off", "Off: no shifts"],
  ];
  return (
    <fieldset className="grid gap-1.5 text-sm" disabled={busy}>
      <legend className="font-medium">{feature.name}</legend>
      <p className="text-muted-foreground" data-testid="shifts-state">
        {feature.description} Shifts are {feature.on ? "on" : "off"}.
      </p>
      {options.map(([option, label]) => (
        <label key={option} className="flex items-center gap-2">
          <input type="radio" name="use-shifts" value={option} checked={value === option}
            onChange={() => onChange("shifts", shiftsChoice(option))} />
          {label}
        </label>
      ))}
      {feature.on && <RequireShift />}
    </fieldset>
  );
}

/** With shifts on, whether a cash sale needs an open shift (on unless the owner turns it
 * off). Card and mobile money sales never need one. */
function RequireShift() {
  const { reloadTill } = useSync();
  const [value, setValue] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    organisationApi.getOrganisation().then(
      (org) => live && setValue(org.require_shift_for_cash),
      (err) => live && setError(errorMessage(err)),
    );
    return () => {
      live = false;
    };
  }, []);
  if (value === null) return error ? <FormError>{error}</FormError> : null;
  async function toggle(next) {
    setError("");
    try {
      const org = await organisationApi.updateOrganisation({ require_shift_for_cash: next });
      setValue(org.require_shift_for_cash);
      reloadTill();
    } catch (err) {
      setError(errorMessage(err));
    }
  }
  return (
    <div className="mt-2 border-t pt-2">
      <label className="flex items-start gap-3">
        <input type="checkbox" role="switch" className="mt-1 size-4 shrink-0" checked={value}
          aria-describedby="require-shift-note" onChange={(e) => toggle(e.target.checked)} />
        <span className="grid gap-0.5">
          <span className="font-medium">Cash sales need an open shift</span>
          <span id="require-shift-note" className="text-muted-foreground">
            A cash sale made with no shift open is in no drawer count, so a missing amount could not be caught.
            Card and mobile money sales are never held back. A sale made offline is still accepted when it
            syncs.
          </span>
        </span>
      </label>
      <FormError>{error}</FormError>
    </div>
  );
}
