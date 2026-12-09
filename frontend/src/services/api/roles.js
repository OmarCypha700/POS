import { api } from "./client";

/** Roles (step 5.1). Online only. Built-in roles are read-only: copy one to make your own.
 * The server refuses anything beyond what the person doing it has. */
export const rolesApi = {
  list: () => api.get("/api/v1/roles"),
  permissions: () => api.get("/api/v1/permissions"),
  copy: (id, name, description) =>
    api.post(`/api/v1/roles/${id}/copy`, description === undefined ? { name } : { name, description }),
  update: (id, changes) => api.patch(`/api/v1/roles/${id}`, changes),
  remove: (id) => api.delete(`/api/v1/roles/${id}`),
  /** null = no limit (step 4.3). */
  setDiscountLimit: (id, maxPercent) =>
    api.patch(`/api/v1/approvals/discount-limits/${id}`, { max_percent: maxPercent }),
};
