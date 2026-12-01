import { texts } from "../../shared";
import type { CareActionResult } from "../../shared";
import styles from "./CareDeltas.module.css";
import { NEED_ICONS } from "./icons";
import { needRaises } from "./needRaises";
import { useCareDeltas } from "./useCareDeltas";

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
  const shown = useCareDeltas(care);
  const raises = shown === null ? [] : needRaises(shown.deltas);
  const said = raises.map(({ need, amount }) => texts.care.raisedNeed(texts.care.needs[need], amount));
  return (
    <>
      {shown !== null && raises.length > 0 && (
        // Keyed by the care, so the next one starts its motion again.
        <div key={shown.at} className={styles.layer} aria-hidden="true">
          {raises.map(({ need, amount }) => (
            <span key={need} className={styles.raise}>
              {NEED_ICONS[need]}
              {`+${String(amount)}`}
            </span>
          ))}
        </div>
      )}
      <div aria-live="polite" className={styles.announcement}>
        {shown !== null && said.length > 0 && <span key={shown.at}>{texts.care.raisedNeeds(said.join(", "))}</span>}
      </div>
    </>
  );
}
