import { api } from "./client";

/** The customer screen's logo and promotions (doc 29). The server checks every picture again. */
export const displayApi = {
  /** What a till draws: { version, name, logo, slides } (any signed-in member). */
  profile: () => api.get("/api/v1/display"),
  getLogo: () => api.get("/api/v1/organisation/display"),
  setLogo: (logo) => api.patch("/api/v1/organisation/display", { logo }),
  listSlides: () => api.get("/api/v1/display-slides").then((r) => r.results),
  addSlide: (slide) => api.post("/api/v1/display-slides", slide),
  changeSlide: (id, changes) => api.patch(`/api/v1/display-slides/${id}`, changes),
  removeSlide: (id) => api.delete(`/api/v1/display-slides/${id}`),
};
