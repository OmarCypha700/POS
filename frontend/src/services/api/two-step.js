import { api } from "./client";

/** Two-step sign-in (step 5.5). Online only; each change asks for the password and, once
 * two-step is on, a code. */
export const twoStepApi = {
  status: () => api.get("/api/v1/auth/me/two-step"),
  setup: (password) => api.post("/api/v1/auth/me/two-step/setup", { password }),
  confirm: (code) => api.post("/api/v1/auth/me/two-step/confirm", { code }),
  renewCodes: (password, code) => api.post("/api/v1/auth/me/two-step/recovery-codes", { password, code }),
  disable: (password, code) => api.post("/api/v1/auth/me/two-step/disable", { password, code }),
  requirement: () => api.get("/api/v1/two-step/requirement"),
  setRequirement: (permissions) => api.put("/api/v1/two-step/requirement", { permissions }),
  resetFor: (membershipId) => api.post(`/api/v1/members/${membershipId}/two-step-reset`),
};
