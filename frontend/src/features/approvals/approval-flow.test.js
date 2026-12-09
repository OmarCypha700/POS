import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/services/api/client";

import { approvalErrorText, PIN_PATTERN, sortApprovers, waitForDecision } from "./approval-flow";

describe("asking a manager at the till", () => {
  it("accepts 4 to 6 digit PINs only", () => {
    expect(["4829", "482913"].every((p) => PIN_PATTERN.test(p))).toBe(true);
    expect(["482", "4829134", "48a9", " 4829"].some((p) => PIN_PATTERN.test(p))).toBe(false);
  });

  it("says how many PIN tries are left", () => {
    const error = new ApiError({ status: 400, code: "wrong_pin", body: { attempts_left: 1 } });
    expect(approvalErrorText(error)).toBe("Wrong PIN. 1 try left.");
    const two = new ApiError({ status: 400, code: "wrong_pin", body: { attempts_left: 2 } });
    expect(approvalErrorText(two)).toBe("Wrong PIN. 2 tries left.");
    expect(approvalErrorText(new ApiError({ status: 0, code: "network_error" }))).toMatch(/connection/);
  });

  it("waits until the manager decides, through a dropped connection", async () => {
    const get = vi
      .fn()
      .mockResolvedValueOnce({ status: "pending" })
      .mockRejectedValueOnce(new ApiError({ status: 0, code: "network_error" }))
      .mockResolvedValueOnce({ status: "approved", id: "r1" });
    const sleep = vi.fn(async () => {});
    const request = await waitForDecision({ get }, "r1", { sleep });
    expect(request).toEqual({ status: "approved", id: "r1" });
    expect(get).toHaveBeenCalledTimes(3);
    expect(sleep).toHaveBeenCalledTimes(2);
  });

  it("stops at a decline or expiry, and when told to stop", async () => {
    const declined = await waitForDecision({ get: async () => ({ status: "declined" }) }, "r1", { sleep: async () => {} });
    expect(declined.status).toBe("declined");

    const controller = new AbortController();
    const get = vi.fn(async () => ({ status: "pending" }));
    const waiting = waitForDecision({ get }, "r1", { signal: controller.signal, intervalMs: 50 });
    controller.abort();
    await expect(waiting).rejects.toThrow(/Stopped waiting/);
  });

  it("puts approvers with a PIN first", () => {
    const sorted = sortApprovers([
      { name: "Kofi", has_pin: false },
      { name: "Esi", has_pin: true },
      { name: "Ama", has_pin: true },
    ]);
    expect(sorted.map((a) => a.name)).toEqual(["Ama", "Esi", "Kofi"]);
  });
});
