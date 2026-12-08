/**
 * Generate a client-side UUID/token safe across modern browsers, Node/Vitest, and legacy WebViews.
 */
export function generateIdempotencyKey() {
  try {
    if (typeof globalThis.crypto?.randomUUID === "function") {
      return globalThis.crypto.randomUUID();
    }
  } catch {
    // ignore fallback
  }
  const ts = Date.now().toString(36);
  const rand = Math.random().toString(36).slice(2, 12);
  return `${ts}-${rand}`;
}
