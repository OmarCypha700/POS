import { describe, expect, it } from "vitest";

import { logoLine, packRaster, rasterSize, toBase64 } from "./receipt-raster";

describe("rasterSize", () => {
  it("fits the paper, in whole bytes, keeping the shape", () => {
    const wide = rasterSize(600, 300, "80mm");
    expect(wide.width % 8).toBe(0);
    expect(wide.width).toBeLessThanOrEqual(345);
    expect(wide.height).toBeLessThanOrEqual(120);
    expect(wide.width / wide.height).toBeCloseTo(2, 0);
    const narrow = rasterSize(600, 300, "58mm");
    expect(narrow.width).toBeLessThan(wide.width);
    expect(narrow.width).toBeLessThanOrEqual(231);
  });
  it("never enlarges a small logo, and never gets empty", () => {
    expect(rasterSize(64, 32, "80mm")).toEqual({ width: 64, height: 32 });
    expect(rasterSize(5000, 1, "80mm").height).toBe(1);
  });
  it("takes an unknown paper as 80 mm", () => {
    expect(rasterSize(600, 300, "weird")).toEqual(rasterSize(600, 300, "80mm"));
  });
});

describe("packRaster", () => {
  const px = (r, g, b, a = 255) => [r, g, b, a];
  it("sets a bit for each dark, solid pixel, most significant bit first", () => {
    // 8 wide, 1 high: dark, light, dark, light, ...
    const row = [];
    for (let x = 0; x < 8; x += 1) row.push(...(x % 2 === 0 ? px(0, 0, 0) : px(255, 255, 255)));
    expect([...packRaster(row, 8, 1)]).toEqual([0b10101010]);
  });
  it("leaves see-through pixels blank, even when their colour is black", () => {
    const clear = Array(8).fill(px(0, 0, 0, 0)).flat();
    expect([...packRaster(clear, 8, 1)]).toEqual([0]);
  });
  it("pads each row to a whole byte", () => {
    const dark = Array(10).fill(px(0, 0, 0)).flat();
    expect([...packRaster(dark, 10, 1)]).toEqual([0xff, 0b11000000]);
  });
  it("counts mid-grey by the threshold", () => {
    const grey = (v) => [...packRaster([...px(v, v, v), ...Array(7).fill(px(255, 255, 255)).flat()], 8, 1)][0];
    expect(grey(100)).toBe(0b10000000);
    expect(grey(200)).toBe(0);
  });
});

describe("logoLine", () => {
  it("is a centred image line, or nothing without a logo", () => {
    expect(logoLine(null)).toEqual([]);
    expect(logoLine({ width: 8, height: 1, data: toBase64(new Uint8Array([0xaa])) })).toEqual([
      { image: { width: 8, height: 1, data: "qg==" }, align: "center" },
    ]);
  });
});
