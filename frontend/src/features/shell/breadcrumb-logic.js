/**
 * Where a page sits when it is not in the sidebar itself: reached from another page, so it
 * shows the way back. Pages in the sidebar need no breadcrumbs.
 */
const SUB_PAGES = {
  "/roles/": { label: "Roles", parent: { label: "Settings", href: "/settings/" } },
  "/approval-rules/": { label: "Approval rules", parent: { label: "Settings", href: "/settings/" } },
  "/move-report/": { label: "Move report", parent: { label: "Settings", href: "/settings/" } },
};

/** The trail for a page, outermost first; empty for pages in the sidebar. */
export function pageTrail(path) {
  const page = SUB_PAGES[path];
  return page ? [page.parent, { label: page.label }] : [];
}

/** The sidebar entry to mark as current: a sub-page marks the page it belongs to. */
export function navPath(path) {
  return SUB_PAGES[path]?.parent.href ?? path;
}
