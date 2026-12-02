import { useCallback, useEffect, useMemo, useState } from "react";

import type { CareAction, CareActionResult, Home } from "../../shared";
import {
  BUBBLE_MS,
  currentOutcome,
  givenCare,
  heard,
  isFirstVisit,
  sameOutcome,
  sayingShown,
  seeingStreak,
  tickled,
  waitingFor,
} from "./bubble";
import type { LastOutcome, StreakSaying, StreakTold } from "./bubble";
import { startRestRounds } from "./restRounds";
import { streakMemory } from "./streakMemory";
import type { StreakMemory } from "./streakMemory";

/** What the bubble lives on besides the pet: the last outcome, its luck and round, and what Casa knows of the streak. */
export interface Said {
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

/** What the bubble lives on when Casa opens: no outcome, no streak read yet. */
export function newSaid(): Said {
  return { last: null, luck: Math.random(), round: 0, careGiven: false, told: { seen: null, saying: null }, read: null };
}

/**
 * What the bubble holds once Casa has read `streak` at `at`: nothing new for a read that
 * brings no moment, or one the pet said already (`memory`); with a new one, the pet says it
 * when the care in course has had its say, and with a new luck and the rounds from the
 * start, as with an outcome, unless that care is still talking, whose words keep their luck.
 * `clock` is the time Casa shows: with no care to wait for, the pet begins on it, so it is
 * the first thing seen when Casa opens, not a second later, when the clock ticks.
 */
export function streakRead(before: Said, streak: Home["streak"], at: number, memory: StreakMemory, clock?: number): Said {
  const outcome = currentOutcome(before.last, at);
  const after = outcome === null ? undefined : outcome.at + BUBBLE_MS;
  const told = seeingStreak(before.told, streak, at, {
    after,
    clock,
    alreadySaid: (kind) => memory.has(kind, at),
  });
  const read = { ...before, read: streak };
  if (told === before.told) return read;
  if (told.saying === before.told.saying || after !== undefined) return { ...read, told };
  return { ...read, told, luck: Math.random(), round: 0 };
}

// What the bubble holds once `last` is the last outcome: a new outcome draws a new luck and
// starts its rounds over, and the streak's saying, if it is still to be said, waits for it;
// one that is the same event with only its memory changed (the pettings spent, learned
// during a fit of tickles) leaves the words it was saying.
function changed(before: Said, last: LastOutcome): Said {
  if (last === before.last) return before;
  if (sameOutcome(before.last, last)) return { ...before, last };
  return { ...before, last, luck: Math.random(), round: 0, told: waitingFor(before.told, last) };
}

/** What the bubble holds once the engine answered `action` at `at`: the outcome, and whether a care has been given. */
export function hearing(before: Said, action: CareAction, result: CareActionResult, at: number): Said {
  const next = changed(before, heard(before.last, action, result, at));
  const careGiven = givenCare(next.careGiven, result);
  return careGiven === next.careGiven ? next : { ...next, careGiven };
}

/** What the bubble holds once the pet was tickled at `at`: a fit of tickles keeps its giggle (and its luck) while it goes on. */
export function tickling(before: Said, at: number): Said {
  return changed(before, tickled(before.last, at));
}

/**
 * The streak's saying that Casa has to remember as said at `now`: the one the bubble is
 * showing (`chooseBubble`), if any. What the pet says of the streak is remembered once it
 * is said, not when it is read or due: one that never reaches the bubble (the pet asleep, a
 * care in the way, or left before it began) is said another time.
 */
export function shownSaying(said: Said, now: number, asleep: boolean): StreakSaying | null {
  const { saying } = said.told;
  return saying !== null && sayingShown(saying, currentOutcome(said.last, now), now, asleep) ? saying : null;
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
  const [said, setSaid] = useState<Said>(newSaid);
  // Each read of Casa that moves the streak may bring a moment the pet says once; the badge
  // finds the same ones with the same function (seeStreak), so each counts once in both.
  // Done while rendering, as the badge does (useStreakMoment), so the bubble never shows a
  // frame without the moment.
  if (said.read !== streak) setSaid((before) => streakRead(before, streak, Date.now(), memory, now));
  const shown = shownSaying(said, now, pet.asleep);
  useEffect(() => {
    if (shown !== null) memory.add(shown.kind, shown.readAt);
  }, [memory, shown]);
  const saying: StreakSaying | undefined = said.told.saying ?? undefined;
  // Stable, so Casa's care taps (and their lock) live as long as Casa. An answer that
  // adds nothing to a giggle in course leaves it on screen.
  const hear = useCallback((action: CareAction, result: CareActionResult) => {
    setSaid((before) => hearing(before, action, result, Date.now()));
  }, []);
  // A fit of tickles keeps its giggle (and its luck) while it goes on.
  const hearTickle = useCallback(() => {
    setSaid((before) => tickling(before, Date.now()));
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
