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
];

function pickSession(data) {
  return Object.fromEntries(SESSION_FIELDS.map((k) => [k, data[k]]));
}

/** Auth operations. Accepts an api client so tests can inject one. */
export function createAuthService(api = defaultApi) {
  const store = api.store;
  return {
    /** Register a business and its owner; signs this device in (ADR-046). */
    async signup({ businessName, ownerName, email, phone, password }) {
      const data = await api.post(
        "/api/v1/auth/signup",
        {
          business_name: businessName,
          owner_name: ownerName,
          email: email || null,
          phone: phone || null,
          password,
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
      await store.setSession(pickSession(data));
      return data;
    },

    async logout() {
      try {
        await api.post("/api/v1/auth/logout");
      } finally {
        await store.clearSession();
      }
    },

    me: () => api.get("/api/v1/auth/me"),
    isSignedIn: () => Boolean(store.getSession()?.refresh_token),
  };
}

export const auth = createAuthService();
