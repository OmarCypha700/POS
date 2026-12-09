"use client";

import { useState } from "react";

/*
 * Small, dependency-free charts for the money screens. Geometry uses Number(); every figure a
 * person reads is formatted by the caller (`display`), so money stays exact on screen.
 * Marks follow the dataviz rules: thin bars, 4px rounded data ends, a 2px gap between fills,
 * text in text colours (never the series colour), and a table of the same figures nearby.
 */

const amount = (value) => Math.max(0, Number(value) || 0);

/** One headline figure. `tone="highlight"` is the marigold tile for the figure that matters most. */
export function StatTile({ label, value, sub, tone = "default", inset = false, testId }) {
  const highlight = tone === "highlight";
  // `inset` is for tiles that sit inside a card: a flat tinted panel, no second border or shadow.
  const surface = inset
    ? highlight ? "bg-highlight/15" : "bg-muted/60"
    : `border shadow-card ${highlight ? "border-highlight/45 bg-highlight/12" : "bg-card"}`;
  return (
    <div data-testid={testId} className={`grid content-start gap-1 rounded-2xl p-3.5 sm:p-4 ${surface}`}>
      <p className="text-[0.8125rem] text-muted-foreground">{label}</p>
      <p className="text-lg leading-tight font-semibold tracking-tight tabular-nums sm:text-2xl">{value}</p>
      {sub && <p className="text-xs text-muted-foreground">{sub}</p>}
    </div>
  );
}

export function StatGrid({ children, className = "" }) {
  return <div className={`grid grid-cols-2 gap-3 lg:grid-cols-4 ${className}`}>{children}</div>;
}

/**
 * Part of a whole, as one stacked bar with a legend that also carries each value and share.
 * `segments`: [{ key, label, value, display, color }] in a fixed order (colour follows the
 * entity, never its rank).
 */
export function ShareBar({ segments, label }) {
  const shown = segments.filter((s) => amount(s.value) > 0);
  const total = shown.reduce((sum, s) => sum + amount(s.value), 0);
  const [hover, setHover] = useState(null);
  if (!total) return null;
  const pct = (s) => Math.round((amount(s.value) / total) * 100);
  return (
    <figure className="grid gap-3">
      <figcaption className="text-sm font-medium">{label}</figcaption>
      <div className="flex h-3 w-full gap-[2px] overflow-hidden rounded-[4px]" aria-hidden="true">
        {shown.map((s) => (
          <div
            key={s.key}
            onMouseEnter={() => setHover(s.key)}
            onMouseLeave={() => setHover(null)}
            className="h-full transition-opacity first:rounded-l-[4px] last:rounded-r-[4px]"
            style={{
              width: `${(amount(s.value) / total) * 100}%`,
              background: s.color,
              opacity: hover && hover !== s.key ? 0.35 : 1,
            }}
          />
        ))}
      </div>
      <ul className="grid gap-x-6 gap-y-1.5 text-sm sm:grid-cols-2">
        {shown.map((s) => (
          <li
            key={s.key}
            onMouseEnter={() => setHover(s.key)}
            onMouseLeave={() => setHover(null)}
            className="flex items-center gap-2"
          >
            <span aria-hidden="true" className="size-2.5 shrink-0 rounded-[3px]" style={{ background: s.color }} />
            <span className="min-w-0 flex-1 truncate">{s.label}</span>
            <span className="tabular-nums">{s.display}</span>
            <span className="w-10 text-right text-xs text-muted-foreground tabular-nums">{pct(s)}%</span>
          </li>
        ))}
      </ul>
    </figure>
  );
}

/** A ranking: one bar per row, longest first, value written at the end of each row. */
export function BarList({ items, label, note }) {
  const max = Math.max(...items.map((i) => amount(i.value)), 0);
  if (!items.length || !max) return null;
  return (
    <figure className="grid gap-3">
      <figcaption className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="text-sm font-medium">{label}</span>
        {note && <span className="text-xs text-muted-foreground">{note}</span>}
      </figcaption>
      <ul className="grid gap-2">
        {items.map((item, i) => (
          <li key={`${item.label}-${i}`} className="group grid grid-cols-[minmax(0,9rem)_1fr_auto] items-center gap-3 text-sm sm:grid-cols-[minmax(0,13rem)_1fr_auto]">
            <span className="truncate" title={item.label}>
              {item.label}
            </span>
            <span className="h-2.5 rounded-r-[4px] bg-muted">
              <span
                className="block h-full rounded-r-[4px] bg-primary transition-[filter] group-hover:brightness-110"
                style={{ width: `${Math.max(1.5, (amount(item.value) / max) * 100)}%` }}
              />
            </span>
            <span className="text-right font-medium tabular-nums">{item.display}</span>
          </li>
        ))}
      </ul>
    </figure>
  );
}

/** Change over time: one column per day on a shared baseline, a tooltip on hover or focus. */
export function ColumnTrend({ points, label }) {
  const [active, setActive] = useState(null);
  const max = Math.max(...points.map((p) => amount(p.value)), 0);
  if (points.length < 2 || !max) return null;
  const peak = points.reduce((best, p) => (amount(p.value) > amount(best.value) ? p : best), points[0]);
  const current = active === null ? null : points[active];
  return (
    <figure className="grid gap-3">
      <figcaption className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="text-sm font-medium">{label}</span>
        <span className="text-xs text-muted-foreground" aria-live="polite">
          {current ? `${current.label}: ${current.display}` : `Highest ${peak.display} on ${peak.label}`}
        </span>
      </figcaption>
      <div className="relative">
        <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-0 border-t border-dashed border-border" />
        <div
          className="flex h-40 items-end gap-[2px] border-b border-border"
          onMouseLeave={() => setActive(null)}
          role="list"
          aria-label={label}
        >
          {points.map((p, i) => (
            <div
              key={p.label}
              role="listitem"
              tabIndex={0}
              aria-label={`${p.label}: ${p.display}`}
              onMouseEnter={() => setActive(i)}
              onFocus={() => setActive(i)}
              onBlur={() => setActive(null)}
              className="group relative flex h-full min-w-0 flex-1 items-end outline-none"
            >
              <span
                className={`block w-full rounded-t-[4px] transition-colors ${
                  active === i ? "bg-highlight" : "bg-primary group-focus-visible:bg-highlight"
                }`}
                style={{ height: `${Math.max(amount(p.value) > 0 ? 2 : 0, (amount(p.value) / max) * 100)}%` }}
              />
            </div>
          ))}
        </div>
      </div>
      <div className="flex justify-between text-xs text-muted-foreground" aria-hidden="true">
        <span>{points[0].label}</span>
        <span>{points.at(-1).label}</span>
      </div>
    </figure>
  );
}
