import { describe, expect, it } from "vitest";

import { afterSignIn, pausedMessage } from "./sign-in-logic";

describe("pausedMessage", () => {
  const now = new Date("2026-12-06T10:00:00Z");

  it("says until when", () => {
    const text = pausedMessage("2026-12-06T10:15:00Z", now);
    expect(text).toMatch(/^Too many wrong passwords, so this account is paused until /);
    expect(text).toMatch(/let you in sooner from Staff\.$/);
  });

  it("falls back when the time is missing or past", () => {
    expect(pausedMessage(undefined, now)).toMatch(/Wait a few minutes/);
    expect(pausedMessage("2026-12-06T09:00:00Z", now)).toMatch(/Wait a few minutes/);
  });
});

describe("afterSignIn", () => {
  it("replaces a first password before anything else", () => {
    const data = { password_change_required: true, two_step_setup_required: true };
    expect(afterSignIn(data)).toBe("/change-password/");
  });

  it("then sets up two-step if required, else opens the till", () => {
    expect(afterSignIn({ two_step_setup_required: true })).toBe("/two-step-setup/");
    expect(afterSignIn({})).toBe("/checkout/");
  });
});
