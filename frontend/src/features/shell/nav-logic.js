/**
 * Pure rules for the sidebar: which groups are folded away and whether the sidebar is
 * narrowed to icons. The choice is kept per device (nav-preference.js).
 */

export const NAV_DEFAULTS = Object.freeze({ rail: false, closed: Object.freeze([]) });

/** The saved choice; anything unreadable falls back to everything open, full width. */
export function parseNavPrefs(raw) {
  try {
    const saved = JSON.parse(raw);
    return {
      rail: saved?.rail === true,
      closed: Array.isArray(saved?.closed) ? saved.closed.filter((label) => typeof label === "string") : [],
    };
  } catch {
    return NAV_DEFAULTS;
  }
}

export function toggleGroup(prefs, label) {
  const closed = prefs.closed.includes(label)
    ? prefs.closed.filter((l) => l !== label)
    : [...prefs.closed, label];
  return { ...prefs, closed };
}

/** The same choice with `label` open; the given object when nothing changes. */
export function openGroup(prefs, label) {
  if (!label || !prefs.closed.includes(label)) return prefs;
  return toggleGroup(prefs, label);
}

/** The label of the group holding the page at `path`, or null. */
export function groupOfPath(groups, path) {
  return groups.find((group) => group.items.some((item) => item.href === path))?.label ?? null;
}

/** How many records wait for someone, for a folded group that holds the badge. */
export function groupBadgeCount(group, attention) {
  return group.items.some((item) => item.badge === "attention") ? attention : 0;
}
