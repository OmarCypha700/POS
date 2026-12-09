import { api } from "./client";

/** The audit log (step 5.3). Online only; the server shows a branch-limited viewer only their
 * branches' events. `next` is the cursor URL the server gave for the following page. */
export const auditApi = {
  list: (query, next = null) => api.get(next ? new URL(next).pathname + new URL(next).search : `/api/v1/audit-events?${query}`),
  filters: () => api.get("/api/v1/audit-events/filters"),
};
