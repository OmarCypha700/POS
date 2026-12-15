import { describe, expect, it } from "vitest";

import { fitWithin, opaqueBounds, pictureProblem } from "./image-resize";

describe("fitWithin", () => {
  it("shrinks to fit, keeping the shape", () => {
    expect(fitWithin(4000, 3000, 1280, 720)).toEqual({ width: 960, height: 720 });
    expect(fitWithin(1200, 600, 600, 300)).toEqual({ width: 600, height: 300 });
  });
  it("never enlarges a small picture", () => {
    expect(fitWithin(200, 100, 600, 300)).toEqual({ width: 200, height: 100 });
  });
  it("never goes below one pixel", () => {
    expect(fitWithin(10000, 1, 100, 100)).toEqual({ width: 100, height: 1 });
  });
});

describe("pictureProblem", () => {
  it("accepts the four picture types", () => {
    for (const type of ["image/png", "image/jpeg", "image/webp", "image/gif"]) {
      expect(pictureProblem({ type, size: 1000 })).toBe("");
    }
  });
  it("refuses SVG, other files and no file", () => {
    expect(pictureProblem({ type: "image/svg+xml", size: 10 })).toMatch(/PNG, JPEG/);
    expect(pictureProblem({ type: "application/pdf", size: 10 })).toMatch(/PNG, JPEG/);
    expect(pictureProblem(null)).toMatch(/Choose/);
  });
  it("refuses a huge file before trying to read it", () => {
    expect(pictureProblem({ type: "image/png", size: 20 * 1024 * 1024 })).toMatch(/15 MB/);
  });
});

describe("opaqueBounds", () => {
  // 4 x 3 picture, all clear except pixels (1,1) and (2,2).
  const pixels = Array.from({ length: 12 }, () => [0, 0, 0, 0]);
  pixels[1 * 4 + 1] = [0, 0, 0, 255];
  pixels[2 * 4 + 2] = [0, 0, 0, 200];
  const rgba = new Uint8ClampedArray(pixels.flat());

  it("is the box around what shows", () => {
    expect(opaqueBounds(rgba, 4, 3)).toEqual({ left: 1, top: 1, width: 2, height: 2 });
  });
  it("is null for a picture that is entirely clear", () => {
    expect(opaqueBounds(new Uint8ClampedArray(12 * 4), 4, 3)).toBeNull();
  });
  it("ignores almost-clear specks", () => {
    const speck = new Uint8ClampedArray(12 * 4);
    speck[3] = 5;
    expect(opaqueBounds(speck, 4, 3)).toBeNull();
  });
});
