import { api } from "./client";

/** The reconciliation report of a move (step 9.6). Online only. */
export const moveReportApi = {
  summary: () => api.get("/api/v1/move-report"),
  file: () => api.getRaw("/api/v1/move-report/file"),
};
