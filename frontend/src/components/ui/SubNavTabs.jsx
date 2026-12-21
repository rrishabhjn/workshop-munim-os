const LAYOUT_CLASS = {
  "grid-4": "grid grid-cols-2 sm:grid-cols-4 gap-1",
  "grid-3": "grid grid-cols-3 gap-1",
  "grid-2": "grid grid-cols-2 gap-1",
  wrap: "flex items-center gap-1 flex-wrap",
};

/**
 * Shared sub-navigation tab bar rendered as native buttons with uniform active/inactive states.
 */
export default function SubNavTabs({
  tabs,
  activeId,
  onChange,
  layout = "wrap",
  rightSlot = null,
  ariaLabel = "Section navigation",
}) {
  const nav = (
    <nav
      aria-label={ariaLabel}
      className={`bg-white p-1 rounded-lg border border-stone-200 shadow-sm ${
        LAYOUT_CLASS[layout] || LAYOUT_CLASS.wrap
      }`}
    >
      {(tabs || []).map((t) => {
        const Icon = t.icon;
        const isActive = t.id === activeId;
        return (
          <button
            key={t.id}
            type="button"
            aria-current={isActive ? "page" : undefined}
            onClick={() => onChange(t.id)}
            className={`min-h-[44px] px-3 rounded-md text-xs font-bold inline-flex items-center justify-center gap-1.5 tabular-nums transition ${
              isActive
                ? "bg-tfc-oxblood text-tfc-linen shadow-sm"
                : "text-stone-600 hover:text-stone-900 hover:bg-stone-100"
            }`}
          >
            {Icon && <Icon className="w-3.5 h-3.5 shrink-0" />}
            <span>{t.label}</span>
          </button>
        );
      })}
    </nav>
  );

  if (!rightSlot) return nav;

  return (
    <div className="flex items-center justify-between gap-2 flex-wrap">
      {nav}
      {rightSlot}
    </div>
  );
}
