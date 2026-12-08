import { createClient } from "@supabase/supabase-js";
import { generateIdempotencyKey } from "./idempotency";

export { generateIdempotencyKey };

const SUPABASE_URL = import.meta.env.VITE_SUPABASE_URL || "";
const SUPABASE_PUBLISHABLE_KEY =
  import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY || "";

export let supabase =
  SUPABASE_URL && SUPABASE_PUBLISHABLE_KEY
    ? createClient(SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY)
    : null;

let initPromise = null;
let pendingCount = 0;
let mutationCount = 0;
const pendingListeners = new Set();
const unauthorizedListeners = new Set();

function notifyPending() {
  const snapshot = { pendingCount, mutationCount };
  pendingListeners.forEach((fn) => {
    try {
      fn(snapshot);
    } catch {
      // ignore subscriber failure
    }
  });
}

function notifyUnauthorized(message) {
  unauthorizedListeners.forEach((fn) => {
    try {
      fn(message);
    } catch {
      // ignore subscriber failure
    }
  });
  if (typeof window !== "undefined" && typeof CustomEvent === "function") {
    try {
      window.dispatchEvent(
        new CustomEvent("tfc:unauthorized", { detail: { message } })
      );
    } catch {
      // ignore in non-browser envs
    }
  }
}

export function subscribePendingRequests(listener) {
  pendingListeners.add(listener);
  listener({ pendingCount, mutationCount });
  return () => pendingListeners.delete(listener);
}

export function subscribeUnauthorized(listener) {
  unauthorizedListeners.add(listener);
  return () => unauthorizedListeners.delete(listener);
}

export function parseErrorMessage(err, fallback = "Something went wrong.") {
  const raw = String(err?.message || (typeof err === "string" ? err : "") || "").trim();
  if (!raw) return fallback;
  let msg = raw;
  if (raw.startsWith("{")) {
    try {
      const parsed = JSON.parse(raw);
      msg =
        parsed?.detail ||
        parsed?.message ||
        parsed?.error?.message ||
        raw;
    } catch {
      msg = raw;
    }
  }
  const cleaned = String(msg).replace(/[*`]/g, "").trim();
  return cleaned || fallback;
}

export function getSupabaseClient() {
  return supabase;
}

export async function initSupabaseClient() {
  if (supabase) return supabase;
  if (!initPromise) {
    initPromise = fetch("/api/public-config")
      .then((r) => (r.ok ? r.json() : null))
      .then((cfg) => {
        if (cfg?.supabase_url && cfg?.supabase_publishable_key) {
          supabase = createClient(
            cfg.supabase_url,
            cfg.supabase_publishable_key
          );
        }
        return supabase;
      })
      .catch(() => null);
  }
  return initPromise;
}

export function getTelegramInitData() {
  return window.Telegram?.WebApp?.initData || "";
}

async function getAuthHeaders() {
  const tgInit = getTelegramInitData();
  if (tgInit) {
    return { "X-Telegram-Init-Data": tgInit };
  }
  const sb = supabase || (await initSupabaseClient());
  if (sb) {
    const { data } = await sb.auth.getSession();
    const token = data?.session?.access_token;
    if (token) {
      return { Authorization: `Bearer ${token}` };
    }
  }
  return {};
}

function defaultTimeoutMs(path, fetchOptions) {
  const isLongPath =
    typeof path === "string" &&
    (path.startsWith("/api/agent/turn") || path.startsWith("/api/attendance/upload"));
  if (fetchOptions.body instanceof FormData || isLongPath) {
    return 120000;
  }
  return 45000;
}

async function fetchWithTimeout(path, options, timeoutMs) {
  const controller = new AbortController();
  let timedOut = false;
  let callerAbortHandler = null;
  if (options.signal) {
    if (options.signal.aborted) {
      controller.abort();
    } else {
      callerAbortHandler = () => controller.abort();
      options.signal.addEventListener("abort", callerAbortHandler, { once: true });
    }
  }
  const timerId = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  try {
    return await fetch(path, { ...options, signal: controller.signal });
  } catch (err) {
    if (timedOut) {
      throw new Error("Request timed out. Please try again.");
    }
    throw err;
  } finally {
    clearTimeout(timerId);
    if (options.signal && callerAbortHandler) {
      options.signal.removeEventListener("abort", callerAbortHandler);
    }
  }
}

export async function apiFetch(path, options = {}) {
  const { responseType, timeoutMs: customTimeoutMs, ...fetchOptions } = options;
  const method = String(fetchOptions.method || "GET").toUpperCase();
  const isMutation = method !== "GET" && method !== "HEAD";
  const timeoutMs =
    typeof customTimeoutMs === "number" && customTimeoutMs > 0
      ? customTimeoutMs
      : defaultTimeoutMs(path, fetchOptions);

  pendingCount += 1;
  if (isMutation) mutationCount += 1;
  notifyPending();

  try {
    const isFormData = fetchOptions.body instanceof FormData;
    let authHeaders = await getAuthHeaders();
    let didGetRetry = false;
    let didAuthRefresh = false;

    while (true) {
      const headers = {
        ...authHeaders,
        ...(isFormData ? {} : { "Content-Type": "application/json" }),
        ...(fetchOptions.headers || {}),
      };

      let resp;
      try {
        resp = await fetchWithTimeout(path, { ...fetchOptions, headers }, timeoutMs);
      } catch (err) {
        const isTimeout = err?.message === "Request timed out. Please try again.";
        const isAbort = err?.name === "AbortError" && !isTimeout;
        if (!isMutation && !isAbort && !isTimeout && !didGetRetry) {
          didGetRetry = true;
          await new Promise((r) => setTimeout(r, 500));
          continue;
        }
        throw err;
      }

      if (resp.status === 401) {
        const tgInit = getTelegramInitData();
        const sb = !tgInit ? supabase || (await initSupabaseClient()) : null;
        if (!didAuthRefresh && sb && typeof sb.auth?.refreshSession === "function") {
          didAuthRefresh = true;
          try {
            const refreshed = await sb.auth.refreshSession();
            const freshToken = refreshed?.data?.session?.access_token;
            if (!refreshed?.error && freshToken) {
              authHeaders = { Authorization: `Bearer ${freshToken}` };
              continue;
            }
          } catch {
            // fall through to unauthorized notification
          }
        }
        const expiredMsg = "Session expired — please sign in again.";
        notifyUnauthorized(expiredMsg);
        throw new Error(expiredMsg);
      }

      if (!isMutation && (resp.status === 502 || resp.status === 503 || resp.status === 504) && !didGetRetry) {
        didGetRetry = true;
        await new Promise((r) => setTimeout(r, 500));
        continue;
      }

      if (!resp.ok) {
        const errText = await resp.text();
        throw new Error(errText || `HTTP ${resp.status}`);
      }
      if (responseType === "blob") {
        return resp.blob();
      }
      const ct = resp.headers.get("content-type") || "";
      if (ct.includes("application/json")) {
        return resp.json();
      }
      return resp.text();
    }
  } finally {
    pendingCount = Math.max(0, pendingCount - 1);
    if (isMutation) mutationCount = Math.max(0, mutationCount - 1);
    notifyPending();
  }
}
