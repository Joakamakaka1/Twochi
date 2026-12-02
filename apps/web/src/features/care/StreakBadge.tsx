import { texts } from "../../shared";
import type { Home } from "../../shared";
import { STREAK_ICON, STREAK_START_ICON } from "./icons";
import styles from "./StreakBadge.module.css";
import type { StreakMoment } from "./streakMoment";
import { useStreakMoment } from "./useStreakMoment";

// With no streak the badge invites them to start; the day after one broke it says so, and
// after that, or one that never was, to start another.
function headline({ current, best, ended }: Home["streak"]): string {
  if (current > 0) return texts.care.streakDays(current);
  if (ended > 0) return texts.care.streakEnded(ended);
  return best > 0 ? texts.care.streakRestart : texts.care.streakStart;
}

// The record is worth saying when it is more than the streak the person is looking at: the
// current one, or, with none going, the one that ended (the same days already say it).
function bestToShow({ current, best, ended }: Home["streak"]): number | null {
  return best > (current > 0 ? current : ended) ? best : null;
}

function announcement(moment: Exclude<StreakMoment, null>, current: number): string {
  const days = texts.care.streakDays(current);
  return moment === "record" ? texts.care.streakRecordNow(days) : texts.care.streakCountedNow(days);
}

/**
 * The couple's streak, the days in a row on which both cared for their pet, with the best
 * one they ever had when it is more than the current one, or than the one that just ended
 * when none is going (when they are the same the days already say it) and, below, whether today counts or who still has to care. With no
 * streak, it invites them to start (or start again) instead of showing a zero; the day
 * after one broke, it says how long it was.
 *
 * When Casa is read again and today has just counted, or the record has been beaten
 * (streakMoment), the badge pulses once, unless the person asks for less motion, and a
 * status region tells a screen reader once. The same read twice makes no second moment.
 */
export function StreakBadge({ streak }: { streak: Home["streak"] }) {
  const seen = useStreakMoment(streak);
  const started = streak.current > 0;
  const best = bestToShow(streak);
  return (
    <span className={styles.root}>
      {/* Keyed by the count of moments, so each one starts its pulse again. */}
      <span key={seen.count} className={styles.badge} data-started={started || undefined} data-moment={seen.moment ?? undefined}>
        <span>
          <span aria-hidden="true">{started ? STREAK_ICON : STREAK_START_ICON}</span> {headline(streak)}
          {best !== null && ` ${texts.care.streakBest(best)}`}
        </span>
        <span className={styles.today}>{texts.care.streakToday[streak.today]}</span>
      </span>
      {/* Always there, so the text that arrives is announced; keyed so the next moment is too. */}
      <span role="status" className={styles.announcement}>
        {seen.moment !== null && <span key={seen.count}>{announcement(seen.moment, streak.current)}</span>}
      </span>
    </span>
  );
}
