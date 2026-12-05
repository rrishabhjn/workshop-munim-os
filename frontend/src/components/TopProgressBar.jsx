import { useEffect, useState } from "react";
import { subscribePendingRequests } from "../lib/api";

export default function TopProgressBar() {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    let delayTimer = null;
    const unsub = subscribePendingRequests(({ pendingCount, mutationCount }) => {
      if (delayTimer) {
        clearTimeout(delayTimer);
        delayTimer = null;
      }
      if (mutationCount > 0) {
        setVisible(true);
      } else if (pendingCount > 0) {
        delayTimer = setTimeout(() => setVisible(true), 140);
      } else {
        setVisible(false);
      }
    });
    return () => {
      if (delayTimer) clearTimeout(delayTimer);
      unsub();
    };
  }, []);

  if (!visible) return null;

  return (
    <div
      aria-hidden="true"
      className="fixed top-0 inset-x-0 h-[3px] z-[90] pointer-events-none overflow-hidden bg-tfc-espresso/70"
    >
      <div className="h-full w-2/5 bg-tfc-linen animate-progress-slide rounded-full" />
    </div>
  );
}
