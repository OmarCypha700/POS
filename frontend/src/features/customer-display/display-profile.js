/**
 * What the idle screen shows: the shop name, the logo and the promotions (doc 29 §4.5).
 * The till window saves it on this device (the same browser storage the display window reads),
 * so the display never asks a server and works offline. Logo and slides arrive in steps
 * 29.3 and 29.4; until then the idle screen shows the name alone.
 *
 * A profile: { name, logo, slides }. A slide: { id, kind: "image" | "text", image, headline,
 * body, starts_on, ends_on, is_active } with dates as "YYYY-MM-DD".
 */

export const PROFILE_KEY = "pos.customer-display.profile.v1";
export const SLIDE_MS = 8000;
const MAX_SLIDES = 12;
const MAX_TEXT = 200;
const IMAGE = /^data:image\/(png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$/;

export const EMPTY_PROFILE = Object.freeze({ name: "", logo: null, slides: [] });

const text = (value) => String(value ?? "").slice(0, MAX_TEXT);
/** Only a small image data address can be drawn: nothing that loads from elsewhere. */
const image = (value) => (typeof value === "string" && value.length <= 400_000 && IMAGE.test(value) ? value : null);

/** Make any stored or received profile safe to draw. */
export function cleanProfile(raw) {
  if (!raw || typeof raw !== "object") return { ...EMPTY_PROFILE };
  const slides = (Array.isArray(raw.slides) ? raw.slides : []).slice(0, MAX_SLIDES).flatMap((slide, index) => {
    if (!slide || typeof slide !== "object") return [];
    const kind = slide.kind === "image" ? "image" : "text";
    const picture = kind === "image" ? image(slide.image) : null;
    if (kind === "image" && !picture) return [];
    if (kind === "text" && !text(slide.headline).trim()) return [];
    return [
      {
        id: text(slide.id) || String(index),
        kind,
        image: picture,
        headline: text(slide.headline),
        body: text(slide.body),
        starts_on: /^\d{4}-\d{2}-\d{2}$/.test(slide.starts_on ?? "") ? slide.starts_on : null,
        ends_on: /^\d{4}-\d{2}-\d{2}$/.test(slide.ends_on ?? "") ? slide.ends_on : null,
        is_active: slide.is_active !== false,
      },
    ];
  });
  return { name: text(raw.name), logo: image(raw.logo), slides };
}

/** The slides to show on `today` ("YYYY-MM-DD"): switched on and inside their dates. */
export function activeSlides(slides, today) {
  return slides.filter((s) => s.is_active && (!s.starts_on || s.starts_on <= today) && (!s.ends_on || today <= s.ends_on));
}

export function localDay(date = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function loadProfile(storage = globalThis.localStorage) {
  try {
    return cleanProfile(JSON.parse(storage?.getItem(PROFILE_KEY) ?? "null"));
  } catch {
    return { ...EMPTY_PROFILE };
  }
}

export function saveProfile(profile, storage = globalThis.localStorage) {
  try {
    storage?.setItem(PROFILE_KEY, JSON.stringify(cleanProfile(profile)));
  } catch {
    /* storage full or blocked: the display keeps what it had */
  }
}
