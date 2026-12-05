import { createClient } from "@supabase/supabase-js";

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

export function subscribePendingRequests(listener) {
  pendingListeners.add(listener);
  listener({ pendingCount, mutationCount });
  return () => pendingListeners.delete(listener);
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

export async function apiFetch(path, options = {}) {
  const { responseType, ...fetchOptions } = options;
  const method = String(fetchOptions.method || "GET").toUpperCase();
  const isMutation = method !== "GET" && method !== "HEAD";
  pendingCount += 1;
  if (isMutation) mutationCount += 1;
  notifyPending();

  try {
    const authHeaders = await getAuthHeaders();
    const isFormData = fetchOptions.body instanceof FormData;
    const headers = {
      ...authHeaders,
      ...(isFormData ? {} : { "Content-Type": "application/json" }),
      ...(fetchOptions.headers || {}),
    };

    const resp = await fetch(path, { ...fetchOptions, headers });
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
  } finally {
    pendingCount = Math.max(0, pendingCount - 1);
    if (isMutation) mutationCount = Math.max(0, mutationCount - 1);
    notifyPending();
  }
}
