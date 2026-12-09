import { API_BASE_URL } from "@/lib/config";

import { sessionStore as defaultStore } from "./session-store";

/**
 * Error from the API, parsed from RFC 9457 problem+json. Branch on `code`
 * (contracts/errors.json), never on the human-readable text.
 */
export class ApiError extends Error {
  /**
   * @param {{ status: number, code: string, title?: string, detail?: string,
   *           errors?: object, body?: object }} init
   */
  constructor({ status, code, title, detail, errors, body }) {
    super(detail || title || code);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.errors = errors;
    this.body = body;
  }
}

async function parseError(response) {
  let body = {};
  try {
    body = await response.json();
  } catch {
    // non-JSON error body
  }
  return new ApiError({
    status: response.status,
    code: body.code || "error",
    title: body.title,
    detail: body.detail,
    errors: body.errors,
    body,
  });
}

/**
 * Small fetch wrapper: bearer token, JSON, problem+json errors, and one transparent
 * refresh-and-retry when the access token has expired (single-flight across callers).
 *
 * @param {{ baseUrl?: string, store?: ReturnType<import('./session-store').createSessionStore>,
 *           fetchImpl?: typeof fetch, onSessionEnded?: () => void }} [options]
 */
export function createApiClient(options = {}) {
  const baseUrl = options.baseUrl ?? API_BASE_URL;
  const store = options.store ?? defaultStore;
  const fetchImpl = options.fetchImpl ?? ((...args) => globalThis.fetch(...args));
  let refreshing = null;

  async function send(path, { method = "GET", body, auth = true, headers = {} }) {
    const finalHeaders = { Accept: "application/json", ...headers };
    if (body !== undefined) finalHeaders["Content-Type"] = "application/json";
    if (auth) {
      const session = store.getSession();
      if (session?.access_token) finalHeaders.Authorization = `Bearer ${session.access_token}`;
    }
    try {
      return await fetchImpl(`${baseUrl}${path}`, {
        method,
        headers: finalHeaders,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch (cause) {
      const error = new ApiError({ status: 0, code: "network_error", detail: "Cannot reach the server." });
      error.cause = cause;
      throw error;
    }
  }

  async function refreshSession() {
    const session = store.getSession();
    if (!session?.refresh_token) return false;
    const response = await send("/api/v1/auth/refresh", {
      method: "POST",
      body: { refresh_token: session.refresh_token },
      auth: false,
    });
    if (!response.ok) {
      await store.clearSession();
      options.onSessionEnded?.();
      return false;
    }
    // Saved before use: the old refresh token is now spent (ADR-035).
    await store.setSession(await response.json());
    return true;
  }

  /**
   * @param {string} path  e.g. "/api/v1/branches" (API paths have no trailing slash)
   * @param {{ method?: string, body?: any, auth?: boolean, headers?: object }} [init]
   */
  async function request(path, init = {}) {
    let response = await send(path, init);
    if (response.status === 401 && init.auth !== false && store.getSession()?.refresh_token) {
      refreshing = refreshing ?? refreshSession().finally(() => (refreshing = null));
      if (await refreshing) response = await send(path, init);
    }
    if (!response.ok) throw await parseError(response);
    if (init.raw) return response;
    if (response.status === 204) return null;
    return response.json();
  }

  return {
    request,
    get: (path) => request(path),
    /** The raw response (for files); errors are still thrown as ApiError. */
    getRaw: (path) => request(path, { raw: true }),
    post: (path, body, init) => request(path, { ...init, method: "POST", body }),
    patch: (path, body, init) => request(path, { ...init, method: "PATCH", body }),
    put: (path, body, init) => request(path, { ...init, method: "PUT", body }),
    delete: (path, init) => request(path, { ...init, method: "DELETE" }),
    store,
  };
}

export const api = createApiClient();
