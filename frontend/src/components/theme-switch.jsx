"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useSyncExternalStore } from "react";

import { getThemeChoice, setThemeChoice, subscribeTheme } from "@/lib/theme";

const OPTIONS = [
  { value: "light", label: "Light", hint: "Always light (the default)", Icon: Sun },
  { value: "dark", label: "Dark", hint: "Always dark", Icon: Moon },
  { value: "system", label: "Auto", hint: "Match this device", Icon: Monitor },
];

/**
 * Light (default) / Dark / Auto, for the dark sidebar. `compact` is one button for the
 * narrowed sidebar: each press moves to the next choice.
 */
export function ThemeSwitch({ compact = false }) {
  const choice = useSyncExternalStore(subscribeTheme, getThemeChoice, () => "light");
  if (compact) {
    const at = Math.max(0, OPTIONS.findIndex((o) => o.value === choice));
    const { label, Icon } = OPTIONS[at];
    const next = OPTIONS[(at + 1) % OPTIONS.length];
    const text = `Appearance: ${label}. Change to ${next.label}`;
    return (
      <button
        type="button"
        title={text}
        aria-label={text}
        onClick={() => setThemeChoice(next.value)}
        data-testid="theme-cycle"
        className="grid size-10 cursor-pointer place-items-center rounded-lg text-sidebar-muted transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
      >
        <Icon aria-hidden="true" className="size-[1.125rem]" />
      </button>
    );
  }
  return (
    <div role="group" aria-label="Appearance" className="grid grid-cols-3 gap-1 rounded-lg bg-sidebar-accent/60 p-1">
      {OPTIONS.map(({ value, label, hint, Icon }) => {
        const on = choice === value;
        return (
          <button
            key={value}
            type="button"
            title={hint}
            aria-pressed={on}
            onClick={() => setThemeChoice(value)}
            data-testid={`theme-${value}`}
            className={`flex h-8 items-center justify-center gap-1.5 rounded-md text-xs transition-colors ${
              on
                ? "bg-sidebar text-sidebar-foreground shadow-card"
                : "text-sidebar-muted hover:text-sidebar-foreground"
            }`}
          >
            <Icon aria-hidden="true" className="size-3.5" />
            {label}
          </button>
        );
      })}
    </div>
  );
}
