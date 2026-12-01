import { texts } from "../../shared";
import type { Home } from "../../shared";
import { STREAK_ICON, STREAK_START_ICON } from "./icons";
import styles from "./StreakBadge.module.css";

/**
 * The couple's streak, the days in a row on which both cared for their pet, with the best
 * one they ever had and, below, whether today counts or who still has to care. With no
 * streak, it invites them to start instead of showing a zero.
 */
export function StreakBadge({ streak }: { streak: Home["streak"] }) {
  const started = streak.current > 0;
  return (
    <span className={styles.badge} data-started={started || undefined}>
      <span>
        <span aria-hidden="true">{started ? STREAK_ICON : STREAK_START_ICON}</span>{" "}
        {started ? texts.care.streakDays(streak.current) : texts.care.streakStart}
        {streak.best > 0 && ` ${texts.care.streakBest(streak.best)}`}
      </span>
      <span className={styles.today}>{texts.care.streakToday[streak.today]}</span>
    </span>
  );
}
