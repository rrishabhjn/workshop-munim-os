import { useEffect, useState } from "react";
import BrandMark from "./BrandMark";

export const CYCLE_INTERVAL_MS = 650;

export const FURNITURE_PIECES = [
  {
    id: "sofa",
    shapes: (
      <>
        <path d="M5 11V8.5C5 7.12 6.12 6 7.5 6h9C17.88 6 19 7.12 19 8.5V11" />
        <line x1="12" y1="6.5" x2="12" y2="13.5" />
        <path d="M3 12.5C3 11.67 3.67 11 4.5 11h.5c.83 0 1.5.67 1.5 1.5V14h11v-1.5c0-.83.67-1.5 1.5-1.5h.5c.83 0 1.5.67 1.5 1.5V17H3v-4.5Z" />
        <line x1="5" y1="17" x2="5" y2="19.5" />
        <line x1="19" y1="17" x2="19" y2="19.5" />
      </>
    ),
  },
  {
    id: "bed",
    shapes: (
      <>
        <path d="M4 12V7.5C4 6.67 4.67 6 5.5 6h13c.83 0 1.5.67 1.5 1.5V12" />
        <rect x="6.5" y="9" width="4.5" height="3" rx="1" />
        <rect x="13" y="9" width="4.5" height="3" rx="1" />
        <path d="M3 13.5C3 12.67 3.67 12 4.5 12h15c.83 0 1.5.67 1.5 1.5V17H3v-3.5Z" />
        <line x1="5" y1="17" x2="5" y2="19.5" />
        <line x1="19" y1="17" x2="19" y2="19.5" />
      </>
    ),
  },
  {
    id: "table",
    shapes: (
      <>
        <rect x="2.5" y="8" width="19" height="3" rx="0.75" />
        <line x1="5" y1="13" x2="19" y2="13" />
        <line x1="5" y1="11" x2="4.5" y2="19" />
        <line x1="19" y1="11" x2="19.5" y2="19" />
        <line x1="8" y1="13" x2="8" y2="17" />
        <line x1="16" y1="13" x2="16" y2="17" />
      </>
    ),
  },
  {
    id: "armchair",
    shapes: (
      <>
        <path d="M7.5 11.5V6.5C7.5 5.4 8.4 4.5 9.5 4.5h5c1.1 0 2 .9 2 2v5" />
        <path d="M5 12c0-.83.67-1.5 1.5-1.5h.5c.83 0 1.5.67 1.5 1.5v2h7v-2c0-.83.67-1.5 1.5-1.5h.5c.83 0 1.5.67 1.5 1.5v4.5H5V12Z" />
        <line x1="7" y1="16.5" x2="6.25" y2="19.5" />
        <line x1="17" y1="16.5" x2="17.75" y2="19.5" />
      </>
    ),
  },
  {
    id: "wardrobe",
    shapes: (
      <>
        <rect x="5" y="3.5" width="14" height="15" rx="1" />
        <line x1="12" y1="3.5" x2="12" y2="14.5" />
        <line x1="5" y1="14.5" x2="19" y2="14.5" />
        <line x1="9.75" y1="8.5" x2="9.75" y2="10.75" />
        <line x1="14.25" y1="8.5" x2="14.25" y2="10.75" />
        <line x1="10.5" y1="16.5" x2="13.5" y2="16.5" />
        <line x1="7" y1="18.5" x2="7" y2="20.5" />
        <line x1="17" y1="18.5" x2="17" y2="20.5" />
      </>
    ),
  },
];

/**
 * Displays a cycling architectural furniture outline loader for startup splash
 * screens and inline portal loading cards.
 */
export default function FurnitureLoader({
  variant = "inline",
  label = "Loading Workshop OS",
  className = "",
}) {
  const [cycle, setCycle] = useState({ activeIdx: 0, prevIdx: null });

  useEffect(() => {
    const id = window.setInterval(() => {
      setCycle((prev) => ({
        activeIdx: (prev.activeIdx + 1) % FURNITURE_PIECES.length,
        prevIdx: prev.activeIdx,
      }));
    }, CYCLE_INTERVAL_MS);
    return () => window.clearInterval(id);
  }, []);

  const isSplash = variant === "splash";
  const stageSizeCls = isSplash ? "h-9 w-9" : "h-7 w-7";
  const iconSizeCls = isSplash ? "w-8 h-8" : "w-6 h-6";

  const iconStage = (
    <div
      aria-hidden="true"
      data-testid="furniture-loader-stage"
      data-active-piece={FURNITURE_PIECES[cycle.activeIdx].id}
      className={`relative ${stageSizeCls} overflow-hidden text-tfc-oxblood`}
    >
      {FURNITURE_PIECES.map((piece, idx) => {
        const stateCls =
          idx === cycle.activeIdx
            ? "tfc-furniture-active"
            : idx === cycle.prevIdx
            ? "tfc-furniture-exiting"
            : "tfc-furniture-parked";
        return (
          <div key={piece.id} className={`tfc-furniture-layer ${stateCls}`}>
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.65"
              strokeLinecap="round"
              strokeLinejoin="round"
              className={iconSizeCls}
            >
              {piece.shapes}
            </svg>
          </div>
        );
      })}
    </div>
  );

  if (isSplash) {
    return (
      <div
        role="status"
        aria-live="polite"
        className={`min-h-screen bg-tfc-linen flex flex-col items-center justify-center p-6 text-stone-600 ${className}`}
      >
        <BrandMark variant="v10c-oxblood" className="w-36" />
        <div className="mt-6 flex flex-col items-center gap-2.5">
          {iconStage}
          {label && (
            <div className="text-xs font-semibold tracking-wide uppercase text-stone-500">
              {label}
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className={`flex flex-col items-center justify-center gap-2 text-center ${className}`}
    >
      {iconStage}
      {label && (
        <div className="text-xs font-medium text-stone-500">{label}</div>
      )}
    </div>
  );
}
