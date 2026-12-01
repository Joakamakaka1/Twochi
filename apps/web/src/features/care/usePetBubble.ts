import { useCallback, useEffect, useState } from "react";

import type { CareAction, CareActionResult } from "../../shared";
import { heard, tickled } from "./bubble";
import type { LastOutcome } from "./bubble";
import { startRestRounds } from "./restRounds";

/**
 * What the pet's bubble needs besides the pet: the last care outcome, a luck drawn again
 * with each one, and the round the bubble is in. The luck picks where among the phrases
 * of a situation the bubble starts and how it goes through them; the round moves it to
 * the next every 20 to 30 seconds, so a pet left alone does not repeat itself.
 */
export function usePetBubble() {
  const [said, setSaid] = useState<{ last: LastOutcome | null; luck: number; round: number }>(() => ({
    last: null,
    luck: Math.random(),
    round: 0,
  }));
  // Stable, so Casa's care taps (and their lock) live as long as Casa. An answer that
  // adds nothing to a giggle in course leaves it on screen.
  const hear = useCallback((action: CareAction, result: CareActionResult) => {
    setSaid((before) => {
      const last = heard(before.last, action, result, Date.now());
      return last === before.last ? before : { last, luck: Math.random(), round: 0 };
    });
  }, []);
  // A fit of tickles keeps its giggle (and its luck) while it goes on.
  const hearTickle = useCallback(() => {
    setSaid((before) => {
      const last = tickled(before.last, Date.now());
      return last === before.last ? before : { last, luck: Math.random(), round: 0 };
    });
  }, []);
  // The rounds begin again with each new luck, so the phrase that follows an outcome
  // lasts as long as any other.
  useEffect(
    () =>
      startRestRounds(() => {
        setSaid((before) => ({ ...before, round: before.round + 1 }));
      }, Math.random),
    [said.luck],
  );
  return { last: said.last, luck: said.luck, round: said.round, hear, hearTickle };
}
