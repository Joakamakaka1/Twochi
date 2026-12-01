import { useEffect, useState } from "react";

import { texts } from "../../shared";
import type { CareActionResult } from "../../shared";
import styles from "./CareDeltas.module.css";
import { needRaises } from "./needRaises";
import { NEED_ICONS } from "./icons";

/** How long the «+N» stay on screen after a care action. */
export const CARE_DELTAS_MS = 1400;

/** What the engine answered to the last care action, and when. */
export interface CareFeedback {
  deltas: CareActionResult["deltas"];
  at: number;
}

/**
 * What the last care action raised, over the stage: a «+N» with the icon of each need
 * (the heart, for the affection) that goes away by itself. The drawing is hidden from
 * screen readers, who get the same in one line from a live region that is always there.
 * With reduced motion the «+N» just appear and go.
 */
export function CareDeltas({ care }: { care: CareFeedback | null }) {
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

  const raises = care === null || care.at === gone ? [] : needRaises(care.deltas);
  const said = raises.map(({ need, amount }) => texts.care.raisedNeed(texts.care.needs[need], amount));
  return (
    <>
      {care !== null && raises.length > 0 && (
        // Keyed by the care, so the next one starts its motion again.
        <div key={care.at} className={styles.layer} aria-hidden="true">
          {raises.map(({ need, amount }) => (
            <span key={need} className={styles.raise}>
              <span className={styles.icon}>{NEED_ICONS[need]}</span>
              {`+${String(amount)}`}
            </span>
          ))}
        </div>
      )}
      <div aria-live="polite" className={styles.announcement}>
        {care !== null && said.length > 0 && <span key={care.at}>{texts.care.raisedNeeds(said.join(", "))}</span>}
      </div>
    </>
  );
}
