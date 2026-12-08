import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const fakeSbAuth = {
  getSession: vi.fn(),
  refreshSession: vi.fn(),
};

vi.mock("@supabase/supabase-js", () => ({
  createClient: vi.fn(() => ({ auth: fakeSbAuth })),
}));

import { apiFetch, initSupabaseClient, subscribeUnauthorized } from "../lib/api";

describe("apiFetch hardening (timeout, GET retry, 401 refresh)", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(async () => {
    fakeSbAuth.getSession.mockReset();
    fakeSbAuth.refreshSession.mockReset();
    fakeSbAuth.getSession.mockResolvedValue({
      data: { session: { access_token: "tok-initial" } },
    });
    // Ensure initSupabaseClient caches our mocked Supabase client once using a stubbed public-config response.
    globalThis.fetch = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          supabase_url: "https://proj.supabase.co",
          supabase_publishable_key: "sb_publishable_test",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );
    await initSupabaseClient();
    globalThis.fetch.mockReset();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it("aborts and throws timeout error when request exceeds timeoutMs", async () => {
    globalThis.fetch = vi.fn(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            const err = new Error("Aborted");
            err.name = "AbortError";
            reject(err);
          });
        })
    );

    await expect(
      apiFetch("/api/production/overview", { timeoutMs: 25 })
    ).rejects.toThrow("Request timed out. Please try again.");
  });

  it("retries GET once on HTTP 503 and does NOT retry POST on HTTP 503", async () => {
    globalThis.fetch = vi
      .fn()
      .mockResolvedValueOnce(new Response("Service Busy", { status: 503 }))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      );

    const res = await apiFetch("/api/production/overview");
    expect(res).toEqual({ ok: true });
    expect(globalThis.fetch).toHaveBeenCalledTimes(2);

    globalThis.fetch = vi
      .fn()
      .mockResolvedValue(new Response("Bad Gateway", { status: 503 }));

    await expect(
      apiFetch("/api/inventory/load", {
        method: "POST",
        body: JSON.stringify({}),
      })
    ).rejects.toThrow("Bad Gateway");
    expect(globalThis.fetch).toHaveBeenCalledTimes(1);
  });

  it("refreshes session on 401 once and notifies subscribeUnauthorized when refresh fails", async () => {
    // 1) Refresh succeeds -> retries once with fresh token and resolves
    fakeSbAuth.refreshSession.mockResolvedValueOnce({
      data: { session: { access_token: "tok-refreshed" } },
      error: null,
    });
    globalThis.fetch = vi
      .fn()
      .mockResolvedValueOnce(new Response("Expired", { status: 401 }))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ refreshed: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      );

    const okRes = await apiFetch("/api/me");
    expect(okRes).toEqual({ refreshed: true });
    expect(fakeSbAuth.refreshSession).toHaveBeenCalledTimes(1);
    expect(globalThis.fetch.mock.calls[1][1].headers.Authorization).toBe(
      "Bearer tok-refreshed"
    );

    // 2) Refresh fails -> notifies subscribeUnauthorized listeners and throws session-expired error
    fakeSbAuth.refreshSession.mockResolvedValueOnce({
      data: { session: null },
      error: new Error("invalid refresh token"),
    });
    const onUnauth = vi.fn();
    const unsub = subscribeUnauthorized(onUnauth);
    try {
      globalThis.fetch = vi
        .fn()
        .mockResolvedValue(new Response("Unauthorized", { status: 401 }));

      await expect(apiFetch("/api/me")).rejects.toThrow(
        "Session expired — please sign in again."
      );
      expect(onUnauth).toHaveBeenCalledTimes(1);
    } finally {
      unsub();
    }
  });
});
