import { api } from "./client";

/** Approvals (step 4.2). Offline approval keys: step 4.5. */
export const approvalsApi = {
  /** Ask for approval. Resolves to { required, request }: request is null when none is needed. */
  ask: (fields) => api.post("/api/v1/approvals/requests", fields),
  get: (id) => api.get(`/api/v1/approvals/requests/${id}`),
  list: ({ status = "", pageSize = 50 } = {}) =>
    api.get(`/api/v1/approvals/requests?page_size=${pageSize}${status ? `&status=${status}` : ""}`),
  approvers: (id) => api.get(`/api/v1/approvals/requests/${id}/approvers`),
  approveWithPin: (id, { approverId, pin, reason = "" }) =>
    api.post(`/api/v1/approvals/requests/${id}/approve-with-pin`, { approver_id: approverId, pin, reason }),
  decide: (id, decision, reason = "") =>
    api.post(`/api/v1/approvals/requests/${id}/decide`, { decision, reason }),
  cancel: (id) => api.post(`/api/v1/approvals/requests/${id}/cancel`),
  policies: () => api.get("/api/v1/approvals/policies"),
  updatePolicy: (action, changes) => api.patch(`/api/v1/approvals/policies/${action}`, changes),
  /** Each role's discount limit (step 4.3): [{ role_id, role_name, max_percent|null }]. */
  discountLimits: () => api.get("/api/v1/approvals/discount-limits"),
  setDiscountLimit: (roleId, maxPercent) =>
    api.patch(`/api/v1/approvals/discount-limits/${roleId}`, { max_percent: maxPercent }),
  myPin: () => api.get("/api/v1/approvals/my-pin"),
  setMyPin: (pin, password) => api.put("/api/v1/approvals/my-pin", { pin, password }),
  /** Step 4.5: a manager's key for approving on this till without internet. */
  createOfflineKey: (fields) => api.post("/api/v1/approvals/offline-keys", fields),
  offlineKeys: () => api.get("/api/v1/approvals/offline-keys"),
  revokeOfflineKey: (id) => api.post(`/api/v1/approvals/offline-keys/${id}/revoke`),
};
