import {
  Skeleton,
  SkeletonCard,
  SkeletonFilters,
  SkeletonForm,
  SkeletonHeading,
  SkeletonList,
  SkeletonScreen,
  SkeletonStats,
  SkeletonTable,
  SkeletonTabs,
} from "@/components/skeleton";

/**
 * Whole-screen loading shapes, one per kind of page. Each mirrors the layout of the screens
 * that use it (heading and buttons, then filters, then the table or cards), so the page does
 * not jump when the real content replaces it. `buttons`, `tabs`, `filters`, `stats` and `rows`
 * match what the real screen shows.
 */

/** A list screen: heading (+ buttons), optional tabs, optional search/filters, then a table. */
export function TableScreenSkeleton({ buttons = 0, tabs = 0, filters = false, selects = 2, stats = 0, columns = 4, rows = 6 }) {
  return (
    <SkeletonScreen>
      <SkeletonHeading buttons={buttons} />
      {tabs > 0 && <SkeletonTabs count={tabs} />}
      {stats > 0 && <SkeletonStats count={stats} />}
      {filters && <SkeletonFilters selects={selects} />}
      <SkeletonTable rows={rows} columns={columns} />
    </SkeletonScreen>
  );
}

/** A screen made of stacked cards (settings, pricing, fees, labels, setup). */
export function CardsScreenSkeleton({ cards = 3, buttons = 0, lines = 3 }) {
  return (
    <SkeletonScreen>
      <SkeletonHeading buttons={buttons} />
      {Array.from({ length: cards }, (_, i) => (
        <SkeletonCard key={i} lines={lines} />
      ))}
    </SkeletonScreen>
  );
}

/** A screen that is one form in a card, with a table of earlier entries under it (expenses). */
export function FormTableScreenSkeleton({ fields = 4, rows = 4 }) {
  return (
    <SkeletonScreen>
      <SkeletonHeading />
      <SkeletonCard>
        <SkeletonForm fields={fields} className="max-w-lg" />
      </SkeletonCard>
      <SkeletonTable rows={rows} columns={4} />
    </SkeletonScreen>
  );
}

/** Today: heading, a scope switch, the figure tiles, a card of detail. */
export function TodayScreenSkeleton() {
  return (
    <SkeletonScreen>
      <SkeletonHeading />
      <SkeletonCard lines={0}>
        <div className="flex gap-2" aria-hidden="true">
          <Skeleton className="h-9 w-28 rounded-lg" />
          <Skeleton className="h-9 w-28 rounded-lg" />
        </div>
        <SkeletonStats count={4} />
        <div className="grid gap-5 border-t pt-4 sm:grid-cols-3">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      </SkeletonCard>
    </SkeletonScreen>
  );
}

/** Reports: heading with the download button, period filters, figure tiles, then the table. */
export function ReportScreenSkeleton({ withHeading = true }) {
  return (
    <SkeletonScreen>
      {withHeading && <SkeletonHeading buttons={1} />}
      {withHeading && <SkeletonFilters selects={2} />}
      <SkeletonStats count={4} />
      <SkeletonTable rows={5} columns={5} />
    </SkeletonScreen>
  );
}

/** Your profile: a card with a label/value list. */
export function ProfileScreenSkeleton() {
  return (
    <SkeletonScreen>
      <SkeletonHeading />
      <SkeletonCard lines={0}>
        <div className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-3">
          {Array.from({ length: 5 }, (_, i) => (
            <div key={i} className="contents">
              <Skeleton className="h-4 w-20" />
              <Skeleton className="h-4 w-48 max-w-full" />
            </div>
          ))}
        </div>
      </SkeletonCard>
    </SkeletonScreen>
  );
}

/** A record's page: breadcrumb, name and badges, a details card, then a table (customer, staff member, shift). */
export function DetailScreenSkeleton({ rows = 4 }) {
  return (
    <SkeletonScreen>
      <Skeleton className="h-4 w-48" />
      <SkeletonHeading />
      <div className="grid gap-4 md:grid-cols-2">
        <SkeletonCard lines={4} />
        <SkeletonCard lines={4} />
      </div>
      <SkeletonTable rows={rows} columns={4} />
    </SkeletonScreen>
  );
}

/** The till: search, category chips and product tiles, with the sale panel beside them. */
export function CheckoutScreenSkeleton() {
  return (
    <SkeletonScreen className="gap-5 md:grid-cols-[minmax(0,1fr)_22rem] xl:grid-cols-[minmax(0,1fr)_24rem]">
      <div className="grid min-w-0 content-start gap-3" aria-hidden="true">
        <Skeleton className="h-12 w-full rounded-xl" />
        <div className="flex gap-1.5 overflow-hidden">
          {[14, 20, 16, 24, 20].map((w, i) => (
            <Skeleton key={i} className="h-9 shrink-0 rounded-full pointer-coarse:h-11" style={{ width: `${w * 4}px` }} />
          ))}
        </div>
        <div className="grid grid-cols-[repeat(auto-fill,minmax(9.5rem,1fr))] gap-2.5">
          {Array.from({ length: 12 }, (_, i) => (
            <div key={i} className="grid min-h-24 content-between gap-3 rounded-2xl border bg-card p-3 shadow-card">
              <Skeleton className="h-4 w-4/5" />
              <div className="flex items-end justify-between gap-2">
                <Skeleton className="h-5 w-14" />
                <Skeleton className="h-4 w-12 rounded-full" />
              </div>
            </div>
          ))}
        </div>
      </div>
      <div aria-hidden="true" className="hidden content-start gap-3 rounded-2xl bg-card p-4 shadow-card ring-1 ring-border md:grid">
        <div className="flex items-center justify-between">
          <Skeleton className="h-6 w-28" />
          <Skeleton className="h-9 w-24 rounded-lg" />
        </div>
        <Skeleton className="h-10 w-full rounded-lg" />
        <div className="grid gap-3 py-2">
          {Array.from({ length: 3 }, (_, i) => (
            <div key={i} className="flex items-center justify-between gap-3">
              <div className="grid flex-1 gap-2">
                <Skeleton className="h-4 w-3/5" />
                <Skeleton className="h-3 w-1/3" />
              </div>
              <Skeleton className="h-9 w-24 rounded-lg" />
            </div>
          ))}
        </div>
        <Skeleton className="h-8 w-full" />
        <div className="grid grid-cols-2 gap-2">
          <Skeleton className="h-11 rounded-lg" />
          <Skeleton className="h-11 rounded-lg" />
          <Skeleton className="h-11 rounded-lg" />
          <Skeleton className="h-11 rounded-lg" />
        </div>
        <Skeleton className="h-12 w-full rounded-xl" />
      </div>
    </SkeletonScreen>
  );
}

/** Shown before the app itself has loaded: the top bar and a content area, no page-specific shape. */
export function AppSkeleton() {
  return (
    <SkeletonScreen className="gap-0">
      <div aria-hidden="true" className="flex h-14 items-center gap-3 border-b px-4">
        <Skeleton className="size-9 rounded-lg" />
        <Skeleton className="ml-auto h-8 w-24 rounded-full" />
        <Skeleton className="size-9 rounded-full" />
      </div>
      <div className="grid gap-4 p-4">
        <SkeletonHeading />
        <SkeletonStats count={4} />
        <SkeletonTable rows={4} columns={4} />
      </div>
    </SkeletonScreen>
  );
}

/** A short list under a heading (needs attention, registers, open flags). */
export function ListScreenSkeleton({ rows = 3, withHeading = true }) {
  return (
    <SkeletonScreen>
      {withHeading && <SkeletonHeading />}
      <SkeletonList rows={rows} />
    </SkeletonScreen>
  );
}
