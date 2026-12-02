import { useCallback, useEffect, useMemo, useState } from "react";

import type { CareAction, CareActionResult, Home } from "../../shared";
import { BUBBLE_MS, currentOutcome, givenCare, heard, isFirstVisit, sameOutcome, sayingDue, seeingStreak, tickled } from "./bubble";
import type { LastOutcome, StreakSaying, StreakTold } from "./bubble";
import { startRestRounds } from "./restRounds";
import { streakMemory } from "./streakMemory";
import type { StreakMemory } from "./streakMemory";

interface Said {
  last: LastOutcome | null;
  luck: number;
  round: number;
  /** A care has been applied since Casa opened: the first visit's introduction is over. */
  careGiven: boolean;
  /** The streak last read and what the pet last said of it (`seeingStreak`). */
  told: StreakTold;
  /** The very streak object last read, to tell a new read from a render. */
  read: Home["streak"] | null;
}

// What the bubble holds once Casa has read `streak` at `at`: nothing new for a read that
// brings no moment, or one the pet said already (`memory`); with a new one, the pet says it
// when the care in course has had its say, and with a new luck and the rounds from the
// start, as with an outcome, unless that care is still talking, whose words keep their luck.
function streakRead(before: Said, streak: Home["streak"], at: number, memory: StreakMemory): Said {
  const outcome = currentOutcome(before.last, at);
  const after = outcome === null ? undefined : outcome.at + BUBBLE_MS;
  const told = seeingStreak(before.told, streak, at, {
    after,
    alreadySaid: (kind) => memory.has(kind, at),
  });
  if (told === before.told) return before;
  if (told.saying === before.told.saying || after !== undefined) return { ...before, told };
  return { ...before, told, luck: Math.random(), round: 0 };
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
 * the next every 20 to 30 seconds (7 to 9 while it introduces the house), so a pet left
 * alone does not repeat itself. What it says of the streak is remembered by pet and day
 * outside Casa's life once it has said it (`now`, in milliseconds, is the clock Casa
 * shows), so mounting Casa again does not say it again.
 */
export function usePetBubble(
  pet: Pick<NonNullable<Home["pet"]>, "discovered" | "id" | "asleep">,
  streak: Home["streak"],
  now: number,
) {
  const memory = useMemo(() => streakMemory(pet.id), [pet.id]);
  const [said, setSaid] = useState<Said>(() => ({
    last: null,
    luck: Math.random(),
    round: 0,
    careGiven: false,
    told: { seen: null, saying: null },
    read: null,
  }));
  // Each read of Casa that moves the streak may bring a moment the pet says once; the badge
  // finds the same ones with the same function (seeStreak), so each counts once in both.
  // Done while rendering, as the badge does (useStreakMoment), so the bubble never shows a
  // frame without the moment.
  if (said.read !== streak) setSaid((before) => streakRead({ ...before, read: streak }, streak, Date.now(), memory));
  // What the pet says of the streak is remembered once it is said, not when it is read:
  // one that is not due while Casa is open (the pet asleep, or left before it began) is
  // said when it is again.
  const saying: StreakSaying | undefined = said.told.saying ?? undefined;
  const sayingNow = saying !== undefined && sayingDue(saying, now, pet.asleep);
  useEffect(() => {
    if (saying !== undefined && sayingNow) memory.add(saying.kind, saying.readAt);
  }, [memory, saying, sayingNow]);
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
  // The introduction of the house lasts until the first care, whether Casa learns it from
  // its own read (`isFirstVisit`) or from the care it has just seen.
  const firstVisit = !said.careGiven && isFirstVisit(pet, streak);
  // The rounds begin again with each new luck, so the phrase that follows an outcome
  // lasts as long as any other; during the introduction they are quick, to read it whole.
  useEffect(
    () =>
      startRestRounds(
        () => {
          setSaid((before) => ({ ...before, round: before.round + 1 }));
        },
        Math.random,
        firstVisit,
      ),
    [said.luck, firstVisit, saying],
  );
  return { last: said.last, luck: said.luck, round: said.round, firstVisit, saying, hear, hearTickle };
}
