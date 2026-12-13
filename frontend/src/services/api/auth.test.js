import { describe, expect, it, vi } from "vitest";

import { createAuthService } from "./auth";
import { createApiClient } from "./client";
import { createSessionStore, memoryBackend } from "./session-store";

async function serviceWith(fetchImpl) {
  const store = createSessionStore(memoryBackend());
  await store.load();
  const api = createApiClient({ baseUrl: "http://api", store, fetchImpl });
  return createAuthService(api);
}

function json(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("auth.signupOpen", () => {
  it("is false on a shop's local server", async () => {
    const fetchImpl = vi.fn(async () => json(200, { deployment_mode: "local", signup_open: false }));
    const auth = await serviceWith(fetchImpl);
    await expect(auth.signupOpen()).resolves.toBe(false);
    const [url, init] = fetchImpl.mock.calls[0];
    expect(url).toBe("http://api/api/v1/auth/installation");
    expect(init.headers.Authorization).toBeUndefined();
  });

  it("is true in the cloud", async () => {
    const auth = await serviceWith(async () => json(200, { deployment_mode: "shared", signup_open: true }));
    await expect(auth.signupOpen()).resolves.toBe(true);
  });

  it("assumes open when the server cannot be reached", async () => {
    const auth = await serviceWith(async () => {
      throw new TypeError("offline");
    });
    await expect(auth.signupOpen()).resolves.toBe(true);
  });
});

describe("auth.login with two-step sign-in", () => {
  it("keeps the session empty until the code is right", async () => {
    const replies = [
      json(200, { two_step_required: true, challenge: "acp_c_x", challenge_expires_at: "2026-12-06T10:05:00Z" }),
      json(200, {
        access_token: "a",
        refresh_token: "r",
        membership_id: "m",
        tenant_id: "t",
        two_step_setup_required: false,
      }),
    ];
    const fetchImpl = vi.fn(async () => replies.shift());
    const auth = await serviceWith(fetchImpl);
    const first = await auth.login({ identifier: "ama@example.test", password: "pw" });
    expect(first.twoStep.challenge).toBe("acp_c_x");
    expect(auth.isSignedIn()).toBe(false);
    await auth.loginTwoStep({ challenge: "acp_c_x", code: "123456" });
    const [url, init] = fetchImpl.mock.calls[1];
    expect(url).toBe("http://api/api/v1/auth/login/two-step");
    expect(JSON.parse(init.body)).toEqual({ challenge: "acp_c_x", code: "123456" });
    expect(auth.isSignedIn()).toBe(true);
    expect(auth.needsTwoStepSetup()).toBe(false);
  });

  it("remembers that the session may only set up two-step", async () => {
    const auth = await serviceWith(async () =>
      json(200, { access_token: "a", refresh_token: "r", two_step_setup_required: true }),
    );
    await auth.login({ identifier: "ama@example.test", password: "pw" });
    expect(auth.needsTwoStepSetup()).toBe(true);
    await auth.twoStepSetUp();
    expect(auth.needsTwoStepSetup()).toBe(false);
    expect(auth.isSignedIn()).toBe(true);
  });

  it("remembers that a first password must be replaced, until it is", async () => {
    const auth = await serviceWith(async () =>
      json(200, { access_token: "a", refresh_token: "r", password_change_required: true }),
    );
    await auth.login({ identifier: "ama@example.test", password: "pw" });
    expect(auth.needsNewPassword()).toBe(true);
    await auth.passwordChanged();
    expect(auth.needsNewPassword()).toBe(false);
    expect(auth.isSignedIn()).toBe(true);
  });
});
