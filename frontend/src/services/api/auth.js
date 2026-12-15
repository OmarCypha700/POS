import { APP_VERSION, detectPlatform } from "@/lib/config";

import { api as defaultApi } from "./client";

function deviceInfo(store, label) {
  return {
    installation_id: store.installationId(),
    platform: detectPlatform(),
    label: label || (typeof navigator !== "undefined" ? navigator.platform : "") || "Device",
    app_version: APP_VERSION,
  };
}

const SESSION_FIELDS = [
  "access_token",
  "access_expires_at",
  "refresh_token",
  "refresh_expires_at",
  "device_id",
  "membership_id",
  "tenant_id",
  // Step 5.5: this session may only set up two-step sign-in (the business requires it).
  "two_step_setup_required",
  // Step 9.2: signed in with a first password; only choosing one's own is allowed.
  "password_change_required",
];

function pickSession(data) {
  return Object.fromEntries(SESSION_FIELDS.map((k) => [k, data[k]]));
}

/** Auth operations. Accepts an api client so tests can inject one. */
export function createAuthService(api = defaultApi) {
  const store = api.store;
  return {
    /** Register a business and its owner; signs this device in (ADR-046). */
    async signup({ businessName, ownerName, email, phone, password, businessType }) {
      const data = await api.post(
        "/api/v1/auth/signup",
        {
          business_name: businessName,
          owner_name: ownerName,
          email: email || null,
          phone: phone || null,
          password,
          business_type: businessType || "",
          device: deviceInfo(store),
        },
        { auth: false },
      );
      await store.setSession(pickSession(data));
      return data;
    },

    async login({ identifier, password, organisationId }) {
      const data = await api.post(
        "/api/v1/auth/login",
        {
          identifier,
          password,
          organisation_id: organisationId || null,
          device: deviceInfo(store),
        },
        { auth: false },
      );
      // Step 5.5: the account has two-step sign-in; nothing is signed in until the code.
      if (data.two_step_required) return { twoStep: data };
      await store.setSession(pickSession(data));
      return data;
    },

    /** The code step of signing in: a 6-digit code from the app, or a recovery code. */
    async loginTwoStep({ challenge, code }) {
      const data = await api.post("/api/v1/auth/login/two-step", { challenge, code }, { auth: false });
      await store.setSession(pickSession(data));
      return data;
    },

    /** True while this session can only set up two-step sign-in. */
    needsTwoStepSetup: () => Boolean(store.getSession()?.two_step_setup_required),

    /** Two-step is now set up: the session is an ordinary one (the server agrees). */
    async twoStepSetUp() {
      const session = store.getSession();
      if (session) await store.setSession({ ...session, two_step_setup_required: false });
    },

    /** True while this session is signed in with a password someone else made. */
    needsNewPassword: () => Boolean(store.getSession()?.password_change_required),

    /** Their own password is set: the session is an ordinary one (the server agrees). */
    async passwordChanged() {
      const session = store.getSession();
      if (session) await store.setSession({ ...session, password_change_required: false });
    },

    async logout() {
      try {
        await api.post("/api/v1/auth/logout");
      } finally {
        await store.clearSession();
      }
    },

    /**
     * Whether this server lets anyone create a business. A shop's own local
     * server never does (doc 17); when the server cannot be reached, assume it
     * does, as the cloud does.
     */
    async signupOpen() {
      try {
        const data = await api.request("/api/v1/auth/installation", { auth: false });
        return data?.signup_open !== false;
      } catch {
        return true;
      }
    },

    /** The business types to offer, with the modules each starts without (doc 27 §5.4).
     * Empty if the server can't be asked: the type is optional. */
    async businessTypes() {
      try {
        const data = await api.request("/api/v1/auth/installation", { auth: false });
        return data?.business_types ?? [];
      } catch {
        return [];
      }
    },

    me: () => api.get("/api/v1/auth/me"),
    isSignedIn: () => Boolean(store.getSession()?.refresh_token),
  };
}

export const auth = createAuthService();
