import { useMemo } from "react";

import { qrPath } from "@/lib/qr";

/** A QR code for `value`, black on white whatever the theme (scanners need the contrast). */
export function QrCode({ value, label, className = "h-56 w-56" }) {
  const { size, path } = useMemo(() => qrPath(value), [value]);
  return (
    <svg
      viewBox={`0 0 ${size} ${size}`}
      className={className}
      role="img"
      aria-label={label}
      shapeRendering="crispEdges"
      xmlns="http://www.w3.org/2000/svg"
    >
      <rect width={size} height={size} fill="#fff" />
      <path d={path} fill="#000" />
    </svg>
  );
}
