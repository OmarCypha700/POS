"use client";

import { Bell, X } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { useSync } from "@/features/sync/sync-provider";

import { addEvent, ago, isCleared, noticeItems, pruneCleared, unreadCount } from "./notifications-logic";

const STORE_KEY = "pos.notifications.v1";
const TOAST_MS = 6000;
const MAX_TOASTS = 3;

const Notifications = createContext(null);

/** `notify({ title, body, tone })` shows a toast and keeps it in the bell. Outside the
 * provider it does nothing, so a screen can call it without caring where it is shown. */
export function useNotify() {
  return useContext(Notifications)?.notify ?? noop;
}
function noop() {}

function load() {
  try {
    const saved = JSON.parse(window.localStorage.getItem(STORE_KEY) ?? "{}");
    return { cleared: saved.cleared ?? {}, events: saved.events ?? [] };
  } catch {
    return { cleared: {}, events: [] };
  }
}

/** Toasts for what just happened, the bell for what happened lately, and the clearing of
 * notices. Kept on this device only; the notices themselves come from the server. */
export function NotificationsProvider({ children }) {
  const { till } = useSync();
  const [store, setStore] = useState(() => (typeof window === "undefined" ? { cleared: {}, events: [] } : load()));
  const [toasts, setToasts] = useState([]);
  const idRef = useRef(0);

  useEffect(() => {
    try {
      window.localStorage.setItem(STORE_KEY, JSON.stringify(store));
    } catch {
      /* private mode or full: the bell still works this session */
    }
  }, [store]);

  const notices = useMemo(() => noticeItems(till.context), [till.context]);
  const visibleNotices = useMemo(
    () => notices.filter((n) => !isCleared(store.cleared, n)),
    [notices, store.cleared],
  );

  const notify = useCallback(({ title, body = "", tone = "info", toast = true }) => {
    idRef.current += 1;
    const event = { id: `${Date.now()}-${idRef.current}`, title, body, tone, at: Date.now(), read: false };
    setStore((s) => ({ ...s, events: addEvent(s.events, event) }));
    if (toast) setToasts((list) => [...list, event].slice(-MAX_TOASTS));
  }, []);

  const closeToast = useCallback((id) => setToasts((list) => list.filter((t) => t.id !== id)), []);
  const clearNotice = useCallback(
    (item) => setStore((s) => ({ ...s, cleared: { ...pruneCleared(s.cleared, notices.map((n) => n.id)), [item.id]: Date.now() } })),
    [notices],
  );
  const clearEvent = useCallback(
    (id) => setStore((s) => ({ ...s, events: s.events.filter((e) => e.id !== id) })),
    [],
  );
  const clearAll = useCallback(
    () =>
      setStore((s) => ({
        cleared: { ...s.cleared, ...Object.fromEntries(visibleNotices.map((n) => [n.id, Date.now()])) },
        events: [],
      })),
    [visibleNotices],
  );
  const markRead = useCallback(
    () => setStore((s) => (s.events.some((e) => !e.read) ? { ...s, events: s.events.map((e) => ({ ...e, read: true })) } : s)),
    [],
  );

  const value = useMemo(
    () => ({ notify, toasts, closeToast, events: store.events, notices: visibleNotices, clearNotice, clearEvent, clearAll, markRead }),
    [notify, toasts, closeToast, store.events, visibleNotices, clearNotice, clearEvent, clearAll, markRead],
  );
  return (
    <Notifications.Provider value={value}>
      {children}
      <Toaster />
    </Notifications.Provider>
  );
}

function useNotifications() {
  const value = useContext(Notifications);
  if (!value) throw new Error("NotificationsProvider is missing");
  return value;
}

const TONE = {
  info: "border-border",
  success: "border-success/40",
  warning: "border-highlight/50",
  alert: "border-destructive/40",
};

/** True while a modal <dialog> is open: a toast would sit on top of it and take focus
 * from what the person is doing, so toasts wait (they stay in the bell). */
function useModalOpen() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const check = () => {
      try {
        setOpen(Boolean(document.querySelector("dialog:modal")));
      } catch {
        setOpen(false);
      }
    };
    check();
    const observer = new MutationObserver(check);
    observer.observe(document.body, { subtree: true, attributes: true, attributeFilter: ["open"], childList: true });
    return () => observer.disconnect();
  }, []);
  return open;
}

/** The toasts: one manual popover (top layer, so above every sticky bar), in a labelled
 * region. They stay until closed or their time runs out; hovering or focusing one holds it. */
function Toaster() {
  const { toasts, closeToast } = useNotifications();
  const modalOpen = useModalOpen();
  const ref = useRef(null);
  const shown = toasts.length > 0 && !modalOpen;

  useEffect(() => {
    const el = ref.current;
    if (!el || typeof el.showPopover !== "function") return;
    const open = el.matches(":popover-open");
    if (shown && !open) el.showPopover();
    if (!shown && open) el.hidePopover();
  }, [shown]);

  // Say new toasts out loud once, where the browser can; otherwise each toast is a status.
  const announces = typeof document !== "undefined" && typeof document.ariaNotify === "function";
  const announced = useRef(new Set());
  useEffect(() => {
    if (!announces) return;
    for (const t of toasts) {
      if (announced.current.has(t.id)) continue;
      announced.current.add(t.id);
      document.ariaNotify(`${t.title}${t.body ? `. ${t.body}` : ""}`, { priority: t.tone === "alert" ? "high" : "normal" });
    }
  }, [toasts, announces]);

  return (
    <div
      ref={ref}
      popover="manual"
      role="region"
      aria-label="Notifications"
      className="no-print fixed inset-auto top-16 right-3 m-0 w-[min(24rem,calc(100vw-1.5rem))] gap-2 border-0 bg-transparent p-0 text-foreground [&:popover-open]:grid"
    >
      {toasts.map((toast) => (
        <Toast key={toast.id} toast={toast} onClose={closeToast} announced={announces} />
      ))}
    </div>
  );
}

function Toast({ toast, onClose, announced }) {
  const [held, setHeld] = useState(false);
  const autoClose = toast.tone !== "alert"; // a problem stays until someone has read it
  useEffect(() => {
    if (!autoClose || held) return undefined;
    const timer = setTimeout(() => onClose(toast.id), TOAST_MS);
    return () => clearTimeout(timer);
  }, [autoClose, held, onClose, toast.id]);

  return (
    <div
      role={announced ? undefined : "status"}
      onMouseEnter={() => setHeld(true)}
      onMouseLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)}
      onBlur={() => setHeld(false)}
      className={`flex items-start gap-2 rounded-xl border bg-card p-3 text-sm shadow-lg ${TONE[toast.tone] ?? TONE.info}`}
    >
      <div className="grid min-w-0 flex-1 gap-0.5">
        <p className="font-medium">{toast.title}</p>
        {toast.body && <p className="text-muted-foreground">{toast.body}</p>}
      </div>
      <button
        type="button"
        aria-label={`Close: ${toast.title}`}
        onClick={() => onClose(toast.id)}
        className="-m-1.5 grid size-9 shrink-0 place-items-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/40 focus-visible:outline-none"
      >
        <X className="size-4" aria-hidden="true" />
      </button>
    </div>
  );
}

/** The bell in the header: a count, and a panel with what happened and what needs attention,
 * each of which can be cleared. */
export function NotificationBell() {
  const { events, notices, clearNotice, clearEvent, clearAll, markRead } = useNotifications();
  const unread = unreadCount(events, notices);
  const empty = events.length === 0 && notices.length === 0;
  const panelId = "notification-panel";
  return (
    <>
      <button
        type="button"
        popovertarget={panelId}
        aria-label={unread ? `Notifications, ${unread} new` : "Notifications"}
        className="relative grid size-10 shrink-0 place-items-center rounded-lg hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/40 focus-visible:outline-none"
      >
        <Bell className="size-5" aria-hidden="true" />
        {unread > 0 && (
          <span
            aria-hidden="true"
            className="absolute top-1 right-1 grid min-w-4 place-items-center rounded-full bg-highlight px-1 text-[0.625rem] leading-4 font-semibold text-highlight-foreground"
          >
            {unread > 9 ? "9+" : unread}
          </span>
        )}
      </button>
      <div
        id={panelId}
        popover="auto"
        aria-label="Notifications"
        onToggle={(e) => e.newState === "open" && markRead()}
        className="no-print fixed inset-auto top-14 right-3 m-0 max-h-[min(32rem,calc(100dvh-5rem))] w-[min(24rem,calc(100vw-1.5rem))] overflow-y-auto rounded-2xl border bg-card p-0 text-card-foreground shadow-xl [overscroll-behavior:contain] [&:popover-open]:grid"
      >
        <div className="flex items-center justify-between gap-2 border-b px-4 py-2">
          <h2 className="text-sm font-semibold">Notifications</h2>
          {!empty && (
            <Button type="button" size="sm" variant="ghost" onClick={clearAll}>
              Clear all
            </Button>
          )}
        </div>
        {empty ? (
          <p className="px-4 py-6 text-center text-sm text-muted-foreground">You are all caught up.</p>
        ) : (
          <ul className="divide-y" data-testid="notification-list">
            {notices.map((n) => (
              <Row key={n.id} tone={n.tone} title={n.title} body={n.text} onClear={() => clearNotice(n)} />
            ))}
            {events.map((e) => (
              <Row key={e.id} tone={e.tone} title={e.title} body={e.body} at={e.at} onClear={() => clearEvent(e.id)} />
            ))}
          </ul>
        )}
        <p className="border-t px-4 py-2 text-xs text-muted-foreground">
          Text message and email alerts will come later.
        </p>
      </div>
    </>
  );
}

function Row({ tone, title, body, at, onClear }) {
  return (
    <li className="flex items-start gap-2 px-4 py-3 text-sm">
      <span
        aria-hidden="true"
        className={`mt-1.5 size-2 shrink-0 rounded-full ${tone === "alert" ? "bg-destructive" : tone === "warning" ? "bg-highlight" : tone === "success" ? "bg-success" : "bg-muted-foreground"}`}
      />
      <div className="grid min-w-0 flex-1 gap-0.5">
        <p className="font-medium">
          {title}
          {at && <span className="ml-2 text-xs font-normal text-muted-foreground">{ago(at)}</span>}
        </p>
        {body && <p className="text-muted-foreground">{body}</p>}
      </div>
      <button
        type="button"
        aria-label={`Clear: ${title}`}
        onClick={onClear}
        className="-m-1.5 grid size-9 shrink-0 place-items-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/40 focus-visible:outline-none"
      >
        <X className="size-4" aria-hidden="true" />
      </button>
    </li>
  );
}

/** The notices on the page, each with a way to clear it. */
export function Notices() {
  const { notices, clearNotice } = useNotifications();
  return notices.map((n) => {
    const colours =
      n.tone === "alert"
        ? "border-destructive/30 bg-destructive/8 text-destructive"
        : n.tone === "warning"
          ? "border-highlight/50 bg-highlight/12 text-highlight-foreground dark:text-highlight"
          : "bg-muted/40";
    return (
      <div key={n.id} role="status" className={`no-print flex items-start gap-2 rounded-xl border px-4 py-3 text-sm ${colours}`}>
        <p className="min-w-0 flex-1">{n.text}</p>
        <button
          type="button"
          aria-label={`Clear this message: ${n.title}`}
          onClick={() => clearNotice(n)}
          className="-m-2 grid size-9 shrink-0 place-items-center rounded-lg hover:bg-foreground/10 focus-visible:ring-3 focus-visible:ring-ring/40 focus-visible:outline-none"
        >
          <X className="size-4" aria-hidden="true" />
        </button>
      </div>
    );
  });
}
