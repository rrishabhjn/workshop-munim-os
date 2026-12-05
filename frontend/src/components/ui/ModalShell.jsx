import { useEffect } from "react";
import { X } from "lucide-react";

/**
 * Standard accessible dialog/sheet shell with backdrop dismiss and Escape key handling.
 */
export default function ModalShell({
  open,
  onClose,
  title,
  subtitle = null,
  icon: Icon = null,
  maxWidth = "max-w-md",
  zIndex = "z-50",
  align = "sheet",
  closeLabel = "Close dialog",
  headerRight = null,
  bodyClassName = "space-y-3",
  footer = null,
  footerClassName = "justify-end",
  onSubmit = null,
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

  const CardTag = onSubmit ? "form" : "div";
  const cardProps = onSubmit ? { onSubmit } : {};
  const alignCls =
    align === "center"
      ? "items-center justify-center p-3 sm:p-4"
      : "items-end sm:items-center justify-center p-2 sm:p-4";

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={typeof title === "string" ? title : closeLabel}
      onClick={onClose}
      className={`fixed inset-0 ${zIndex} bg-black/40 flex ${alignCls}`}
    >
      <CardTag
        {...cardProps}
        onClick={(e) => e.stopPropagation()}
        className={`bg-white w-full ${maxWidth} rounded-xl border border-stone-200 shadow-2xl max-h-[90vh] flex flex-col overflow-hidden text-xs`}
      >
        <div className="px-4 py-3 border-b border-stone-200 flex items-center justify-between gap-2 shrink-0 bg-white">
          <div className="min-w-0 flex items-center gap-2">
            {Icon && <Icon className="w-4 h-4 text-tfc-oxblood shrink-0" />}
            <div className="min-w-0">
              <h3 className="font-bold text-sm text-stone-900 truncate">{title}</h3>
              {subtitle && (
                <p className="text-[11px] text-stone-500 truncate">{subtitle}</p>
              )}
            </div>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            {headerRight}
            <button
              type="button"
              onClick={onClose}
              aria-label={closeLabel}
              className="min-h-[40px] min-w-[40px] flex items-center justify-center rounded-lg hover:bg-stone-100 text-stone-600"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className={`p-4 overflow-y-auto flex-1 ${bodyClassName}`}>
          {children}
        </div>

        {footer && (
          <div
            className={`p-3 border-t border-stone-200 flex items-center gap-2 bg-stone-50 shrink-0 ${footerClassName}`}
          >
            {footer}
          </div>
        )}
      </CardTag>
    </div>
  );
}
