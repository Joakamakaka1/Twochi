import { useId } from "react";

import { texts } from "../../shared";
import type { Need } from "../../shared";
import { NEED_ICONS } from "./icons";
import type { NeedBar } from "./needBars";
import styles from "./NeedRings.module.css";

// The ring's circle in its own 44×44 box; pathLength 100 makes the dash the value itself.
const RING = { size: 44, radius: 19, stroke: 5 } as const;
const CENTER = RING.size / 2;

/**
 * The five needs as rings that empty as the need goes down. Each one keeps a real
 * `meter` over its ring for screen readers; the needs under 30 say «pide» (the highlighted one
 * in a stronger tag), and the one the pet's bubble hints at (`hinted`, bubble.ts) is
 * highlighted and, when several ask, read out as «es lo que más pide»: with one asking there is
 * nothing to compare it with, and a sick pet may have four.
 */
export function NeedRings({ bars, hinted }: { bars: readonly NeedBar[]; hinted: Need | null }) {
  const severalAsk = bars.filter((bar) => bar.asks).length > 1;
  return (
    <section aria-label={texts.care.needsTitle}>
      <ul className={styles.rings}>
        {bars.map((bar) => (
          <NeedRing key={bar.need} bar={bar} urgent={bar.need === hinted} mostAsked={severalAsk && bar.need === hinted} />
        ))}
      </ul>
    </section>
  );
}

function NeedRing({ bar, urgent, mostAsked }: { bar: NeedBar; urgent: boolean; mostAsked: boolean }) {
  const id = useId();
  const meterId = `${id}-meter`;
  const nameId = `${id}-name`;
  const urgentId = `${id}-urgent`;
  const asksId = `${id}-asks`;
  // The meter holds a whole number: the value is interpolated every second, and a screen reader
  // would read the fraction. The ring itself still moves smoothly.
  const reading = Math.round(bar.value);
  // «Hambre pide», or «Hambre es lo que más pide» for the one that asks the most of several: never both.
  const labelledBy = mostAsked ? `${nameId} ${urgentId}` : bar.asks ? `${nameId} ${asksId}` : nameId;
  return (
    <li className={styles.need} data-asks={bar.asks || undefined} data-urgent={urgent || undefined}>
      <span className={styles.ring}>
        <svg viewBox={`0 0 ${String(RING.size)} ${String(RING.size)}`} aria-hidden="true" className={styles.svg}>
          <circle className={styles.track} cx={CENTER} cy={CENTER} r={RING.radius} strokeWidth={RING.stroke} />
          <circle
            className={styles.fill}
            cx={CENTER}
            cy={CENTER}
            r={RING.radius}
            strokeWidth={RING.stroke}
            pathLength={100}
            strokeDasharray="100"
            strokeDashoffset={100 - bar.value}
            transform={`rotate(-90 ${String(CENTER)} ${String(CENTER)})`}
          />
        </svg>
        <span className={styles.icon} aria-hidden="true">
          {NEED_ICONS[bar.need]}
        </span>
        {/* Named by its label and what the pet asks: «pide», or the hidden «es lo que más pide» for the one asked most of several. */}
        <meter
          id={meterId}
          className={styles.meter}
          min={0}
          max={100}
          value={reading}
          aria-labelledby={labelledBy}
        />
        {mostAsked && (
          <span id={urgentId} hidden>
            {texts.care.asksForMost}
          </span>
        )}
        {bar.asks && (
          <strong id={asksId} className={styles.asks} aria-hidden="true">
            {texts.care.asksFor}
          </strong>
        )}
      </span>
      <label id={nameId} htmlFor={meterId} className={styles.name}>
        {texts.care.needs[bar.need]}
      </label>
    </li>
  );
}
