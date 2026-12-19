"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Boxes,
  Building2,
  ChartColumn,
  ChevronDown,
  Clock,
  CreditCard,
  Landmark,
  LogOut,
  Menu,
  Package,
  PanelLeftClose,
  PanelLeftOpen,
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

import { NotificationBell, Notices, NotificationsProvider } from "@/features/notifications/notifications";
import { MovedNotice } from "@/features/sync/moved-notice";
import { SyncIndicator } from "@/features/sync/sync-indicator";
import { SyncProvider, useSync } from "@/features/sync/sync-provider";
import { auth } from "@/services/api/auth";

import { BrandMark } from "@/components/brand-mark";
import { FormError } from "@/components/form-field";
import { SkeletonTable } from "@/components/skeleton";
import { Breadcrumbs } from "@/components/breadcrumbs";
import { ThemeSwitch } from "@/components/theme-switch";

import { navPath, pageTrail } from "./breadcrumb-logic";
import { groupBadgeCount, groupOfPath, openGroup, toggleGroup } from "./nav-logic";
import { useNavPrefs } from "./nav-preference";
import { PAGE_ACCESS, canOpen, firstAllowed, openToAll } from "./page-access";
import { ProfileMenu } from "./profile-menu";

/**
 * Navigation entries and the permissions that show them, grouped by the kind of work. The
 * server enforces every permission; hiding links only keeps the screen relevant (doc 05 §7).
 */
const NAV_GROUPS = [
  {
    label: "Sell",
    items: [
      { href: "/checkout/", label: "Checkout", icon: ShoppingCart, any: PAGE_ACCESS["/checkout/"] },
      { href: "/sales/", label: "Sales", icon: ReceiptText, any: PAGE_ACCESS["/sales/"] },
      {
        href: "/today/",
        label: "Today",
        icon: Sun,
        any: PAGE_ACCESS["/today/"],
      },
      { href: "/customers/", label: "Customers", icon: Users, any: PAGE_ACCESS["/customers/"] },
      {
        href: "/shifts/",
        label: "Shifts",
        icon: Clock,
        any: PAGE_ACCESS["/shifts/"],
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
        any: PAGE_ACCESS["/products/"],
      },
      {
        href: "/stock/",
        label: "Stock",
        icon: Boxes,
        any: PAGE_ACCESS["/stock/"],
      },
      { href: "/suppliers/", label: "Suppliers", icon: Truck, any: PAGE_ACCESS["/suppliers/"] },
      { href: "/labels/", label: "Labels", icon: Tags, any: PAGE_ACCESS["/labels/"] },
      {
        href: "/pricing/",
        label: "Pricing assistant",
        icon: Sparkles,
        any: PAGE_ACCESS["/pricing/"],
      },
    ],
  },
  {
    label: "Money",
    items: [
      { href: "/reports/", label: "Reports", icon: ChartColumn, any: PAGE_ACCESS["/reports/"] },
      { href: "/payments/", label: "Payments", icon: CreditCard, any: PAGE_ACCESS["/payments/"] },
      { href: "/expenses/", label: "Expenses", icon: Wallet, any: PAGE_ACCESS["/expenses/"] },
      { href: "/fees/", label: "Payment fees", icon: Percent, any: PAGE_ACCESS["/fees/"] },
      { href: "/payment-account/", label: "Payment account", icon: Landmark, any: PAGE_ACCESS["/payment-account/"] },
    ],
  },
  {
    label: "Business",
    items: [
      { href: "/dashboard/", label: "Business", icon: Building2, any: PAGE_ACCESS["/dashboard/"] },
      { href: "/staff/", label: "Staff", icon: UserCog, any: PAGE_ACCESS["/staff/"] },
      {
        href: "/approvals/",
        label: "Approvals",
        icon: ShieldCheck,
        any: PAGE_ACCESS["/approvals/"],
      },
      { href: "/audit/", label: "Audit log", icon: ScrollText, any: PAGE_ACCESS["/audit/"] },
      // Everyone: the device check is useful on every till.
      { href: "/settings/", label: "Settings", icon: Settings, any: PAGE_ACCESS["/settings/"] },
      { href: "/attention/", label: "Needs attention", icon: TriangleAlert, any: PAGE_ACCESS["/attention/"], badge: "attention" },
    ],
  },
];

/**
 * Layout for every signed-in page: sync engine, status line and navigation. `fill` gives the
 * page exactly the screen's height on wider screens, so its own panels scroll, not the page.
 */
export function SignedInShell({ children, wide = false, fill = false }) {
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
      <NotificationsProvider>
        <AppFrame wide={wide} fill={fill}>
          {children}
        </AppFrame>
      </NotificationsProvider>
    </SyncProvider>
  );
}

/** Sidebar on wide screens (full or icons only), a drawer behind a menu button on small ones. */
function AppFrame({ wide, fill, children }) {
  const pathname = usePathname();
  const [{ rail }, updateNav] = useNavPrefs();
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

  // Folding the sidebar away gives wide pages the room it took.
  const width = !wide ? "max-w-4xl" : rail ? "max-w-[96rem]" : "max-w-7xl";

  return (
    <div className={`flex min-h-dvh flex-1 ${fill ? "till:h-dvh till:flex-none" : ""}`}>
      <aside
        className={`no-print sticky top-0 hidden h-dvh shrink-0 transition-[width] duration-200 lg:block ${rail ? "w-[4.5rem]" : "w-64"}`}
      >
        <Sidebar rail={rail} onToggleRail={() => updateNav((p) => ({ ...p, rail: !p.rail }))} />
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

      <div className={`flex min-w-0 flex-1 flex-col ${fill ? "till:min-h-0" : ""}`}>
        <header className="no-print sticky top-0 z-30 border-b bg-background">
          <div className={`mx-auto flex w-full items-center gap-2 px-4 py-2 sm:px-6 ${width}`}>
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
            <div className="ml-auto flex items-center gap-1">
              <NotificationBell />
              <HeaderProfile />
            </div>
          </div>
        </header>
        <main
          className={`mx-auto grid w-full content-start gap-5 px-4 py-5 sm:px-6 sm:py-7 ${width} ${
            fill ? "till:flex till:min-h-0 till:flex-1 till:flex-col till:gap-4 till:overflow-y-auto till:py-4" : ""
          }`}
        >
          <Breadcrumbs items={pageTrail(pathname)} />
          <MovedNotice />
          <Notices />
          <PageGuard>{children}</PageGuard>
        </main>
      </div>
    </div>
  );
}

/**
 * Keeps a page's content off the screen unless this person may open it: nothing until the
 * permissions are known, then the page, or a move to one that is theirs. The till moves
 * people who cannot sell by itself, to where their work is.
 */
function PageGuard({ children }) {
  const pathname = usePathname();
  const router = useRouter();
  const { till } = useSync();
  const permissions = till.context?.permissions;
  const selfGuarded = openToAll(pathname) || navPath(pathname) === "/checkout/";
  const allowed = selfGuarded || canOpen(pathname, permissions);
  const elsewhere = !allowed && permissions ? firstAllowed(permissions) : null;

  useEffect(() => {
    if (elsewhere) router.replace(elsewhere);
  }, [elsewhere, router]);

  if (allowed) return children;
  if (till.error) return <FormError>Could not load this device&apos;s details.</FormError>;
  return <SkeletonTable rows={4} columns={3} />;
}

function HeaderProfile() {
  const signOut = useSignOut();
  return <ProfileMenu onSignOut={signOut} />;
}

/** Sign out, after sending what can be sent (the sidebar and the profile menu). */
function useSignOut() {
  const router = useRouter();
  const { engine } = useSync();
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
  return signOut;
}

function Sidebar({ closeButton = null, rail = false, onToggleRail = null }) {
  const pathname = usePathname();
  const current = navPath(pathname);
  const { till, status } = useSync();
  const [prefs, updateNav] = useNavPrefs();

  const signOut = useSignOut();

  const permissions = till.context?.permissions;
  // No menu until the permissions are known: never a moment with everything on it.
  const groups = permissions
    ? NAV_GROUPS.map((group) => ({ ...group, items: group.items.filter((item) => canOpen(item.href, permissions)) })).filter(
        (group) => group.items.length > 0,
      )
    : [];
  const business = till.context?.business_name;
  const attention = status?.needsAttention ?? 0;

  // Arriving on a page unfolds its group, so the current place is always on show.
  const activeGroup = groupOfPath(NAV_GROUPS, current);
  useEffect(() => {
    updateNav((p) => openGroup(p, activeGroup));
    // updateNav reads the saved choice itself; only a change of page matters here.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeGroup]);

  const RailIcon = rail ? PanelLeftOpen : PanelLeftClose;
  const railButton = onToggleRail && (
    <button
      type="button"
      onClick={onToggleRail}
      aria-label={rail ? "Expand sidebar" : "Collapse sidebar"}
      aria-expanded={!rail}
      title={rail ? "Expand sidebar" : "Collapse sidebar"}
      className="grid size-9 shrink-0 cursor-pointer place-items-center rounded-lg text-sidebar-muted hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:outline-sidebar-ring"
    >
      <RailIcon aria-hidden="true" className="size-5" />
    </button>
  );

  return (
    <div className="flex h-full flex-col bg-sidebar text-sidebar-foreground">
      {rail ? (
        <div className="grid justify-items-center gap-3 px-2 pt-5 pb-3">
          <BrandMark />
          {railButton}
        </div>
      ) : (
        <div className="flex items-center gap-3 px-4 pt-5 pb-4">
          <BrandMark />
          <div className="min-w-0 flex-1">
            <p className="truncate font-heading text-[0.95rem] leading-tight font-semibold tracking-tight">
              {business || "Alfa Calix"}
            </p>
            <p className="text-xs text-sidebar-muted">Alfa Calix POS</p>
          </div>
          {closeButton}
          {railButton}
        </div>
      )}

      <nav
        aria-label="Main"
        className={`flex-1 overflow-x-hidden overflow-y-auto pb-4 [scrollbar-width:thin] ${rail ? "px-2" : "px-3"}`}
      >
        {groups.map((group) => {
          // Icons only: every entry stays, groups are told apart by a rule.
          const open = rail || !prefs.closed.includes(group.label);
          const listId = `nav-${group.label.toLowerCase()}`;
          const waiting = open ? 0 : groupBadgeCount(group, attention);
          return (
            <div
              key={group.label}
              className={rail ? "mt-2 border-t border-sidebar-border pt-2 first:mt-0 first:border-t-0 first:pt-0" : "mt-2 first:mt-0"}
            >
              {!rail && (
                <button
                  type="button"
                  onClick={() => updateNav((p) => toggleGroup(p, group.label))}
                  aria-expanded={open}
                  aria-controls={listId}
                  className="flex h-8 w-full cursor-pointer items-center gap-2 rounded-lg px-3 text-xs font-medium text-sidebar-muted transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:outline-sidebar-ring"
                >
                  <span>{group.label}</span>
                  {waiting > 0 && <CountBadge count={waiting} />}
                  <ChevronDown
                    aria-hidden="true"
                    className={`ml-auto size-4 transition-transform ${open ? "" : "-rotate-90"}`}
                  />
                </button>
              )}
              <ul id={listId} hidden={!open} className={open ? "grid gap-0.5" : undefined} aria-label={group.label}>
                {group.items.map((item) => (
                  <NavItem
                    key={item.href}
                    item={item}
                    rail={rail}
                    active={current === item.href}
                    count={item.badge === "attention" ? attention : 0}
                  />
                ))}
              </ul>
            </div>
          );
        })}
      </nav>

      <div className={`grid gap-2 border-t border-sidebar-border ${rail ? "justify-items-center p-2" : "p-3"}`}>
        <ThemeSwitch compact={rail} />
        <button
          type="button"
          onClick={signOut}
          aria-label={rail ? "Sign out" : undefined}
          title={rail ? "Sign out" : undefined}
          className={`flex h-10 cursor-pointer items-center rounded-lg text-sm text-sidebar-foreground/80 transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground ${
            rail ? "w-10 justify-center" : "w-full gap-3 px-3"
          }`}
        >
          <LogOut aria-hidden="true" className="size-[1.125rem] text-sidebar-muted" />
          {!rail && "Sign out"}
        </button>
      </div>
    </div>
  );
}

function CountBadge({ count, className = "" }) {
  return (
    <span
      className={`rounded-full bg-destructive px-1.5 py-px text-[0.6875rem] font-semibold text-status-foreground tabular-nums ${className}`}
    >
      {count}
    </span>
  );
}

function NavItem({ item, rail, active, count }) {
  const Icon = item.icon;
  const name = count > 0 ? `${item.label}, ${count}` : item.label;
  return (
    <li>
      <Link
        href={item.href}
        aria-current={active ? "page" : undefined}
        aria-label={rail ? name : undefined}
        title={rail ? item.label : undefined}
        className={`group/nav relative flex h-10 items-center rounded-lg text-sm text-sidebar-foreground/80 transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:outline-sidebar-ring aria-[current=page]:bg-sidebar-accent aria-[current=page]:font-medium aria-[current=page]:text-sidebar-accent-foreground ${
          rail ? "justify-center" : "gap-3 px-3"
        }`}
      >
        <span
          aria-hidden="true"
          className="absolute top-2 bottom-2 left-0 w-[3px] rounded-full bg-sidebar-primary opacity-0 transition-opacity group-aria-[current=page]/nav:opacity-100"
        />
        <Icon
          aria-hidden="true"
          className="size-[1.125rem] shrink-0 text-sidebar-muted transition-colors group-hover/nav:text-sidebar-accent-foreground group-aria-[current=page]/nav:text-sidebar-primary"
        />
        {!rail && <span className="truncate">{item.label}</span>}
        {count > 0 && <CountBadge count={count} className={rail ? "absolute top-0 right-0.5" : "ml-auto"} />}
      </Link>
    </li>
  );
}
