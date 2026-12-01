import type { Home } from "../../shared";

type Streak = Home["streak"];

/**
 * What a read of the streak just made happen: today has just counted for it
 * (`"counted"`), which beat the couple's record (`"record"`), or nothing worth a moment
 * (`null`).
 */
export type StreakMoment = "counted" | "record" | null;

/**
 * The moment that Casa read again brings, from the streak seen before and the one seen
 * now. Today counts the moment the current streak grows with today counted, which is the
 * second care of the day (or the first one that finds the other already done). The record
 * is beaten when, with it, the best grows over one the couple already had, so every day
 * that a streak is its own record is a beaten one; the very first day of the first streak
 * has none to beat. With nothing seen before (the first read of Casa) or nothing that
 * moved, there is no moment.
 */
export function streakMoment(before: Streak | undefined, after: Streak): StreakMoment {
  if (before === undefined) return null;
  if (after.today !== "counted" || after.current <= before.current) return null;
  return before.best > 0 && after.best > before.best ? "record" : "counted";
}

/** The streak last seen and the moment it made, with how many moments have come so far. */
export interface StreakSeen {
  streak: Streak;
  moment: StreakMoment;
  count: number;
}

const same = (a: Streak, b: Streak) =>
  a.current === b.current && a.best === b.best && a.today === b.today && a.ended === b.ended;

/**
 * What is seen now, given what was seen before and the streak just read: the very same
 * `seen` when the streak is the same (a reread that brings nothing new), so a moment is
 * told once; otherwise the new streak with the moment that came with it. `count` grows
 * with each moment, so the one that follows another can be told apart from it.
 */
export function seeStreak(seen: StreakSeen | null, streak: Streak): StreakSeen {
  if (seen !== null && same(seen.streak, streak)) return seen;
  const moment = streakMoment(seen?.streak, streak);
  return { streak, moment, count: (seen?.count ?? 0) + (moment === null ? 0 : 1) };
}
