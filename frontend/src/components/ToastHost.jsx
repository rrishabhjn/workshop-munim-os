import { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Info, Loader2, X } from "lucide-react";
import { parseErrorMessage } from "../lib/api";
import { subscribeToasts, toast } from "../lib/toast";

export default function ToastHost() {
  const [items, setItems] = useState([]);
  const [busyId, setBusyId] = useState(null);

  useEffect(() => subscribeToasts(setItems), []);

  if (!items.length) return null;

  async function handleActionClick(item, actionFn) {
    if (!actionFn || busyId === item.id) return;
    setBusyId(item.id);
    try {
      await actionFn();
      toast.dismiss(item.id);
    } catch (err) {
      toast.error(parseErrorMessage(err, "Action failed."));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div
      aria-live="polite"
      className="fixed top-16 inset-x-3 sm:inset-x-auto sm:right-4 sm:w-96 z-[80] pointer-events-none flex flex-col gap-2"
    >
      {items.map((item) => {
        const isErr = item.kind === "error";
        const isOk = item.kind === "success";
        const toneCls = isErr
          ? "bg-rose-950 text-white border-rose-800"
          : isOk
          ? "bg-emerald-950 text-white border-emerald-800"
          : "bg-tfc-espresso text-tfc-linen border-tfc-terracotta/50";

        return (
          <div
            key={item.id}
            role={isErr ? "alert" : "status"}
            className={`pointer-events-auto rounded-xl border shadow-lg px-3.5 py-2.5 flex items-center gap-2.5 text-xs font-semibold animate-toast-enter ${toneCls}`}
          >
            {isOk ? (
              <CheckCircle2 className="w-4 h-4 text-emerald-300 shrink-0" />
            ) : isErr ? (
              <AlertCircle className="w-4 h-4 text-rose-300 shrink-0" />
            ) : (
              <Info className="w-4 h-4 text-tfc-linen shrink-0" />
            )}

            <div className="flex-1 min-w-0 space-y-0.5">
              {item.subtitle && (
                <div className="text-[11px] opacity-80 italic truncate">
                  {item.subtitle}
                </div>
              )}
              <span className="block break-words leading-snug">
                {item.message}
              </span>
            </div>

            {item.secondaryActionLabel && item.onSecondaryAction && (
              <button
                type="button"
                disabled={busyId === item.id}
                onClick={() => handleActionClick(item, item.onSecondaryAction)}
                className="min-h-[30px] px-2 rounded-lg text-tfc-linen hover:bg-white/10 font-bold text-[11px] underline flex items-center gap-1 shrink-0 disabled:opacity-60 transition"
              >
                <span>{item.secondaryActionLabel}</span>
              </button>
            )}

            {item.actionLabel && item.onAction && (
              <button
                type="button"
                disabled={busyId === item.id}
                onClick={() => handleActionClick(item, item.onAction)}
                className="min-h-[30px] px-2.5 rounded-lg bg-tfc-linen text-tfc-oxblood hover:bg-white font-bold text-[11px] flex items-center gap-1 shrink-0 disabled:opacity-60 transition"
              >
                {busyId === item.id && (
                  <Loader2 className="w-3 h-3 animate-spin" />
                )}
                <span>{item.actionLabel}</span>
              </button>
            )}

            <button
              type="button"
              onClick={() => toast.dismiss(item.id)}
              aria-label="Dismiss notification"
              className="min-h-[28px] min-w-[28px] flex items-center justify-center rounded-lg text-white/70 hover:text-white shrink-0"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
