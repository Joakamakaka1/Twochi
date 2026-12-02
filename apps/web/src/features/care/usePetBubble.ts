import { useCallback, useEffect, useState } from "react";

import type { CareAction, CareActionResult } from "../../shared";
import { givenCare, heard, sameOutcome, tickled } from "./bubble";
import type { LastOutcome } from "./bubble";
import { startRestRounds } from "./restRounds";

interface Said {
  last: LastOutcome | null;
  luck: number;
  round: number;
  /** A care has been applied since Casa opened: the first visit's introduction is over. */
  cared: boolean;
}

// What the bubble holds once `last` is the last outcome: a new outcome draws a new luck and
// starts its rounds over; one that is the same event with only its memory changed (the
// pettings spent, learned during a fit of tickles) leaves the words it was saying.
function changed(before: Said, last: LastOutcome): Said {
  if (last === before.last) return before;
  return sameOutcome(before.last, last) ? { ...before, last } : { ...before, last, luck: Math.random(), round: 0 };
}

/**
 * What the pet's bubble needs besides the pet: the last care outcome, a luck drawn again
 * with each one, and the round the bubble is in. The luck picks where among the phrases
 * of a situation the bubble starts and how it goes through them; the round moves it to
 * the next every 20 to 30 seconds, so a pet left alone does not repeat itself.
 */
export function usePetBubble() {
  const [said, setSaid] = useState<Said>(() => ({
    last: null,
    luck: Math.random(),
    round: 0,
    cared: false,
  }));
  // Stable, so Casa's care taps (and their lock) live as long as Casa. An answer that
  // adds nothing to a giggle in course leaves it on screen.
  const hear = useCallback((action: CareAction, result: CareActionResult) => {
    setSaid((before) => {
      const next = changed(before, heard(before.last, action, result, Date.now()));
      return { ...next, cared: givenCare(next.cared, result) };
    });
  }, []);
  // A fit of tickles keeps its giggle (and its luck) while it goes on.
  const hearTickle = useCallback(() => {
    setSaid((before) => changed(before, tickled(before.last, Date.now())));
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
  return { last: said.last, luck: said.luck, round: said.round, cared: said.cared, hear, hearTickle };
}
