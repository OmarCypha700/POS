"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { createCustomer, getCustomer, recordPayment } from "@/offline/customers/customers";
import { recordExpense } from "@/offline/expenses/expenses";
import { clearHeld } from "@/offline/sales/held";
import { recordSale } from "@/offline/sales/record-sale";
import { pruneOfflineKeys } from "@/offline/approvals/offline-keys";
import { recordReversal } from "@/offline/sales/reverse-sale";
import { closeShift, openShift, recordCashMovement, recordDrawerOpening } from "@/offline/shifts/shifts";
import { createSyncEngine } from "@/offline/sync/engine";
import { startSyncScheduler } from "@/offline/sync/scheduler";
import { tenantRepository } from "@/offline/tenant";
import { syncDisplayProfile } from "@/features/customer-display/display-sync";
import { auth } from "@/services/api/auth";
import { api } from "@/services/api/client";
import { sessionStore } from "@/services/api/session-store";

const SyncContext = createContext(null);

const TILL_CONTEXT_KEY = "till_context";
// Step 5.7: how often an open app re-reads its rules (approval rules, discount limit,
// permissions), so a change reaches a till that is never reloaded. Sync now does it at once.
const TILL_REFRESH_MS = 5 * 60_000;

// Every page mounts its own provider, so the last answer is kept here: a change of page
// then starts from what this person may see, not from nothing. Never shown to anyone else.
let remembered = null; // { key, till }

const signInKey = () => {
  const session = sessionStore.getSession();
  return `${session?.tenant_id}:${session?.membership_id}`;
};

/** Who and where this device is, cached so the till also starts while offline. */
async function loadTillContext(repo) {
  const membershipId = sessionStore.getSession()?.membership_id;
  try {
    const me = await auth.me();
    // Step 9.4: null again if the move was undone, and on the new server.
    await repo.setMeta("moved_to", me.moved_to || null);
    const context = {
      // Whose permissions these are: a shared till must not give them to the next person.
      membership_id: membershipId,
      device_id: me.device.id,
      register_id: me.device.register_id,
      register_code: me.device.register_code,
      branch_id: me.device.branch_id,
      branch_code: me.device.branch_code,
      branch_name: me.device.branch_name ?? null,
      branch_address: me.device.branch_address ?? "",
      // Step 7.3: the till's receipt paper (58 or 80 mm), cached for offline printing.
      receipt_paper: me.device.receipt_paper ?? "80mm",
      currency: me.organisation.currency,
      timezone: me.organisation.timezone,
      business_name: me.organisation.name,
      // Receipt details (step 3.6); cached so offline receipts show them too.
      business_phone: me.organisation.phone ?? "",
      business_tin: me.organisation.tin ?? "",
      receipt_footer: me.organisation.receipt_footer ?? "",
      // Step 4.1: ask for a float before the first sale (doc 16 D3). Cached for offline.
      shifts_on: Boolean(me.organisation.shifts_on),
      // A cash sale needs an open shift (on unless the owner turns it off). An older server sends none.
      require_shift_for_cash: me.organisation.require_shift_for_cash ?? false,
      // Step M.1: modules the business turned off. An older server sends none.
      modules_off: me.organisation.modules_off ?? [],
      batches_on: me.organisation.batches_on === true,
      expiring_soon_days: me.organisation.expiring_soon_days ?? 90,
      expiry_notice: me.expiry_notice ?? null,
      user_name: me.user.display_name,
      user_email: me.user.email ?? null,
      user_phone: me.user.phone ?? null,
      permissions: me.permissions,
      // Step 4.3: the largest discount (%) allowed without approval; null = no limit. An
      // older server that sends no limits gets the safe answer: approval for any discount.
      // Step 5.2: with the discount rule off, no discount needs approval (the server agrees).
      discount_limit:
        me.approval_rules?.["sales.discount"]?.is_active === false
          ? null
          : me.limits
            ? (me.limits.discount_percent ?? null)
            : "0",
      // Step 4.4: when a void or refund needs approval (D4), cached for offline. Missing
      // (older server): the till asks for approval every time.
      approval_rules: me.approval_rules ?? null,
      // Step 6.3: whether this till may ask for payments through the provider, and how.
      payment_gateway: me.payment_gateway ?? null,
      // A change to the payment account in the last week, for owners (else null).
      payment_account_notice: me.payment_account_notice ?? null,
      // Step 8.4: the licence state ({state, plan, valid_until, grace_until}), or null where
      // licences don't apply. Cached, so the notice also shows offline.
      licence: me.licence ?? null,
    };
    await repo.setMeta(TILL_CONTEXT_KEY, context);
    // Step 29.4: keep this device's copy of the shop logo and promotions for the customer
    // screen. Only fetched when its version changed; never holds up starting the till.
    syncDisplayProfile(me.display_version);
    // Step 4.5: forget offline approval keys the server no longer lists for this till
    // (expired, removed, or the manager changed their PIN). An older server sends none.
    if (Array.isArray(me.offline_approvers)) await pruneOfflineKeys(repo, me.offline_approvers);
    return { context, me };
  } catch (error) {
    const cached = await repo.getMeta(TILL_CONTEXT_KEY);
    // One saved before it carried a name is accepted; the next online start replaces it.
    const theirs = cached && (!cached.membership_id || cached.membership_id === membershipId);
    if (theirs && (error.status === 0 || error.status >= 500)) return { context: cached, me: null };
    throw error;
  }
}

/** The desktop app's chosen server; null in a browser (step 9.4). */
function desktopServer() {
  return typeof window === "undefined" ? null : (window.acposDesktop?.serverOrigin ?? null);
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
  const engine = useMemo(() => (repo ? createSyncEngine({ api, repo, server: desktopServer() }) : null), [repo]);
  const [scheduler, setScheduler] = useState(null);
  const [status, setStatus] = useState(null);
  const [online, setOnline] = useState(onlineNow);
  const [till, setTill] = useState(() => (remembered?.key === signInKey() ? remembered.till : { loading: true }));
  const [tillVersion, setTillVersion] = useState(0);
  // Bumped after anything that changes the open shift's figures, so the shift bar refreshes.
  const [shiftVersion, setShiftVersion] = useState(0);

  useEffect(() => {
    if (!repo) return undefined;
    let cancelled = false;
    loadTillContext(repo).then(
      (result) => {
        if (cancelled) return;
        const loaded = { loading: false, ...result };
        remembered = { key: signInKey(), till: loaded };
        setTill(loaded);
        engine.status().then(setStatus, () => {}); // shows a move at once
      },
      (error) => {
        if (cancelled) return;
        if (error.status === 401) {
          remembered = null;
          onSignedOut?.();
        }
        // A failed refresh keeps the rules the till already has.
        else setTill((prev) => (prev.context ? prev : { loading: false, error }));
      },
    );
    return () => {
      cancelled = true;
    };
  }, [repo, engine, onSignedOut, tillVersion]);

  useEffect(() => {
    if (!repo) return undefined;
    const timer = setInterval(() => {
      if (onlineNow()) setTillVersion((v) => v + 1);
    }, TILL_REFRESH_MS);
    return () => clearInterval(timer);
  }, [repo]);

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
    setShiftVersion((v) => v + 1);
    engine.status().then(setStatus, () => {});
  }, [scheduler, engine]);

  const sell = useCallback(
    async (cart, payments, customerId = null, { saleDiscount = null, approvals = [], saleId } = {}) => {
      const sale = await recordSale({
        repo, context: tillContext(), cart, payments, customerId, saleDiscount, approvals,
        ...(saleId ? { saleId } : {}),
      });
      saved();
      if (!customerId) return sale;
      // For the receipt: what the customer owes now, including this sale.
      const customer = await getCustomer(repo, customerId);
      return { ...sale, customer_owes: customer?.owed ?? null };
    },
    [repo, tillContext, saved],
  );

  /** A void or a return (step 4.4). `sale` comes from returnableSale. */
  const reverse = useCallback(
    async (fields) => {
      const reversal = await recordReversal({ repo, context: tillContext(), ...fields });
      saved();
      if (!reversal.customer_id) return reversal;
      const customer = await getCustomer(repo, reversal.customer_id);
      return { ...reversal, customer_owes: customer?.owed ?? null };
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

  const startShift = useCallback(
    async (openingFloat) => {
      const shift = await openShift({ repo, context: tillContext(), openingFloat });
      saved();
      return shift;
    },
    [repo, tillContext, saved],
  );

  const moveCash = useCallback(
    async (fields) => {
      const movement = await recordCashMovement({ repo, context: tillContext(), ...fields });
      saved();
      return movement;
    },
    [repo, tillContext, saved],
  );

  /** Record a cash drawer opening, after the desktop app reported the drawer opened (step 7.5). */
  const drawerOpened = useCallback(
    async (fields) => {
      const opening = await recordDrawerOpening({ repo, context: tillContext(), ...fields });
      saved();
      return opening;
    },
    [repo, tillContext, saved],
  );

  const endShift = useCallback(
    async (fields) => {
      const shift = await closeShift({ repo, context: tillContext(), ...fields });
      // Held sales do not outlive the shift (D8); the close dialog warned about them.
      await clearHeld(repo, shift.register_id ?? tillContext().register_id);
      saved();
      return shift;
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
      reverse,
      addCustomer,
      takePayment,
      addExpense,
      startShift,
      moveCash,
      endShift,
      drawerOpened,
      shiftVersion,
      /** The Sync now button: retries straight away, without waiting out back-off, and
       * re-reads the till's rules (step 5.7). */
      syncNow: () => {
        setTillVersion((v) => v + 1);
        return engine?.syncNow({ retryNow: true }).catch(() => {});
      },
      /** Re-read who/where this device is (e.g. after it was made a till). */
      reloadTill: () => setTillVersion((v) => v + 1),
    }),
    [
      repo, engine, status, online, till, sell, reverse, addCustomer, takePayment, addExpense,
      startShift, moveCash, endShift, drawerOpened, shiftVersion,
    ],
  );
  return <SyncContext.Provider value={value}>{children}</SyncContext.Provider>;
}

export function useSync() {
  const value = useContext(SyncContext);
  if (!value) throw new Error("useSync must be used inside SyncProvider");
  return value;
}
