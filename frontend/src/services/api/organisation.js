import { api } from "./client";

/** Business structure endpoints. The server enforces every permission; the UI only hides
 * controls the member cannot use. */
export const organisationApi = {
  getOrganisation: () => api.get("/api/v1/organisation"),
  updateOrganisation: (changes) => api.patch("/api/v1/organisation", changes),
  updateBranch: (id, changes) => api.patch(`/api/v1/branches/${id}`, changes),
  getFeatures: () => api.get("/api/v1/organisation/features"),
  setFeatures: (changes) => api.patch("/api/v1/organisation/features", { changes }),
  getPlanUsage: () => api.get("/api/v1/reports/plan-usage"),
  listBranches: () => api.get("/api/v1/branches").then((r) => r.results),
  createBranch: ({ code, name, address }) =>
    api.post("/api/v1/branches", { code, name, address: address || "" }),
  listRegisters: () => api.get("/api/v1/registers").then((r) => r.results),
  createRegister: ({ branch, code, name }) => api.post("/api/v1/registers", { branch, code, name }),
  getSubscription: () => api.get("/api/v1/subscription"),
};
