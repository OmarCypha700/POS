"use client";

import { useEffect, useId, useRef } from "react";

import { cn } from "cn";

/**
 * A modal dialog on the native <dialog> element: it already traps focus, closes on Esc,
 * makes the page behind inert and announces itself, so none of that is rebuilt here.
 * Controlled with `open`; `onClose` runs when it closes any way (Esc, a click outside, the
 * close button). Put `autoFocus` on the control that should have focus first.
 */
export function Dialog({ open, onClose, title, description, children, className }) {
  const ref = useRef(null);
  const titleId = useId();
  const descriptionId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      // The content was rendered before the dialog opened, so React's autoFocus had nothing
      // to focus: put focus on the first field (or the control marked data-autofocus).
      dialog.querySelector("input:not([type=hidden]), textarea, select, [data-autofocus]")?.focus();
    }
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      // Esc, a click on the backdrop (closedby) and form[method=dialog] all end in "close".
      closedby="any"
      aria-labelledby={titleId}
      aria-describedby={description ? descriptionId : undefined}
      onClose={onClose}
      onClick={(e) => {
        // Browsers without closedby: a click on the backdrop lands on the dialog itself.
        if (e.target === ref.current) ref.current.close();
      }}
      className={cn(
        "no-print m-auto max-h-[92dvh] w-[min(28rem,calc(100vw-1.5rem))] overflow-y-auto rounded-2xl border bg-card p-0 text-card-foreground shadow-xl backdrop:bg-black/40 open:grid max-md:mb-0 max-md:rounded-b-none dark:backdrop:bg-black/60",
        "[overscroll-behavior:contain] backdrop:[overscroll-behavior:contain]",
        className,
      )}
    >
      {open && (
        <div className="grid gap-3 p-4 text-sm">
          <div className="flex items-start justify-between gap-3">
            <div className="grid gap-0.5">
              <h1 id={titleId} className="text-lg font-semibold">
                {title}
              </h1>
              {description && (
                <p id={descriptionId} className="text-muted-foreground">
                  {description}
                </p>
              )}
            </div>
            <form method="dialog">
              <button
                type="submit"
                aria-label="Close"
                className="-m-2 grid size-10 place-items-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/40 focus-visible:outline-none"
              >
                <span aria-hidden="true" className="text-xl leading-none">×</span>
              </button>
            </form>
          </div>
          {children}
        </div>
      )}
    </dialog>
  );
}
