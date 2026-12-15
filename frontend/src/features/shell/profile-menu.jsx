"use client";

import { CircleUser, Download, LogOut, Settings, User } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";

import { useSync } from "@/features/sync/sync-provider";
import { installState, installSteps, promptInstall, subscribeInstall } from "@/lib/install";

import { initials } from "./profile-logic";

/**
 * Who is signed in on this device, at the end of the top bar. Everything shown comes from the
 * till's cached details, so it works offline.
 */
export function ProfileMenu({ onSignOut }) {
  const { till } = useSync();
  const pathname = usePathname();
  // Remembers the page it was opened on, so following a link closes it.
  const [openOn, setOpenOn] = useState(null);
  const open = openOn === pathname;
  const box = useRef(null);
  const button = useRef(null);

  useEffect(() => {
    if (!open) return;
    const outside = (event) => !box.current.contains(event.target) && setOpenOn(null);
    const onKey = (event) => {
      if (event.key !== "Escape") return;
      setOpenOn(null);
      button.current.focus();
    };
    document.addEventListener("pointerdown", outside);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", outside);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const context = till.context ?? {};
  const name = context.user_name ?? "";
  const letters = initials(name);
  const contact = [context.user_email, context.user_phone].filter(Boolean);
  const place = [context.branch_name ?? context.branch_code, context.register_code].filter(Boolean).join(" · ");
  const row = "flex w-full items-center gap-2 rounded-md px-2 py-2 text-left hover:bg-accent";

  return (
    <div ref={box} className="relative ml-auto shrink-0">
      <button
        ref={button}
        type="button"
        onClick={() => setOpenOn(open ? null : pathname)}
        aria-expanded={open}
        aria-label={name ? `Your profile: ${name}` : "Your profile"}
        data-testid="profile-button"
        className="grid size-9 cursor-pointer place-items-center rounded-full bg-primary text-xs font-semibold text-primary-foreground hover:opacity-90"
      >
        {letters || <User aria-hidden="true" className="size-4" />}
      </button>
      {open && (
        <div
          className="absolute right-0 top-full z-40 mt-2 w-64 rounded-xl border bg-card p-2 text-sm shadow-lift"
          data-testid="profile-menu"
        >
          <div className="grid gap-0.5 px-2 py-1.5">
            <p className="truncate font-medium">{name || "Signed in"}</p>
            {contact.map((line) => (
              <p key={line} className="truncate text-xs text-muted-foreground">
                {line}
              </p>
            ))}
          </div>
          {(context.business_name || place) && (
            <div className="grid gap-0.5 border-t px-2 py-2 text-xs text-muted-foreground">
              {context.business_name && <p className="truncate">{context.business_name}</p>}
              {place && <p className="truncate">{place}</p>}
            </div>
          )}
          <div className="border-t pt-1">
            <Link href="/profile/" className={row} onClick={() => setOpenOn(null)}>
              <CircleUser aria-hidden="true" className="size-4" />
              Your profile
            </Link>
            <InstallApp className={row} />
            <Link href="/settings/" className={row} onClick={() => setOpenOn(null)}>
              <Settings aria-hidden="true" className="size-4" />
              Settings
            </Link>
            <button type="button" className={row} onClick={onSignOut}>
              <LogOut aria-hidden="true" className="size-4" />
              Sign out
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

/** Gone once the app is installed, and in the desktop app. */
function InstallApp({ className }) {
  const state = useSyncExternalStore(subscribeInstall, () => installState(), () => "installed");
  const [steps, setSteps] = useState("");
  if (state === "installed") return null;
  return (
    <>
      <button type="button" className={className}
        onClick={() => (state === "ready" ? promptInstall() : setSteps(installSteps(navigator.userAgent)))}>
        <Download aria-hidden="true" className="size-4" />
        Install app
      </button>
      {steps && (
        <p role="status" className="px-2 pb-2 text-xs text-muted-foreground">
          {steps}
        </p>
      )}
    </>
  );
}
