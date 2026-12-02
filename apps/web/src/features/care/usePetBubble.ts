import { useCallback, useEffect, useState } from "react";

import type { CareAction, CareActionResult, Home } from "../../shared";
import { givenCare, heard, isFirstVisit, sameOutcome, tickled } from "./bubble";
import type { LastOutcome } from "./bubble";
import { startRestRounds } from "./restRounds";

interface Said {
  last: LastOutcome | null;
  luck: number;
  round: number;
  /** A care has been applied since Casa opened: the first visit's introduction is over. */
  careGiven: boolean;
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
export function usePetBubble(
  pet: Pick<NonNullable<Home["pet"]>, "discovered">,
  streak: Pick<Home["streak"], "best" | "today">,
) {
  const [said, setSaid] = useState<Said>(() => ({
    last: null,
    luck: Math.random(),
    round: 0,
    careGiven: false,
  }));
  // Stable, so Casa's care taps (and their lock) live as long as Casa. An answer that
  // adds nothing to a giggle in course leaves it on screen.
  const hear = useCallback((action: CareAction, result: CareActionResult) => {
    setSaid((before) => {
      const next = changed(before, heard(before.last, action, result, Date.now()));
      const careGiven = givenCare(next.careGiven, result);
      return careGiven === next.careGiven ? next : { ...next, careGiven };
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
  // The introduction of the house lasts until the first care, whether Casa learns it from
  // its own read (`isFirstVisit`) or from the care it has just seen.
  const firstVisit = !said.careGiven && isFirstVisit(pet, streak);
  return { last: said.last, luck: said.luck, round: said.round, firstVisit, hear, hearTickle };
}
