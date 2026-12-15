"use client";

import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight, MoreHorizontal } from "lucide-react";
import Link from "next/link";
import { Fragment, useCallback, useEffect, useRef, useState } from "react";

import { Button, buttonVariants } from "@/components/ui/button";

import { pageOf, sortRows, splitActions } from "./data-table-logic";

// A column hidden on narrow screens must show its value elsewhere in the row (usually under
// the first column), so a phone loses nothing.
const HIDE = { sm: "hidden sm:table-cell", md: "hidden md:table-cell", lg: "hidden lg:table-cell" };

/**
 * The one table used across the app.
 *
 * columns: { id, header, cell(row, index), numeric?, hideBelow?: "sm"|"md"|"lg",
 *            sortValue?(row), srOnly?, className?, rowHeader?, sticky? }
 *            `sticky` keeps the column in view when a wide table scrolls sideways.
 * actions(row): [{ label, name?, icon, onClick? | href?, disabled?, active? }] icon buttons;
 *            `name` is what a screen reader hears ("Edit Milo"), `label` the tooltip.
 *            `primary` shows the word beside the icon where there is room.
 * subRows(row): rows revealed by the chevron (a product's sizes).
 * details(row): more about a row, shown under it when its chevron is pressed.
 * panel(row): content shown across the table under a row (an inline form).
 * footer: { [column id]: node } a totals row.
 */
export function DataTable({
  label,
  columns,
  rows,
  rowKey = (row, i) => i,
  actions,
  subRows,
  subRowsLabel = () => "Show details",
  details,
  detailsLabel = () => "Show details",
  panel,
  footer,
  pageSize,
  pageKey,
  empty = "Nothing here yet.",
  onRowClick,
  rowClassName,
  bare = false,
  className = "",
}) {
  const [sort, setSort] = useState(null); // { id, direction }
  const [page, setPage] = useState(0);
  // A new search or filter starts again at the first page.
  const [seenPageKey, setSeenPageKey] = useState(pageKey);
  if (seenPageKey !== pageKey) {
    setSeenPageKey(pageKey);
    setPage(0);
  }
  const [open, setOpen] = useState(() => new Set());
  const sortColumn = sort && columns.find((c) => c.id === sort.id);
  const sorted = sortColumn ? sortRows(rows, sortColumn.sortValue, sort.direction) : rows;
  const shown = pageOf(sorted, page, pageSize);
  const span = columns.length + (actions ? 1 : 0);
  const hide = (c) => HIDE[c.hideBelow] ?? "";
  const align = (c) => (c.numeric ? "text-right tabular-nums whitespace-nowrap" : "text-left");

  const toggle = (key) =>
    setOpen((current) => {
      const next = new Set(current);
      if (!next.delete(key)) next.add(key);
      return next;
    });
  const sortBy = (id) => {
    setSort((s) => (s?.id !== id ? { id, direction: "asc" } : s.direction === "asc" ? { id, direction: "desc" } : null));
    setPage(0);
  };

  function renderRow(row, index, isChild) {
    const key = rowKey(row, index);
    const inside = !isChild && subRows ? subRows(row) : null;
    const more = !isChild && details ? details(row) : null;
    const canOpen = inside?.length > 0 || Boolean(more);
    const expanded = canOpen && open.has(key);
    const extra = panel?.(row);
    // A tap anywhere on the row opens what it has to show, unless the row does something else.
    const press = onRowClick ? () => onRowClick(row) : canOpen ? () => toggle(key) : undefined;
    return (
      <Fragment key={key}>
        <tr
          className={`${isChild ? "bg-muted/30" : ""} ${press ? "cursor-pointer" : ""} ${rowClassName?.(row) ?? ""}`}
          onClick={press ? (e) => !e.target.closest("a, button, input, select, label") && press() : undefined}
        >
          {columns.map((c, i) => {
            const Cell = c.rowHeader ? "th" : "td";
            const first = i === 0;
            return (
              <Cell
                key={c.id}
                scope={c.rowHeader ? "row" : undefined}
                className={`align-middle ${align(c)} ${hide(c)} ${c.rowHeader ? "border-b px-3 py-2.5 font-normal" : ""} ${c.sticky ? "sticky left-0 bg-card" : ""} ${c.className ?? ""}`}
              >
                {first && (subRows || details) ? (
                  <span className="flex items-start gap-1">
                    {canOpen ? (
                      <button
                        type="button"
                        aria-expanded={expanded}
                        aria-label={details ? detailsLabel(row) : subRowsLabel(row)}
                        onClick={() => toggle(key)}
                        className="-my-1.5 -ml-2 grid size-9 shrink-0 cursor-pointer place-items-center rounded-lg text-muted-foreground hover:bg-accent hover:text-accent-foreground"
                      >
                        <ChevronRight aria-hidden="true" className={`size-4 transition-transform ${expanded ? "rotate-90" : ""}`} />
                      </button>
                    ) : (
                      <span className={`shrink-0 ${isChild ? "w-9" : "hidden w-7 sm:block"}`} />
                    )}
                    <span className="min-w-0 flex-1">{c.cell(row, index)}</span>
                  </span>
                ) : (
                  c.cell(row, index)
                )}
              </Cell>
            );
          })}
          {actions && (
            <td className="w-px whitespace-nowrap align-middle !px-1.5 sm:!px-3">
              <RowActions actions={actions(row) ?? []} />
            </td>
          )}
        </tr>
        {extra && (
          <tr className="hover:!bg-transparent">
            <td colSpan={span} className="bg-muted/30 !p-2 sm:!p-3">
              {extra}
            </td>
          </tr>
        )}
        {expanded && more && (
          <tr className="hover:!bg-transparent">
            <td colSpan={span} className="bg-muted/30 !py-3">
              {more}
            </td>
          </tr>
        )}
        {expanded && inside?.map((child, i) => renderRow(child, i, true))}
      </Fragment>
    );
  }

  return (
    <div className={`grid gap-2 ${className}`}>
      <div className={bare ? "overflow-x-auto" : "overflow-x-auto rounded-xl border bg-card shadow-card"}>
        <table className="w-full text-sm" aria-label={label}>
          <thead className={bare ? "" : "bg-muted/50"}>
            <tr>
              {columns.map((c) => {
                const active = sort?.id === c.id;
                const Arrow = !active ? ArrowUpDown : sort.direction === "asc" ? ArrowUp : ArrowDown;
                return (
                  <th
                    key={c.id}
                    scope="col"
                    aria-sort={active ? (sort.direction === "asc" ? "ascending" : "descending") : undefined}
                    className={`whitespace-nowrap ${align(c)} ${hide(c)} ${c.sticky ? "sticky left-0 z-10 bg-[color-mix(in_srgb,var(--muted)_50%,var(--card))]" : ""}`}
                  >
                    {c.sortValue ? (
                      <button
                        type="button"
                        onClick={() => sortBy(c.id)}
                        className={`inline-flex min-h-7 cursor-pointer items-center gap-1 font-medium hover:text-foreground ${active ? "text-foreground" : ""}`}
                      >
                        {c.header}
                        <Arrow aria-hidden="true" className={`size-3.5 ${active ? "" : "opacity-40"}`} />
                      </button>
                    ) : (
                      <span className={c.srOnly ? "sr-only" : ""}>{c.header}</span>
                    )}
                  </th>
                );
              })}
              {actions && (
                <th scope="col" className="w-px text-right">
                  <span className="sr-only sm:not-sr-only">Actions</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {shown.rows.map((row, i) => renderRow(row, shown.from - 1 + i, false))}
            {rows.length === 0 && (
              <tr className="hover:!bg-transparent">
                <td colSpan={span} className="!py-8 text-center text-muted-foreground">
                  {empty}
                </td>
              </tr>
            )}
          </tbody>
          {footer && rows.length > 0 && (
            <tfoot className="bg-muted/40 font-semibold">
              <tr>
                {columns.map((c) => (
                  <td key={c.id} className={`border-t px-3 py-2.5 ${align(c)} ${hide(c)} ${c.sticky ? "sticky left-0 bg-[color-mix(in_srgb,var(--muted)_40%,var(--card))]" : ""}`}>
                    {footer[c.id] ?? ""}
                  </td>
                ))}
                {actions && <td className="border-t" />}
              </tr>
            </tfoot>
          )}
        </table>
      </div>
      {shown.pages > 1 && (
        <div className="no-print flex items-center justify-between gap-2 text-sm text-muted-foreground">
          <span aria-live="polite">
            {shown.from}–{shown.to} of {rows.length}
          </span>
          <span className="flex gap-2">
            <Button size="sm" variant="outline" disabled={shown.page === 0} onClick={() => setPage(shown.page - 1)}>
              <ChevronLeft aria-hidden="true" />
              Previous
            </Button>
            <Button size="sm" variant="outline" disabled={shown.page >= shown.pages - 1} onClick={() => setPage(shown.page + 1)}>
              Next
              <ChevronRight aria-hidden="true" />
            </Button>
          </span>
        </div>
      )}
    </div>
  );
}

const ICON = "size-10 sm:size-8";

function ActionButton({ action }) {
  const Icon = action.icon;
  const name = action.name ?? action.label;
  const className = buttonVariants({
    variant: "ghost",
    size: "icon-sm",
    // A button that cannot apply is faint, not filled: a filled one reads as selected.
    className: `${ICON} disabled:bg-transparent disabled:opacity-35 ${action.active ? "bg-accent text-accent-foreground" : ""}`,
  });
  const content = <Icon aria-hidden="true" className="size-[1.125rem] sm:size-4" />;
  if (action.primary) {
    return (
      <Button variant="outline" size="sm" className="h-10 min-w-10 px-2 sm:h-8 lg:px-3" aria-label={name} title={action.label}
        disabled={action.disabled} aria-pressed={action.active} onClick={action.onClick}>
        {content}
        <span className="hidden lg:inline">{action.label}</span>
      </Button>
    );
  }
  if (action.href) {
    return (
      <Link href={action.href} className={className} aria-label={name} title={action.label}>
        {content}
      </Link>
    );
  }
  return (
    <button type="button" className={className} aria-label={name} title={action.label} disabled={action.disabled}
      aria-pressed={action.active} onClick={action.onClick}>
      {content}
    </button>
  );
}

function RowActions({ actions }) {
  const { inline, more } = splitActions(actions);
  return (
    <span className="flex items-center justify-end gap-0.5">
      {inline.map((a) => (
        <ActionButton key={a.label} action={a} />
      ))}
      {more.length > 0 && <MoreMenu actions={more} />}
    </span>
  );
}

/** Placed with `position: fixed` so the table's scrolling box cannot cut it off. */
function MoreMenu({ actions }) {
  const [at, setAt] = useState(null); // { top, right }
  const root = useRef(null);
  const button = useRef(null);
  const close = useCallback(() => setAt(null), []);

  useEffect(() => {
    if (!at) return undefined;
    const outside = (e) => !root.current?.contains(e.target) && close();
    const escape = (e) => {
      if (e.key !== "Escape") return;
      close();
      button.current?.focus();
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    window.addEventListener("resize", close);
    window.addEventListener("scroll", close, true);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
      window.removeEventListener("resize", close);
      window.removeEventListener("scroll", close, true);
    };
  }, [at, close]);

  function toggle() {
    if (at) return close();
    const box = button.current.getBoundingClientRect();
    const height = actions.length * 40 + 10;
    const below = box.bottom + height < window.innerHeight;
    setAt({ top: below ? box.bottom + 4 : box.top - height - 4, right: document.documentElement.clientWidth - box.right });
  }

  const item = "flex h-10 w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 text-left hover:bg-accent hover:text-accent-foreground";
  return (
    <span ref={root}>
      <button ref={button} type="button" aria-expanded={Boolean(at)} aria-label="More actions" title="More"
        onClick={toggle} className={buttonVariants({ variant: "ghost", size: "icon-sm", className: ICON })}>
        <MoreHorizontal aria-hidden="true" className="size-[1.125rem] sm:size-4" />
      </button>
      {at && (
        <span style={at} className="fixed z-50 grid min-w-44 rounded-xl border bg-popover p-1 text-sm text-popover-foreground shadow-lift">
          {actions.map((a) => {
            const Icon = a.icon;
            const inside = (
              <>
                <Icon aria-hidden="true" className="size-4" />
                {a.label}
              </>
            );
            return a.href ? (
              <Link key={a.label} href={a.href} className={item} aria-label={a.name} onClick={close}>
                {inside}
              </Link>
            ) : (
              <button key={a.label} type="button" className={item} aria-label={a.name} disabled={a.disabled}
                onClick={() => {
                  close();
                  a.onClick();
                }}>
                {inside}
              </button>
            );
          })}
        </span>
      )}
    </span>
  );
}
