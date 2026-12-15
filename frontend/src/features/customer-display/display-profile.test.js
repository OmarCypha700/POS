import { describe, expect, it } from "vitest";

import { activeSlides, cleanProfile, EMPTY_PROFILE, loadProfile, PROFILE_KEY, saveProfile } from "./display-profile";

const PNG = "data:image/png;base64,iVBORw0KGgo=";
const text = (extra) => ({ id: "a", kind: "text", headline: "Fresh bread daily", body: "Baked at 6am", ...extra });

describe("cleanProfile", () => {
  it("gives an empty profile for anything unusable", () => {
    for (const bad of [null, undefined, "x", 4]) expect(cleanProfile(bad)).toEqual(EMPTY_PROFILE);
  });
  it("keeps a name, a logo and slides", () => {
    const p = cleanProfile({ name: "Ama's Shop", logo: PNG, slides: [text(), { id: "b", kind: "image", image: PNG }] });
    expect(p.name).toBe("Ama's Shop");
    expect(p.logo).toBe(PNG);
    expect(p.slides.map((s) => s.kind)).toEqual(["text", "image"]);
  });
  it("draws no picture that loads from elsewhere", () => {
    const p = cleanProfile({ logo: "https://evil.example/x.png", slides: [{ kind: "image", image: "javascript:alert(1)" }, { kind: "image", image: "data:image/svg+xml;base64,AAAA" }] });
    expect(p.logo).toBeNull();
    expect(p.slides).toEqual([]);
  });
  it("drops slides with nothing to show and limits how many there are", () => {
    expect(cleanProfile({ slides: [{ kind: "text", headline: "  " }] }).slides).toEqual([]);
    expect(cleanProfile({ slides: Array.from({ length: 40 }, (_, i) => text({ id: String(i) })) }).slides).toHaveLength(12);
  });
  it("ignores dates that are not dates", () => {
    const [slide] = cleanProfile({ slides: [text({ starts_on: "soon", ends_on: "2026-12-31" })] }).slides;
    expect(slide.starts_on).toBeNull();
    expect(slide.ends_on).toBe("2026-12-31");
  });
});

describe("activeSlides", () => {
  const slides = cleanProfile({
    slides: [
      text({ id: "always" }),
      text({ id: "off", is_active: false }),
      text({ id: "future", starts_on: "2027-01-01" }),
      text({ id: "past", ends_on: "2026-12-01" }),
      text({ id: "now", starts_on: "2026-12-10", ends_on: "2026-12-20" }),
    ],
  }).slides;
  it("shows those switched on and inside their dates", () => {
    expect(activeSlides(slides, "2026-12-15").map((s) => s.id)).toEqual(["always", "now"]);
  });
  it("includes the first and last day", () => {
    expect(activeSlides(slides, "2026-12-10").map((s) => s.id)).toContain("now");
    expect(activeSlides(slides, "2026-12-20").map((s) => s.id)).toContain("now");
    expect(activeSlides(slides, "2026-12-21").map((s) => s.id)).not.toContain("now");
  });
});

describe("storage", () => {
  const memory = () => {
    const data = new Map();
    return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, v) };
  };
  it("round-trips a profile and survives bad stored data", () => {
    const storage = memory();
    saveProfile({ name: "Ama's Shop", slides: [text()] }, storage);
    expect(loadProfile(storage).name).toBe("Ama's Shop");
    storage.setItem(PROFILE_KEY, "{not json");
    expect(loadProfile(storage)).toEqual(EMPTY_PROFILE);
  });
});
