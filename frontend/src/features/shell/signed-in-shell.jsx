"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect } from "react";

import { SyncIndicator } from "@/features/sync/sync-indicator";
import { SyncProvider, useSync } from "@/features/sync/sync-provider";
import { auth } from "@/services/api/auth";

/**
 * Navigation entries and the permissions that show them. The server enforces every
 * permission; hiding links only keeps the screen relevant (doc 05 §7).
 */
const NAV = [
  { href: "/checkout/", label: "Checkout", any: ["sales.sale.create"] },
  { href: "/sales/", label: "Sales", any: ["sales.sale.create", "sales.sale.view"] },
  {
    href: "/products/",
    label: "Products",
    any: ["catalogue.product.create", "catalogue.product.edit", "inventory.stock.adjust"],
  },
  { href: "/customers/", label: "Customers", any: ["customers.customer.view"] },
  { href: "/expenses/", label: "Expenses", any: ["expenses.expense.record", "expenses.expense.view"] },
  {
    href: "/today/",
    label: "Today",
    any: ["sales.sale.create", "reporting.summary.view", "expenses.expense.record"],
  },
  { href: "/dashboard/", label: "Business", any: ["organisations.organisation.view"] },
  {
    href: "/settings/",
    label: "Settings",
    any: [], // everyone: the device check is useful on every till
  },
  { href: "/attention/", label: "Needs attention", any: [] },
];

/** Layout for every signed-in page: sync engine, status line and navigation. */
export function SignedInShell({ children, wide = false }) {
  const router = useRouter();
  const signedIn = auth.isSignedIn();
  const toLogin = useCallback(() => router.replace("/login/"), [router]);

  useEffect(() => {
    if (!signedIn) toLogin();
  }, [signedIn, toLogin]);

  if (!signedIn) return null;
  return (
    <SyncProvider onSignedOut={toLogin}>
      <div className={`mx-auto grid w-full gap-4 p-4 sm:p-6 ${wide ? "max-w-6xl" : "max-w-3xl"}`}>
        <Navigation />
        <SyncIndicator />
        {children}
      </div>
    </SyncProvider>
  );
}

function Navigation() {
  const pathname = usePathname();
  const router = useRouter();
  const { till, engine } = useSync();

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
  const items = NAV.filter(
    (item) => !permissions || item.any.length === 0 || item.any.some((p) => permissions.includes(p)),
  );
  return (
    <nav aria-label="Main" className="no-print grid gap-1 text-sm sm:flex sm:flex-wrap sm:items-center sm:gap-x-4 sm:gap-y-1">
      <div className="flex items-center justify-between gap-2 sm:contents">
        {till.context?.business_name && (
          <span className="font-semibold sm:mr-2">{till.context.business_name}</span>
        )}
        <button type="button" onClick={signOut} className="underline-offset-4 hover:underline sm:order-last sm:ml-auto">
          Sign out
        </button>
      </div>
      <div className="-mx-4 flex gap-x-4 overflow-x-auto whitespace-nowrap px-4 py-1 sm:contents">
      {items.map((item) => (
        <Link
          key={item.href}
          href={item.href}
          aria-current={pathname === item.href ? "page" : undefined}
          className="underline-offset-4 hover:underline aria-[current=page]:font-semibold aria-[current=page]:underline"
        >
          {item.label}
        </Link>
      ))}
      </div>
    </nav>
  );
}
