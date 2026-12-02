import { describe, expect, it } from "vitest";

import { ACTIVITIES, FOODS, phrases, texts } from "../../shared";
import type { CareAction, CareActionResult, Home, Mood, Need, Pet } from "../../shared";
import { BUBBLE_MS, bubbleId, bubbleSituation, chooseBubble, seeingStreak, spoken } from "./bubble";
import type { BubbleState, LastOutcome, StreakSaying, StreakTold } from "./bubble";
import { NEEDS, needBars } from "./needBars";
import { seeStreak } from "./streakMoment";
import type { Discovered } from "./tray";

// TWO-122 (second half): the pet says the streak's moments. The device's local time, as the
// day parts read it.
const NOON = new Date(2026, 10, 26, 12).getTime();
const FIRST = () => 0;
const LAST = () => 0.999_999;

type Streak = Home["streak"];
const streakOf = (streak: Partial<Streak>): Streak => ({
  current: 0,
  best: 0,
  today: "both_missing",
  ended: 0,
  to_beat: 0,
  ...streak,
});

const NOTHING: StreakTold = { seen: null, saying: null };
// What Casa reads, one streak after another, `at` milliseconds apart.
const reading = (...streaks: Partial<Streak>[]): StreakTold =>
  streaks.reduce<StreakTold>((told, streak, index) => seeingStreak(told, streakOf(streak), NOON + index), NOTHING);

describe("what the pet says of each read of the streak", () => {
  const before = { current: 7, best: 7, today: "you_missing" } as const;
  const counted = { current: 8, best: 8, today: "counted" } as const;

  it("says nothing for the first read of Casa", () => {
    expect(reading(counted).saying).toBeNull();
  });

  it("says that today counts, with the days, when the second care of the day makes it count", () => {
    expect(reading(before, counted).saying).toEqual({ kind: "counted", days: 8, at: NOON + 1 });
  });

  it("says the record only the day the streak passes the one to beat", () => {
    const record = reading({ ...before, current: 8, to_beat: 8 }, { ...counted, current: 9, to_beat: 8 });

    expect(record.saying).toEqual({ kind: "record", days: 9, at: NOON + 1 });
    // The days after, the streak is past the record already: it only counts.
    expect(reading({ ...counted, current: 9, to_beat: 8 }, { ...counted, current: 10, to_beat: 8 }).saying?.kind).toBe("counted");
  });

  it("says it once: the same read again leaves the very same thing, not a second moment", () => {
    const told = reading(before, counted);

    expect(seeingStreak(told, streakOf(counted), NOON + 9)).toBe(told);
  });

  it("keeps what it said while a read that brings no moment goes by", () => {
    const told = reading(before, counted, { ...counted, best: 9 });

    expect(told.saying).toEqual({ kind: "counted", days: 8, at: NOON + 1 });
  });

  it("is told by the same moment as the badge: it asks seeStreak, which counts each moment once", () => {
    const seen = [before, counted, counted].reduce<ReturnType<typeof seeStreak> | null>(
      (before, streak) => seeStreak(before, streakOf(streak)),
      null,
    );

    expect(seen?.count).toBe(1);
    expect(reading(before, counted, counted).seen).toEqual(seen);
  });

  it("says something loving the day after the streak broke, once, when Casa opens", () => {
    const told = reading({ current: 0, best: 7, ended: 7, to_beat: 7 });

    expect(told.saying).toEqual({ kind: "ended", days: 7, at: NOON });
    expect(seeingStreak(told, streakOf({ current: 0, best: 7, ended: 7, to_beat: 7, today: "you_missing" }), NOON + 5).saying).toBe(
      told.saying,
    );
  });

  it("says nothing of an ended streak that is not there, or once another is going", () => {
    expect(reading({ current: 0, best: 7, ended: 0 }).saying).toBeNull();
    expect(reading({ current: 1, best: 7, ended: 7, today: "counted" }).saying).toBeNull();
  });
});

type NeedValues = Record<Need, number>;
const FULL: NeedValues = { hunger: 80, energy: 80, hygiene: 80, fun: 80, affection: 80 };
const ALL_TRIED: Discovered = Object.fromEntries([...FOODS, ...ACTIVITIES].map((key) => [key, 0]));

function petOf(needs: Partial<NeedValues>, mood: Mood = "normal", asleep = false): Pet {
  const values = { ...FULL, ...needs };
  return {
    id: "00000000-0000-4000-8000-0000000fb20b",
    name: "Bru",
    model_key: "placeholder",
    asleep,
    mood,
    needs: Object.fromEntries(
      NEEDS.map((need) => [need, { value: values[need], updated_at: new Date(NOON).toISOString(), rate_per_hour: 0 }]),
    ) as Pet["needs"],
  };
}

function stateOf(options: { saying?: StreakSaying; asleep?: boolean; careFailed?: boolean; now?: number }): BubbleState {
  const pet = petOf({}, "normal", options.asleep);
  return {
    pet: { ...pet, discovered: ALL_TRIED },
    bars: needBars(pet, new Date(NOON)),
    now: options.now ?? NOON,
    round: 0,
    careFailed: options.careFailed ?? false,
    saying: options.saying,
  };
}

function outcome(action: CareAction, at: number): Extract<LastOutcome, { result: CareActionResult }> {
  return {
    action,
    at,
    result: { applied: true, rejection: null, deltas: { affection: 10 }, reaction: null, sickness: null, pet: petOf({}) },
  };
}

describe("the bubble while the pet says the streak", () => {
  const counted: StreakSaying = { kind: "counted", days: 8, at: NOON };
  const record: StreakSaying = { kind: "record", days: 9, at: NOON };
  const ended: StreakSaying = { kind: "ended", days: 7, at: NOON };

  it("says «¡Hoy contamos los dos!» with the days in a row", () => {
    expect(chooseBubble(stateOf({ saying: counted }), null, FIRST)).toBe("¡Hoy contamos los dos! 8 días seguidos");
  });

  it("says the days as the badge does, one day included", () => {
    const one = chooseBubble(stateOf({ saying: { ...counted, days: 1 } }), null, FIRST);

    expect(one).toContain(texts.care.streakDays(1));
  });

  it("has its own words for the record, which also say the days", () => {
    const said = chooseBubble(stateOf({ saying: record }), null, FIRST);

    expect(said).toBe(phrases.streak.record[0](texts.care.streakDays(9)));
    expect(said).toContain("9 días seguidos");
    expect(phrases.streak.record).not.toContain(chooseBubble(stateOf({ saying: counted }), null, FIRST));
  });

  it("is loving after a broken streak, without repeating the badge's «Se acabó la racha»", () => {
    for (const luck of [FIRST, LAST]) {
      const said = chooseBubble(stateOf({ saying: ended }), null, luck);

      expect(phrases.streak.ended).toContain(said);
      expect(said).not.toMatch(/se acabó la racha|a por otra/i);
    }
    expect(phrases.streak.ended.length).toBeGreaterThanOrEqual(2);
  });

  it("varies with the luck", () => {
    const first = chooseBubble(stateOf({ saying: counted }), null, FIRST);

    expect(chooseBubble(stateOf({ saying: counted }), null, LAST)).not.toBe(first);
  });

  it("holds the bubble for a few seconds, then goes back to the state's", () => {
    const state = (now: number) => stateOf({ saying: counted, now });

    expect(chooseBubble(state(NOON + BUBBLE_MS - 1), null, FIRST)).toContain("contamos");
    expect(phrases.moods.normal).toContain(chooseBubble(state(NOON + BUBBLE_MS), null, FIRST));
  });

  it("takes the bubble from the care that came before it: the streak is read after the care", () => {
    const care = outcome("pet", NOON - 300);

    expect(chooseBubble(stateOf({ saying: counted }), care, FIRST)).toContain("contamos");
  });

  it("gives it back to a care that came after it", () => {
    const care = outcome("pet", NOON + 1000);
    const state = stateOf({ saying: counted, now: NOON + 1500 });

    expect(chooseBubble(state, care, FIRST)).toBe(phrases.applied.pet[0]);
  });

  it("does not say it asleep, and a failure comes first", () => {
    expect(phrases.asleep.afternoon).toContain(chooseBubble(stateOf({ saying: counted, asleep: true }), null, FIRST));
    expect(phrases.careTrouble).toContain(chooseBubble(stateOf({ saying: counted, careFailed: true }), null, FIRST));
  });

  it("is a situation of its own for each moment, so a screen reader hears each one", () => {
    const first = bubbleSituation(stateOf({ saying: counted }), null);
    const second = bubbleSituation(stateOf({ saying: { ...counted, at: NOON + 1 }, now: NOON + 2 }), null);

    expect(first).toBe(`streak:counted:${String(NOON)}`);
    expect(second).not.toBe(first);
    expect(bubbleSituation(stateOf({ saying: counted, now: NOON + BUBBLE_MS }), null)).toBe("mood:normal");
  });
});

describe("what the bubble is keyed and announced by", () => {
  const counted: StreakSaying = { kind: "counted", days: 8, at: NOON + 300 };

  it("keeps one key for the whole saying, even when the care it followed runs out first", () => {
    const care = outcome("pet", NOON);
    const during = (now: number) => bubbleId(stateOf({ saying: counted, now }), care);

    expect(during(NOON + 400)).toBe(during(NOON + BUBBLE_MS + 100));
    expect(during(NOON + 400)).toBe(`streak:${String(NOON + 300)}`);
  });

  it("is the care's, or the state's, when there is no saying", () => {
    expect(bubbleId(stateOf({ now: NOON + 100 }), outcome("pet", NOON))).toBe(`outcome:${String(NOON)}`);
    expect(bubbleId(stateOf({}), null)).toBe("state");
    expect(bubbleId(stateOf({ saying: counted, now: NOON + 300 + BUBBLE_MS }), null)).toBe("state");
  });

  it("leaves the announcement of today counting and of the record to the badge, which has its own", () => {
    const before = { situation: "outcome:1", text: "¡Me encantan las caricias!" };

    expect(spoken(before, `streak:counted:${String(NOON)}`, "¡Hoy contamos los dos! 8 días seguidos")).toBe(before);
    expect(spoken(before, `streak:record:${String(NOON)}`, "¡Récord! 9 días seguidos")).toBe(before);
  });

  it("announces what the badge does not: the loving word after a broken streak", () => {
    const before = { situation: "mood:normal", text: "Aquí estoy." };
    const text = phrases.streak.ended[0];

    expect(spoken(before, `streak:ended:${String(NOON)}`, text)).toEqual({ situation: `streak:ended:${String(NOON)}`, text });
  });
});

describe("the loving word after a broken streak", () => {
  it("does not tell the person looking that they were missed or failed: either of the two may have broken it", () => {
    for (const phrase of phrases.streak.ended) expect(phrase).not.toMatch(/te he echado|echado de menos|no viniste|faltaste|fallaste/i);
  });
});
