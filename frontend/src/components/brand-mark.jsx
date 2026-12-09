/** The app's mark: a marigold tile with a stylised cup (the "calix"). */
export function BrandMark({ className = "size-9" }) {
  return (
    <span
      aria-hidden="true"
      className={`grid shrink-0 place-items-center rounded-xl bg-sidebar-primary text-sidebar-primary-foreground shadow-inset-light ${className}`}
    >
      <svg viewBox="0 0 24 24" className="size-[58%]" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M5 4h14l-1.2 6.2A6 6 0 0 1 12 15a6 6 0 0 1-5.8-4.8Z" />
        <path d="M12 15v5" />
        <path d="M8 20h8" />
      </svg>
    </span>
  );
}
