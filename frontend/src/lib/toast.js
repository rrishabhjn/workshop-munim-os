let seq = 0;
let toasts = [];
const listeners = new Set();
const timers = new Map();

function cleanMessage(message) {
  return String(message || "").replace(/[*`]/g, "").trim();
}

function notify() {
  const snapshot = [...toasts];
  listeners.forEach((fn) => {
    try {
      fn(snapshot);
    } catch {
      // ignore listener errors
    }
  });
}

function dismiss(id) {
  const t = timers.get(id);
  if (t) {
    clearTimeout(t);
    timers.delete(id);
  }
  toasts = toasts.filter((item) => item.id !== id);
  notify();
}

function push({
  kind = "info",
  message,
  subtitle = null,
  duration,
  actionLabel = null,
  onAction = null,
  secondaryActionLabel = null,
  onSecondaryAction = null,
}) {
  const text = cleanMessage(message);
  if (!text) return null;
  const id = String(++seq);
  const defaultMs =
    kind === "error" ? 0 : actionLabel || secondaryActionLabel ? 6000 : 3500;
  const ms = duration === undefined ? defaultMs : Number(duration);

  const nextItem = {
    id,
    kind,
    message: text,
    subtitle: subtitle ? cleanMessage(subtitle) : null,
    actionLabel: actionLabel || null,
    onAction: typeof onAction === "function" ? onAction : null,
    secondaryActionLabel: secondaryActionLabel || null,
    onSecondaryAction:
      typeof onSecondaryAction === "function" ? onSecondaryAction : null,
  };

  let nextList = [...toasts, nextItem];
  while (nextList.length > 3) {
    const dropped = nextList.shift();
    if (dropped) {
      const dt = timers.get(dropped.id);
      if (dt) {
        clearTimeout(dt);
        timers.delete(dropped.id);
      }
    }
  }
  toasts = nextList;
  notify();

  if (ms > 0) {
    const handle = setTimeout(() => dismiss(id), ms);
    timers.set(id, handle);
  }
  return id;
}

export function subscribeToasts(listener) {
  listeners.add(listener);
  listener([...toasts]);
  return () => listeners.delete(listener);
}

export const toast = {
  success(message, opts = {}) {
    return push({ ...opts, kind: "success", message });
  },
  error(message, opts = {}) {
    return push({ duration: 0, ...opts, kind: "error", message });
  },
  info(message, opts = {}) {
    return push({ ...opts, kind: "info", message });
  },
  dismiss,
  clear() {
    timers.forEach((handle) => clearTimeout(handle));
    timers.clear();
    toasts = [];
    notify();
  },
};
