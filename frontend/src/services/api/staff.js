import { api } from "./client";

/** Staff (members), their roles and passwords. Online only; the server enforces every
 * permission and refuses giving anyone more access than the person doing it has. */
export const staffApi = {
  list: () => api.get("/api/v1/members"),
  roles: () => api.get("/api/v1/roles"),
  add: (member) => api.post("/api/v1/members", member),
  setStatus: (id, status) => api.patch(`/api/v1/members/${id}`, { status }),
  addRole: (id, { role, scope_type, scope_ids }) =>
    api.post(`/api/v1/members/${id}/assignments`, { role, scope_type, scope_ids }),
  removeRole: (id, assignmentId) => api.delete(`/api/v1/members/${id}/assignments/${assignmentId}`),
  unpause: (id) => api.post(`/api/v1/members/${id}/unpause`),
  setPassword: (id, password) => api.post(`/api/v1/members/${id}/password`, { password }),
  changeMyPassword: (currentPassword, newPassword) =>
    api.post("/api/v1/auth/me/password", { current_password: currentPassword, new_password: newPassword }),
};
