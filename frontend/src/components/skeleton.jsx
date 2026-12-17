import { cn } from "cn";

/**
 * Loading placeholders. Each screen composes these into the same shape as the content that
 * is coming, so the page does not jump when the data arrives. The wrapper announces "Loading"
 * once to a screen reader (the shapes themselves are hidden from it) and stops pulsing for
 * people who asked their device for less motion.
 */

/** One grey block. Size it with classes (`h-4 w-32`). */
export function Skeleton({ className, style }) {
  return <div aria-hidden="true" style={style} className={cn("animate-pulse rounded-md bg-muted motion-reduce:animate-none", className)} />;
}

/** Wrap a whole loading screen: marks it busy and gives assistive tech a single "Loading…". */
export function SkeletonScreen({ children, className, label = "Loading…" }) {
  return (
    <div role="status" aria-busy="true" className={cn("grid gap-4", className)}>
      <span className="sr-only">{label}</span>
      {children}
    </div>
  );
}

/** The page title (an h1 is text-2xl / 1.75rem) with optional buttons on the right. */
export function SkeletonHeading({ buttons = 0, className }) {
  return (
    <div className={cn("flex flex-wrap items-center gap-3", className)} aria-hidden="true">
      <Skeleton className="mr-auto h-8 w-44 sm:h-9" />
      {buttons > 0 && (
        <span className="flex w-full flex-wrap gap-2 sm:w-auto sm:flex-nowrap">
          {Array.from({ length: buttons }, (_, i) => (
            <Skeleton key={i} className="h-10 flex-1 rounded-lg sm:w-32 sm:flex-none" />
          ))}
        </span>
      )}
    </div>
  );
}

/** A row of tabs or pills. */
export function SkeletonTabs({ count = 2 }) {
  return (
    <div className="flex gap-2" aria-hidden="true">
      {Array.from({ length: count }, (_, i) => (
        <Skeleton key={i} className="h-10 w-28 rounded-lg" />
      ))}
    </div>
  );
}

/** A search box with filter selects beside it (the products / sales / audit toolbar). */
export function SkeletonFilters({ selects = 2 }) {
  return (
    <div className="grid grid-cols-2 gap-2 sm:flex" aria-hidden="true">
      <Skeleton className="col-span-2 h-10 rounded-lg sm:flex-1" />
      {Array.from({ length: selects }, (_, i) => (
        <Skeleton key={i} className="h-10 rounded-lg sm:w-44" />
      ))}
    </div>
  );
}

/**
 * A table: a header band, then rows. On a phone the real table shows stacked rows (name over
 * detail), so rows are two lines tall there and one line from `sm` up.
 */
export function SkeletonTable({ rows = 6, columns = 4, className }) {
  return (
    <div aria-hidden="true" className={cn("overflow-hidden rounded-xl border bg-card shadow-card", className)}>
      <div className="flex gap-4 border-b bg-muted/40 px-4 py-3">
        <Skeleton className="h-3.5 w-24" />
        {Array.from({ length: columns - 1 }, (_, i) => (
          <Skeleton key={i} className="hidden h-3.5 w-16 sm:block" />
        ))}
      </div>
      {Array.from({ length: rows }, (_, r) => (
        <div key={r} className="flex items-center gap-4 border-b px-4 py-3.5 last:border-b-0">
          <div className="grid flex-1 gap-2">
            <Skeleton className={cn("h-4", r % 3 === 0 ? "w-2/5" : r % 3 === 1 ? "w-1/2" : "w-1/3")} />
            <Skeleton className="h-3 w-24 sm:hidden" />
          </div>
          {Array.from({ length: columns - 1 }, (_, i) => (
            <Skeleton key={i} className="hidden h-4 w-16 sm:block" />
          ))}
          <Skeleton className="size-8 rounded-lg" />
        </div>
      ))}
    </div>
  );
}

/** The row of figure tiles at the top of Today, Reports and the dashboards. */
export function SkeletonStats({ count = 4 }) {
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4" aria-hidden="true">
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="grid content-start gap-2 rounded-2xl border bg-card p-3.5 shadow-card sm:p-4">
          <Skeleton className="h-3.5 w-20" />
          <Skeleton className="h-6 w-24 sm:h-8" />
          <Skeleton className="h-3 w-28" />
        </div>
      ))}
    </div>
  );
}

/** A card with a title and a few lines of text (settings sections, details). */
export function SkeletonCard({ lines = 3, className, children }) {
  return (
    <div aria-hidden="true" className={cn("grid gap-3 rounded-2xl bg-card p-5 shadow-card ring-1 ring-border", className)}>
      <Skeleton className="h-5 w-40" />
      {children ??
        Array.from({ length: lines }, (_, i) => <Skeleton key={i} className={cn("h-4", i === lines - 1 ? "w-2/3" : "w-full")} />)}
    </div>
  );
}

/** A form: labelled fields stacked, then a button. */
export function SkeletonForm({ fields = 3, className }) {
  return (
    <div aria-hidden="true" className={cn("grid max-w-md gap-4", className)}>
      {Array.from({ length: fields }, (_, i) => (
        <div key={i} className="grid gap-1.5">
          <Skeleton className="h-3.5 w-24" />
          <Skeleton className="h-10 w-full rounded-lg" />
        </div>
      ))}
      <Skeleton className="h-10 w-28 rounded-lg" />
    </div>
  );
}

/** A plain list of rows with an avatar-ish dot, for lists that are not tables. */
export function SkeletonList({ rows = 4 }) {
  return (
    <div aria-hidden="true" className="grid gap-2">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-3 rounded-xl border bg-card p-3 shadow-card">
          <Skeleton className="size-9 rounded-full" />
          <div className="grid flex-1 gap-2">
            <Skeleton className="h-4 w-1/2" />
            <Skeleton className="h-3 w-1/3" />
          </div>
        </div>
      ))}
    </div>
  );
}
