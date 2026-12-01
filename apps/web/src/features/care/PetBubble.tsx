import { useState } from "react";

import { spoken } from "./bubble";
import type { Spoken } from "./bubble";
import styles from "./PetBubble.module.css";

/**
 * The speech bubble over the pet: the place where it talks in Casa (GLOSSARY.md,
 * «Bocadillo»; what it says is chooseBubble's). A screen reader is told from a status
 * region that is always there, and only what answers something: an outcome, a failure or
 * a change of state. The phrases that change by themselves (`situation` stays the same)
 * are only drawn, with the bubble hidden from it, so nothing talks without being asked.
 */
export function PetBubble({ text, id, situation }: { text: string | null; id: string; situation: string }) {
  const [told, setTold] = useState<Spoken | null>(null);
  const now = text === null ? told : spoken(told, situation, text);
  if (now !== told) setTold(now);
  return (
    <div className={styles.slot}>
      {text !== null && (
        // Keyed by what it says and why, so a new one pops in instead of changing in place,
        // also the same phrase after a second outcome.
        <p key={`${id}:${text}`} className={styles.bubble} aria-hidden="true">
          {text}
        </p>
      )}
      <div role="status" className={styles.announcement}>
        {/* Keyed by the situation, so the same words about a new one are announced again. */}
        {now !== null && <span key={now.situation}>{now.text}</span>}
      </div>
    </div>
  );
}
