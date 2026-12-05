import { useEffect } from "react";
import { X } from "lucide-react";

/**
 * Standard right-aligned slide-over drawer with backdrop dismiss and Escape key handling.
 */
export default function DrawerShell({
  open,
  onClose,
  title = null,
  subtitle = null,
  icon: Icon = null,
  headerExtra = null,
  maxWidth = "max-w-md",
  zIndex = "z-50",
  panelBg = "bg-white",
  ariaLabel = "Side panel",
  closeLabel = "Close panel",
  bodyClassName = "p-4 overflow-y-auto flex-1",
  children,
}) {
  useEffect(() => {
    if (!open || !onClose) return undefined;
    function handleKeyDown(e) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={typeof title === "string" ? title : ariaLabel}
      className={`fixed inset-0 ${zIndex} flex justify-end`}
    >
      <div
        onClick={onClose}
        className="fixed inset-0 bg-black/40 backdrop-blur-[1px]"
      />
      <div
        onClick={(e) => e.stopPropagation()}
        className={`relative z-10 ${panelBg} w-full ${maxWidth} h-full flex flex-col shadow-2xl border-l border-stone-200`}
      >
        {title ? (
          <>
            <div className="p-4 border-b border-stone-200 flex items-center justify-between gap-2 bg-white shrink-0">
              <div className="flex items-start gap-2 min-w-0">
                {Icon && (
                  <Icon className="w-5 h-5 text-tfc-oxblood shrink-0 mt-0.5" />
                )}
                <div className="min-w-0">
                  <h2 className="font-bold text-base text-stone-900">
                    {title}
                  </h2>
                  {subtitle && (
                    <p className="text-xs text-stone-500">{subtitle}</p>
                  )}
                  {headerExtra}
                </div>
              </div>
              <button
                type="button"
                onClick={onClose}
                aria-label={closeLabel}
                className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-lg hover:bg-stone-100 text-stone-600 shrink-0"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className={bodyClassName}>{children}</div>
          </>
        ) : (
          children
        )}
      </div>
    </div>
  );
}
