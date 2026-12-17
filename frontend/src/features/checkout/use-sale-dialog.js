import { useEffect, useRef, useState } from "react";

const COMPACT = "(max-width: 47.99rem)";

/** True on phone-sized screens, where the current sale opens as a dialog. */
export function useCompactScreen() {
  const [compact, setCompact] = useState(false);
  useEffect(() => {
    const query = window.matchMedia(COMPACT);
    const update = () => setCompact(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return compact;
}

/**
 * The behaviour a dialog needs, for the sale panel on small screens: Escape and the phone's
 * Back button close it (Back goes to the till, not off the page), the page behind it stops
 * scrolling, focus moves in and comes back to where it was.
 */
export function useSaleDialog({ open, onClose, panelRef }) {
  const closeRef = useRef(onClose);
  useEffect(() => {
    closeRef.current = onClose;
  });

  useEffect(() => {
    if (!open) return undefined;
    const opener = document.activeElement;
    let closedByBack = false;

    // One history entry for the dialog, so Back closes it instead of leaving the till.
    window.history.pushState(null, "", window.location.href);
    const onPop = () => {
      closedByBack = true;
      closeRef.current();
    };
    const onKey = (event) => {
      if (event.key === "Escape") closeRef.current();
    };
    window.addEventListener("popstate", onPop);
    document.addEventListener("keydown", onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panelRef.current?.focus({ preventScroll: true });

    return () => {
      window.removeEventListener("popstate", onPop);
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
      if (!closedByBack) window.history.back(); // closed some other way: drop its entry
      if (opener instanceof HTMLElement && document.contains(opener)) opener.focus({ preventScroll: true });
    };
  }, [open, panelRef]);
}
