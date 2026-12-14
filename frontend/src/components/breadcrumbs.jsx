import { ChevronRight } from "lucide-react";
import Link from "next/link";

const linkClass = "rounded-sm underline-offset-4 hover:text-foreground hover:underline";

/**
 * The way back from a page or a record. Each entry is {label}, with `href` (another page) or
 * `onClick` (a list on this page). The last one is where you are.
 */
export function Breadcrumbs({ items }) {
  if (!items?.length) return null;
  return (
    <nav aria-label="Breadcrumb" className="no-print text-sm">
      <ol className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-muted-foreground">
        {items.map((item, i) => {
          const current = i === items.length - 1;
          return (
            <li key={`${i}-${item.label}`} className="flex min-w-0 items-center gap-1.5">
              {i > 0 && <ChevronRight aria-hidden="true" className="size-3.5 shrink-0" />}
              {current ? (
                <span aria-current="page" className="truncate font-medium text-foreground">
                  {item.label}
                </span>
              ) : item.href ? (
                <Link href={item.href} className={linkClass}>
                  {item.label}
                </Link>
              ) : (
                <button type="button" onClick={item.onClick} className={`cursor-pointer ${linkClass}`}>
                  {item.label}
                </button>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
