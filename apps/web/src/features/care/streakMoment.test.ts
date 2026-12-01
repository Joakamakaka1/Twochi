import { describe, expect, it } from "vitest";

import type { Home } from "../../shared";
import { seeStreak, streakMoment } from "./streakMoment";

type Streak = Home["streak"];

const streak = (parts: Partial<Streak> = {}): Streak => ({
  current: 0,
  best: 0,
  today: "both_missing",
  ended: 0,
  ...parts,
});

describe("streakMoment", () => {
  it("says that today has just counted when the second care of the day makes it count", () => {
    const before = streak({ current: 3, best: 8, today: "partner_missing" });
    const after = streak({ current: 4, best: 8, today: "counted" });

    expect(streakMoment(before, after)).toBe("counted");
  });

  it("says that today has just counted for a couple that starts its first streak", () => {
    const before = streak({ today: "partner_missing" });
    const after = streak({ current: 1, best: 1, today: "counted" });

    expect(streakMoment(before, after)).toBe("counted");
  });

  it("says that today has just counted for a couple that starts again after a streak ended", () => {
    const before = streak({ best: 7, ended: 7, today: "you_missing" });
    const after = streak({ current: 1, best: 7, today: "counted" });

    expect(streakMoment(before, after)).toBe("counted");
  });

  it("says that the record has just been beaten when today counts and the best grows", () => {
    const before = streak({ current: 5, best: 5, today: "you_missing" });
    const after = streak({ current: 6, best: 6, today: "counted" });

    expect(streakMoment(before, after)).toBe("record");
  });

  it("does not call the first streak a record: there was none to beat", () => {
    const before = streak({ today: "you_missing" });
    const after = streak({ current: 1, best: 1, today: "counted" });

    expect(streakMoment(before, after)).toBe("counted");
  });

  it("says nothing when nothing changed", () => {
    const same = streak({ current: 4, best: 4, today: "counted" });

    expect(streakMoment(same, { ...same })).toBeNull();
  });

  it("says nothing on the first read, with no earlier streak to compare", () => {
    expect(streakMoment(undefined, streak({ current: 4, best: 4, today: "counted" }))).toBeNull();
  });

  it("says nothing when a care moves only who is missing today", () => {
    const before = streak({ current: 3, best: 3, today: "both_missing" });
    const after = streak({ current: 3, best: 3, today: "partner_missing" });

    expect(streakMoment(before, after)).toBeNull();
  });

  it("says nothing when today was already counted", () => {
    const before = streak({ current: 4, best: 4, today: "counted" });

    expect(streakMoment(before, streak({ current: 4, best: 4, today: "counted" }))).toBeNull();
  });

  it("says nothing when the streak ends", () => {
    const before = streak({ current: 4, best: 6, today: "you_missing" });
    const after = streak({ best: 6, ended: 4, today: "both_missing" });

    expect(streakMoment(before, after)).toBeNull();
  });
});

describe("seeStreak", () => {
  it("starts with no moment on the first read", () => {
    const first = seeStreak(null, streak({ current: 2, best: 2, today: "counted" }));

    expect(first.moment).toBeNull();
    expect(first.count).toBe(0);
  });

  it("holds a moment, and counts it, when a later read makes today count", () => {
    const first = seeStreak(null, streak({ current: 2, best: 5, today: "you_missing" }));
    const second = seeStreak(first, streak({ current: 3, best: 5, today: "counted" }));

    expect(second.moment).toBe("counted");
    expect(second.count).toBe(1);
  });

  it("keeps what it saw when the same streak is read again", () => {
    const first = seeStreak(null, streak({ current: 2, best: 5, today: "you_missing" }));
    const second = seeStreak(first, streak({ current: 3, best: 5, today: "counted" }));

    expect(seeStreak(second, streak({ current: 3, best: 5, today: "counted" }))).toBe(second);
  });

  it("lets the moment go when the streak moves on without one", () => {
    const first = seeStreak(null, streak({ current: 2, best: 5, today: "you_missing" }));
    const second = seeStreak(first, streak({ current: 3, best: 5, today: "counted" }));
    const third = seeStreak(second, streak({ current: 3, best: 5, today: "counted", ended: 2 }));

    expect(third.moment).toBeNull();
    expect(third.count).toBe(1);
  });

  it("counts each moment, so each one has its own pulse", () => {
    const first = seeStreak(null, streak({ current: 5, best: 5, today: "you_missing" }));
    const second = seeStreak(first, streak({ current: 6, best: 6, today: "counted" }));
    const third = seeStreak(second, streak({ current: 6, best: 6, today: "both_missing" }));
    const fourth = seeStreak(third, streak({ current: 7, best: 7, today: "counted" }));

    expect([second.moment, fourth.moment, fourth.count]).toEqual(["record", "record", 2]);
  });
});
