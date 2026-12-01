import { useState } from "react";

import { texts } from "../../shared";
import type { Home } from "../../shared";
import { STREAK_ICON, STREAK_START_ICON } from "./icons";
import styles from "./StreakBadge.module.css";
import { seeStreak } from "./streakMoment";
import type { StreakMoment, StreakSeen } from "./streakMoment";

// With no streak the badge invites them to start; the day after one broke it says so, and
// after that, or one that never was, to start another.
function headline({ current, best, ended }: Home["streak"]): string {
  if (current > 0) return texts.care.streakDays(current);
  if (ended > 0) return texts.care.streakEnded(ended);
  return best > 0 ? texts.care.streakRestart : texts.care.streakStart;
}

// What a screen reader is told when the streak has a moment, with the days it stands at.
function announcement(moment: Exclude<StreakMoment, null>, current: number): string {
  const said = moment === "record" ? texts.care.streakRecordNow : texts.care.streakCountedNow;
  return `${said} ${texts.care.streakDays(current)}`;
}

/**
 * The couple's streak, the days in a row on which both cared for their pet, with the best
 * one they ever had and, below, whether today counts or who still has to care. With no
 * streak, it invites them to start (or start again) instead of showing a zero; the day
 * after one broke, it says how long it was.
 *
 * When Casa is read again and today has just counted, or the record has been beaten
 * (streakMoment), the badge pulses once, unless the person asks for less motion, and a
 * status region tells a screen reader once. The same read twice makes no second moment.
 */
export function StreakBadge({ streak }: { streak: Home["streak"] }) {
  const [seen, setSeen] = useState<StreakSeen | null>(null);
  const now = seeStreak(seen, streak);
  if (now !== seen) setSeen(now);
  const started = streak.current > 0;
  return (
    <span className={styles.root}>
      {/* Keyed by the count of moments, so each one starts its pulse again. */}
      <span key={now.count} className={styles.badge} data-started={started || undefined} data-moment={now.moment ?? undefined}>
        <span>
          <span aria-hidden="true">{started ? STREAK_ICON : STREAK_START_ICON}</span> {headline(streak)}
          {streak.best > 0 && ` ${texts.care.streakBest(streak.best)}`}
        </span>
        <span className={styles.today}>{texts.care.streakToday[streak.today]}</span>
      </span>
      {/* Always there, so the text that arrives is announced; keyed so the next moment is too. */}
      <span role="status" className={styles.announcement}>
        {now.moment !== null && <span key={now.count}>{announcement(now.moment, streak.current)}</span>}
      </span>
    </span>
  );
}
