import { useEffect, useState } from "react";

import type { CareFeedback } from "./CareDeltas";

/** How long the «+N» stay on screen after a care action. */
export const CARE_DELTAS_MS = 1400;

/** The care while its «+N» are still on screen, and null once they have gone. */
export function useCareDeltas(care: CareFeedback | null): CareFeedback | null {
  // The care whose «+N» already went, so an old one does not come back on a re-render.
  const [gone, setGone] = useState<number | null>(null);
  const at = care?.at;
  useEffect(() => {
    if (at === undefined) return;
    const timer = setTimeout(() => {
      setGone(at);
    }, CARE_DELTAS_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [at]);
  return care !== null && care.at !== gone ? care : null;
}
