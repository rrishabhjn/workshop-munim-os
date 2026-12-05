const TONE_CLASS = {
  neutral: "bg-stone-100 text-stone-700 border-stone-200",
  attention: "bg-amber-50 text-amber-900 border-amber-200",
  done: "bg-emerald-50 text-emerald-800 border-emerald-200",
  alert: "bg-rose-50 text-rose-800 border-rose-200",
  brand: "bg-tfc-blush text-tfc-oxblood border-tfc-blush-border",
};

const DOT_CLASS = {
  neutral: "bg-stone-500",
  attention: "bg-amber-500",
  done: "bg-emerald-600",
  alert: "bg-rose-600",
  brand: "bg-tfc-oxblood",
};

const SIZE_CLASS = {
  xs: "text-[10px] px-1.5 py-0.5",
  sm: "text-[11px] px-2 py-0.5",
};

/**
 * Shared semantic status pill limited to 5 disciplined palette tones.
 */
export default function StatusBadge({
  tone = "neutral",
  size = "sm",
  pill = true,
  icon: Icon = null,
  dot = false,
  className = "",
  children,
}) {
  const toneCls = TONE_CLASS[tone] || TONE_CLASS.neutral;
  const dotCls = DOT_CLASS[tone] || DOT_CLASS.neutral;
  const sizeCls = SIZE_CLASS[size] || SIZE_CLASS.sm;
  const shapeCls = pill ? "rounded-full" : "rounded-md";

  return (
    <span
      className={`border font-semibold inline-flex items-center gap-1 tabular-nums ${toneCls} ${sizeCls} ${shapeCls} ${className}`}
    >
      {dot && <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${dotCls}`} />}
      {Icon && <Icon className="w-3 h-3 shrink-0" />}
      <span>{children}</span>
    </span>
  );
}
