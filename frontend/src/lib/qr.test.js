import { describe, expect, it } from "vitest";

import { qrPath } from "./qr";

describe("QR code", () => {
  it("draws a square code with its quiet border, the same every time", () => {
    const url = "https://checkout.paystack.com/3ni8kdavz62431k";
    const first = qrPath(url);
    expect(first.size).toBeGreaterThanOrEqual(21 + 8);
    expect((first.size - 8 - 17) % 4).toBe(0); // QR versions are 17 + 4n modules wide
    expect(first.path).toMatch(/^M4 4h1v1h-1z/); // the top-left finder pattern starts dark
    expect(qrPath(url)).toEqual(first);
    expect(qrPath(`${url}x`).path).not.toBe(first.path);
  });
});
