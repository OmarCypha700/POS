"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { createCustomer, getCustomer, recordPayment } from "@/offline/customers/customers";
import { recordExpense } from "@/offline/expenses/expenses";
import { recordSale } from "@/offline/sales/record-sale";
import { createSyncEngine } from "@/offline/sync/engine";
import { startSyncScheduler } from "@/offline/sync/scheduler";
import { tenantRepository } from "@/offline/tenant";
import { auth } from "@/services/api/auth";
import { api } from "@/services/api/client";
import { sessionStore } from "@/services/api/session-store";

const SyncContext = createContext(null);

const TILL_CONTEXT_KEY = "till_context";

/** Who and where this device is, cached so the till also starts while offline. */
async function loadTillContext(repo) {
  try {
    const me = await auth.me();
    const context = {
      device_id: me.device.id,
      register_id: me.device.register_id,
      register_code: me.device.register_code,
      branch_id: me.device.branch_id,
      branch_code: me.device.branch_code,
      branch_name: me.device.branch_name ?? null,
      branch_address: me.device.branch_address ?? "",
      currency: me.organisation.currency,
      timezone: me.organisation.timezone,
      business_name: me.organisation.name,
      // Receipt details (step 3.6); cached so offline receipts show them too.
      business_phone: me.organisation.phone ?? "",
      business_tin: me.organisation.tin ?? "",
      receipt_footer: me.organisation.receipt_footer ?? "",
      user_name: me.user.display_name,
      permissions: me.permissions,
    };
    await repo.setMeta(TILL_CONTEXT_KEY, context);
    return { context, me };
  } catch (error) {
    const cached = await repo.getMeta(TILL_CONTEXT_KEY);
    if (cached && (error.status === 0 || error.status >= 500)) return { context: cached, me: null };
    throw error;
  }
}

function onlineNow() {
  return typeof navigator === "undefined" ? true : navigator.onLine;
}

/**
 * One sync engine and scheduler for the signed-in business, shared by every page.
 * Exposes status for the header and `sell()` for the till.
 */
export function SyncProvider({ children, onSignedOut }) {
  const tenantId = sessionStore.getSession()?.tenant_id;
  const repo = useMemo(() => (tenantId ? tenantRepository(tenantId) : null), [tenantId]);
  const engine = useMemo(() => (repo ? createSyncEngine({ api, repo }) : null), [repo]);
  const [scheduler, setScheduler] = useState(null);
  const [status, setStatus] = useState(null);
  const [online, setOnline] = useState(onlineNow);
  const [till, setTill] = useState({ loading: true });
  const [tillVersion, setTillVersion] = useState(0);

  useEffect(() => {
    if (!repo) return undefined;
    let cancelled = false;
    loadTillContext(repo).then(
      (result) => !cancelled && setTill({ loading: false, ...result }),
      (error) => {
        if (cancelled) return;
        if (error.status === 401) onSignedOut?.();
        else setTill({ loading: false, error });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [repo, onSignedOut, tillVersion]);

  useEffect(() => {
    if (!engine) return undefined;
    const refresh = () => engine.status().then(setStatus, () => {});
    const unsubscribe = engine.subscribe(refresh);
    const started = startSyncScheduler({ engine });
    // Keeps "oldest waiting N min" current between sync runs.
    const timer = setInterval(refresh, 15_000);
    const goOnline = () => setOnline(true);
    const goOffline = () => setOnline(false);
    window.addEventListener("online", goOnline);
    window.addEventListener("offline", goOffline);
    Promise.resolve().then(() => setScheduler(started));
    refresh();
    return () => {
      unsubscribe();
      started.stop();
      clearInterval(timer);
      window.removeEventListener("online", goOnline);
      window.removeEventListener("offline", goOffline);
    };
  }, [engine]);

  /** Who is signed in right now, not whoever's sign-in sends it later (ADR-050). */
  const tillContext = useCallback(
    () => ({ ...till.context, seller_membership_id: sessionStore.getSession()?.membership_id }),
    [till.context],
  );

  const saved = useCallback(() => {
    scheduler?.nudge();
    engine.status().then(setStatus, () => {});
  }, [scheduler, engine]);

  const sell = useCallback(
    async (cart, payments, customerId = null) => {
      const sale = await recordSale({ repo, context: tillContext(), cart, payments, customerId });
      saved();
      if (!customerId) return sale;
      // For the receipt: what the customer owes now, including this sale.
      const customer = await getCustomer(repo, customerId);
      return { ...sale, customer_owes: customer?.owed ?? null };
    },
    [repo, tillContext, saved],
  );

  const addCustomer = useCallback(
    async (fields) => {
      const result = await createCustomer({ repo, context: tillContext(), ...fields });
      saved();
      return result;
    },
    [repo, tillContext, saved],
  );

  const takePayment = useCallback(
    async (fields) => {
      const entry = await recordPayment({ repo, context: tillContext(), ...fields });
      saved();
      return entry;
    },
    [repo, tillContext, saved],
  );

  const addExpense = useCallback(
    async (fields) => {
      const expense = await recordExpense({ repo, context: tillContext(), ...fields });
      saved();
      return expense;
    },
    [repo, tillContext, saved],
  );

  const value = useMemo(
    () => ({
      repo,
      engine,
      status,
      online,
      till,
      sell,
      addCustomer,
      takePayment,
      addExpense,
      syncNow: () => engine?.syncNow().catch(() => {}),
      /** Re-read who/where this device is (e.g. after it was made a till). */
      reloadTill: () => setTillVersion((v) => v + 1),
    }),
    [repo, engine, status, online, till, sell, addCustomer, takePayment, addExpense],
  );
  return <SyncContext.Provider value={value}>{children}</SyncContext.Provider>;
}

export function useSync() {
  const value = useContext(SyncContext);
  if (!value) throw new Error("useSync must be used inside SyncProvider");
  return value;
}
