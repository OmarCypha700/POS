"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Boxes,
  Building2,
  ChartColumn,
  Clock,
  CreditCard,
  Landmark,
  LogOut,
  Menu,
  Package,
  Percent,
  ReceiptText,
  ScrollText,
  Settings,
  ShieldCheck,
  ShoppingCart,
  Sparkles,
  Sun,
  Tags,
  TriangleAlert,
  Truck,
  UserCog,
  Users,
  Wallet,
  X,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { MovedNotice } from "@/features/sync/moved-notice";
import { SyncIndicator } from "@/features/sync/sync-indicator";
import { SyncProvider, useSync } from "@/features/sync/sync-provider";
import { auth } from "@/services/api/auth";

import { BrandMark } from "@/components/brand-mark";
import { ThemeSwitch } from "@/components/theme-switch";

import { licenceNotice } from "./licence-notice";

/**
 * Navigation entries and the permissions that show them, grouped by the kind of work. The
 * server enforces every permission; hiding links only keeps the screen relevant (doc 05 §7).
 */
const NAV_GROUPS = [
  {
    label: "Sell",
    items: [
      { href: "/checkout/", label: "Checkout", icon: ShoppingCart, any: ["sales.sale.create"] },
      { href: "/sales/", label: "Sales", icon: ReceiptText, any: ["sales.sale.create", "sales.sale.view"] },
      {
        href: "/today/",
        label: "Today",
        icon: Sun,
        any: ["sales.sale.create", "reporting.summary.view", "expenses.expense.record"],
      },
      { href: "/customers/", label: "Customers", icon: Users, any: ["customers.customer.view"] },
      {
        href: "/shifts/",
        label: "Shifts",
        icon: Clock,
        any: ["cash_management.shift.view", "cash_management.shift.operate"],
      },
    ],
  },
  {
    label: "Stock",
    items: [
      {
        href: "/products/",
        label: "Products",
        icon: Package,
        any: ["catalogue.product.create", "catalogue.product.edit", "inventory.stock.adjust"],
      },
      {
        href: "/stock/",
        label: "Stock",
        icon: Boxes,
        any: ["inventory.stock.adjust", "inventory.transfer.send", "inventory.transfer.receive"],
      },
      { href: "/suppliers/", label: "Suppliers", icon: Truck, any: ["purchasing.supplier.view"] },
      { href: "/labels/", label: "Labels", icon: Tags, any: ["labels.label.print", "labels.template.manage"] },
      {
        href: "/pricing/",
        label: "Pricing assistant",
        icon: Sparkles,
        any: ["pricing.recommendation.run", "pricing.price_change.approve"],
      },
    ],
  },
  {
    label: "Money",
    items: [
      { href: "/reports/", label: "Reports", icon: ChartColumn, any: ["reporting.sales.view", "reporting.stock.view"] },
      { href: "/payments/", label: "Payments", icon: CreditCard, any: ["payments.reconciliation.view"] },
      { href: "/expenses/", label: "Expenses", icon: Wallet, any: ["expenses.expense.record", "expenses.expense.view"] },
      { href: "/fees/", label: "Payment fees", icon: Percent, any: ["pricing.fees.manage"] },
      { href: "/payment-account/", label: "Payment account", icon: Landmark, any: ["payments.account.manage"] },
    ],
  },
  {
    label: "Business",
    items: [
      { href: "/dashboard/", label: "Business", icon: Building2, any: ["organisations.organisation.view"] },
      { href: "/staff/", label: "Staff", icon: UserCog, any: ["access_control.member.view"] },
      {
        href: "/approvals/",
        label: "Approvals",
        icon: ShieldCheck,
        any: ["approvals.request.approve", "approvals.request.view"],
      },
      { href: "/audit/", label: "Audit log", icon: ScrollText, any: ["audit.event.view"] },
      // Everyone: the device check is useful on every till.
      { href: "/settings/", label: "Settings", icon: Settings, any: [] },
      { href: "/attention/", label: "Needs attention", icon: TriangleAlert, any: [], badge: "attention" },
    ],
  },
];

/** Layout for every signed-in page: sync engine, status line and navigation. */
export function SignedInShell({ children, wide = false }) {
  const router = useRouter();
  const signedIn = auth.isSignedIn();
  // Step 9.2 and 5.5: a session that may only choose a password, or only set up two-step
  // sign-in, goes to that page first.
  const passwordFirst = signedIn && auth.needsNewPassword();
  const setupFirst = signedIn && auth.needsTwoStepSetup();
  const toLogin = useCallback(() => router.replace("/login/"), [router]);

  useEffect(() => {
    if (!signedIn) toLogin();
    else if (passwordFirst) router.replace("/change-password/");
    else if (setupFirst) router.replace("/two-step-setup/");
  }, [signedIn, passwordFirst, setupFirst, toLogin, router]);

  if (!signedIn || passwordFirst || setupFirst) return null;
  return (
    <SyncProvider onSignedOut={toLogin}>
      <AppFrame wide={wide}>{children}</AppFrame>
    </SyncProvider>
  );
}

/** Sidebar on wide screens, a drawer behind a menu button on small ones. */
function AppFrame({ wide, children }) {
  const pathname = usePathname();
  // The drawer remembers the page it was opened on, so following a link closes it.
  const [openOn, setOpenOn] = useState(null);
  const open = openOn === pathname;
  const setOpen = (value) => setOpenOn(value ? pathname : null);
  const closeRef = useRef(null);
  useEffect(() => {
    if (!open) return;
    closeRef.current?.focus();
    const onKey = (event) => event.key === "Escape" && setOpenOn(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <div className="flex min-h-dvh flex-1">
      <aside className="no-print sticky top-0 hidden h-dvh w-64 shrink-0 lg:block">
        <Sidebar />
      </aside>

      {open && (
        <div className="no-print fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <button
            type="button"
            aria-label="Close menu"
            tabIndex={-1}
            className="absolute inset-0 animate-in bg-overlay fade-in-0"
            onClick={() => setOpen(false)}
          />
          <div className="absolute inset-y-0 left-0 w-[min(18rem,85vw)] animate-in shadow-lift duration-200 slide-in-from-left">
            <Sidebar
              closeButton={
                <button
                  ref={closeRef}
                  type="button"
                  onClick={() => setOpen(false)}
                  aria-label="Close menu"
                  className="grid size-9 place-items-center rounded-lg text-sidebar-muted hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
                >
                  <X className="size-5" />
                </button>
              }
            />
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="no-print sticky top-0 z-30 border-b bg-background">
          <div className={`mx-auto flex w-full items-center gap-2 px-4 py-2 sm:px-6 ${wide ? "max-w-7xl" : "max-w-4xl"}`}>
            <button
              type="button"
              onClick={() => setOpen(true)}
              aria-label="Open menu"
              aria-expanded={open}
              className="-ml-1 grid size-10 shrink-0 place-items-center rounded-lg hover:bg-accent lg:hidden"
            >
              <Menu className="size-5" />
            </button>
            <SyncIndicator />
          </div>
        </header>
        <main className={`mx-auto grid w-full content-start gap-5 px-4 py-5 sm:px-6 sm:py-7 ${wide ? "max-w-7xl" : "max-w-4xl"}`}>
          <MovedNotice />
          <LicenceNotice />
          {children}
        </main>
      </div>
    </div>
  );
}

/** Step 8.4: the licence notice for owners and managers (none while the licence is valid). */
function LicenceNotice() {
  const { till } = useSync();
  const notice = licenceNotice(till.context?.licence, till.context?.permissions);
  if (!notice) return null;
  const colours =
    notice.tone === "alert"
      ? "border-destructive/30 bg-destructive/8 text-destructive"
      : "border-highlight/50 bg-highlight/12 text-highlight-foreground dark:text-highlight";
  return (
    <p role="status" className={`no-print rounded-xl border px-4 py-3 text-sm ${colours}`}>
      {notice.text}
    </p>
  );
}

function Sidebar({ closeButton = null }) {
  const pathname = usePathname();
  const router = useRouter();
  const { till, engine, status } = useSync();

  async function signOut() {
    // Send what we can first. Anything left is sent at the next sign-in on this device and is
    // still credited to the person who made the sale (ADR-050).
    await engine?.syncNow().catch(() => {});
    const { waiting = 0 } = (await engine?.status()) ?? {};
    if (waiting > 0) {
      const ok = window.confirm(
        `${waiting} sale(s) could not be sent yet. They stay on this device and are sent at the next sign-in, still credited to you. Sign out?`,
      );
      if (!ok) return;
    }
    await auth.logout().catch(() => {});
    router.replace("/login/");
  }

  const permissions = till.context?.permissions;
  const allowed = (item) =>
    !permissions || item.any.length === 0 || item.any.some((p) => permissions.includes(p));
  const groups = NAV_GROUPS.map((group) => ({ ...group, items: group.items.filter(allowed) })).filter(
    (group) => group.items.length > 0,
  );
  const business = till.context?.business_name;
  const attention = status?.needsAttention ?? 0;

  return (
    <div className="flex h-full flex-col bg-sidebar text-sidebar-foreground">
      <div className="flex items-center gap-3 px-4 pt-5 pb-4">
        <BrandMark />
        <div className="min-w-0 flex-1">
          <p className="truncate font-heading text-[0.95rem] leading-tight font-semibold tracking-tight">
            {business || "Alfa Calix"}
          </p>
          <p className="text-xs text-sidebar-muted">Alfa Calix POS</p>
        </div>
        {closeButton}
      </div>

      <nav aria-label="Main" className="flex-1 overflow-y-auto px-3 pb-4 [scrollbar-width:thin]">
        {groups.map((group) => (
          <div key={group.label} className="mt-4 first:mt-1">
            <p className="px-3 pb-1.5 text-xs font-medium text-sidebar-muted">{group.label}</p>
            <ul className="grid gap-0.5">
              {group.items.map((item) => {
                const Icon = item.icon;
                const count = item.badge === "attention" ? attention : 0;
                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      aria-current={pathname === item.href ? "page" : undefined}
                      className="group/nav relative flex h-10 items-center gap-3 rounded-lg px-3 text-sm text-sidebar-foreground/80 transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:outline-sidebar-ring aria-[current=page]:bg-sidebar-accent aria-[current=page]:font-medium aria-[current=page]:text-sidebar-accent-foreground"
                    >
                      <span
                        aria-hidden="true"
                        className="absolute top-2 bottom-2 left-0 w-[3px] rounded-full bg-sidebar-primary opacity-0 transition-opacity group-aria-[current=page]/nav:opacity-100"
                      />
                      <Icon
                        aria-hidden="true"
                        className="size-[1.125rem] shrink-0 text-sidebar-muted transition-colors group-hover/nav:text-sidebar-accent-foreground group-aria-[current=page]/nav:text-sidebar-primary"
                      />
                      <span className="truncate">{item.label}</span>
                      {count > 0 && (
                        <span className="ml-auto rounded-full bg-destructive px-1.5 py-px text-[0.6875rem] font-semibold text-status-foreground tabular-nums">
                          {count}
                        </span>
                      )}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      <div className="grid gap-2 border-t border-sidebar-border p-3">
        <ThemeSwitch />
        <button
          type="button"
          onClick={signOut}
          className="flex h-10 w-full items-center gap-3 rounded-lg px-3 text-sm text-sidebar-foreground/80 transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
        >
          <LogOut aria-hidden="true" className="size-[1.125rem] text-sidebar-muted" />
          Sign out
        </button>
      </div>
    </div>
  );
}
