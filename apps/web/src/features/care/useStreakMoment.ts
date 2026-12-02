import { useState } from "react";

import type { Home } from "../../shared";
import { seeStreak } from "./streakMoment";
import type { StreakSeen } from "./streakMoment";

/**
 * What the streak shows now and the moment that came with it, remembering what it saw
 * before. A badge that mounts with the page has no earlier streak to compare, so it has
 * no moment; the next read that moves the streak may.
 */
export function useStreakMoment(streak: Home["streak"]): StreakSeen {
  const [seen, setSeen] = useState<StreakSeen | null>(null);
  const current = seeStreak(seen, streak);
  if (current !== seen) setSeen(current);
  return current;
}
