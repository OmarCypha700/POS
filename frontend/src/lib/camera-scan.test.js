import { describe, expect, it } from "vitest";

import { addCode, cameraErrorMessage } from "./camera-scan";

describe("addCode", () => {
  it("starts a list", () => expect(addCode("", "6001234567890")).toBe("6001234567890"));
  it("adds to what is there", () => expect(addCode("111", "222")).toBe("111, 222"));
  it("does not repeat a code", () => expect(addCode("111, 222", "222")).toBe("111, 222"));
  it("tidies separators and blanks", () => expect(addCode("111;  ;222", "333")).toBe("111, 222, 333"));
  it("ignores an empty scan", () => expect(addCode("111", "  ")).toBe("111"));
  it("copes with no value", () => expect(addCode(undefined, "9")).toBe("9"));
});

describe("cameraErrorMessage", () => {
  it("explains a blocked camera", () => expect(cameraErrorMessage({ name: "NotAllowedError" })).toMatch(/blocked/));
  it("explains a missing camera", () => expect(cameraErrorMessage({ name: "NotFoundError" })).toMatch(/No camera/));
  it("has a fallback", () => expect(cameraErrorMessage(new Error("x"))).toMatch(/could not be started/));
});
