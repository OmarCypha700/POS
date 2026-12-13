import { describe, expect, it } from "vitest";

import { updateNotice } from "./update-status";

describe("desktop update notice", () => {
  it("shows only when an update is ready", () => {
    for (const state of ["off", "idle", "checking", "downloading"]) expect(updateNotice({ state })).toBeNull();
    expect(updateNotice(undefined)).toBeNull();
    expect(updateNotice({ state: "ready", version: "0.8.0" })).toEqual({
      text: "Update ready (version 0.8.0): restart when convenient. Finish the open sale first.",
      action: "Restart to update",
    });
  });

  it("never shows an odd version string", () => {
    expect(updateNotice({ state: "ready", version: "<b>9</b>" }).text).toBe(
      "Update ready: restart when convenient. Finish the open sale first.",
    );
  });
});
