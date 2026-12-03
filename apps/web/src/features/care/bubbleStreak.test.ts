import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ACTIVITIES, FOODS, phrases, texts } from "../../shared";
import type { CareAction, CareActionResult, Home, Mood, Need, Pet } from "../../shared";
import { BUBBLE_MS, bubbleId, bubbleSituation, chooseBubble, seeingStreak, sayingDue, spoken, streakShown } from "./bubble";
import type { BubbleState, LastOutcome, StreakSaying, StreakTold } from "./bubble";
import { NEEDS, needBars } from "./needBars";
import { streakMemory } from "./streakMemory";
import { seeStreak } from "./streakMoment";
import type { Discovered } from "./tray";
import { hearing, newSaid, streakRead } from "./usePetBubble";
import type { Said } from "./usePetBubble";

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
    expect(reading(before, counted).saying).toEqual({ kind: "counted", days: 8, at: NOON + 1, readAt: NOON + 1 });
  });

  it("says the record only the day the streak passes the one to beat", () => {
    const record = reading({ ...before, current: 8, to_beat: 8 }, { ...counted, current: 9, to_beat: 8 });

    expect(record.saying).toEqual({ kind: "record", days: 9, at: NOON + 1, readAt: NOON + 1 });
    // The days after, the streak is past the record already: it only counts.
    expect(reading({ ...counted, current: 9, to_beat: 8 }, { ...counted, current: 10, to_beat: 8 }).saying?.kind).toBe("counted");
  });

  it("says it once: the same read again leaves the very same thing, not a second moment", () => {
    const told = reading(before, counted);

    expect(seeingStreak(told, streakOf(counted), NOON + 9)).toBe(told);
  });

  it("keeps what it said while a read that brings no moment goes by", () => {
    const told = reading(before, counted, { ...counted, best: 9 });

    expect(told.saying).toEqual({ kind: "counted", days: 8, at: NOON + 1, readAt: NOON + 1 });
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

    expect(told.saying).toEqual({ kind: "ended", days: 7, at: NOON, readAt: NOON });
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
  const counted: StreakSaying = { kind: "counted", days: 8, at: NOON, readAt: NOON };
  const record: StreakSaying = { kind: "record", days: 9, at: NOON, readAt: NOON };
  const ended: StreakSaying = { kind: "ended", days: 7, at: NOON, readAt: NOON };

  it("says «¡Hoy contamos!» with the days in a row inside the sentence", () => {
    expect(chooseBubble(stateOf({ saying: counted }), null, FIRST)).toBe("¡Hoy contamos! Ya llevamos 8 días seguidos.");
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
    const second = bubbleSituation(stateOf({ saying: { ...counted, at: NOON + 1, readAt: NOON + 1 }, now: NOON + 2 }), null);

    expect(first).toBe(`streak:counted:${String(NOON)}`);
    expect(second).not.toBe(first);
    expect(bubbleSituation(stateOf({ saying: counted, now: NOON + BUBBLE_MS }), null)).toBe("mood:normal");
  });
});

describe("what the bubble is keyed and announced by", () => {
  const counted: StreakSaying = { kind: "counted", days: 8, at: NOON + 300, readAt: NOON + 300 };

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

    expect(spoken(before, `streak:counted:${String(NOON)}`, "¡Hoy contamos! Ya llevamos 8 días seguidos.")).toBe(before);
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

describe("the words of the streak", () => {
  const sayings = (days: number) => [
    ...phrases.streak.counted.map((phrase) => phrase(texts.care.streakDays(days))),
    ...phrases.streak.record.map((phrase) => phrase(texts.care.streakDays(days))),
  ];

  it("carry the days in the sentence, not as a piece stuck at the end", () => {
    for (const days of [1, 8]) {
      for (const said of sayings(days)) {
        expect(said).toContain(texts.care.streakDays(days));
        expect(said).not.toMatch(/[!?.] \d+ días? seguidos?$/);
      }
    }
  });

  it("have no generic masculine for the couple: a couple of two women is one too", () => {
    const words = [...sayings(8), ...phrases.streak.ended, ...Object.values(texts.care.streakToday)];

    for (const said of words) expect(said).not.toMatch(/\b(los dos|ambos|juntos|todos)\b/i);
  });

  it("say that today is missing for both without the masculine «los dos»", () => {
    expect(texts.care.streakToday.both_missing).toBe("Hoy os falta cuidar");
  });
});

describe("the streak waits for the care it followed", () => {
  const before = { current: 7, best: 7, today: "you_missing" } as const;
  const counted = { current: 8, best: 8, today: "counted" } as const;
  const care = outcome("pet", NOON);
  const CARE_ENDS = NOON + BUBBLE_MS;
  // Read half a second after the care, while its words are still on screen.
  const waiting: StreakSaying = { kind: "counted", days: 8, at: CARE_ENDS, readAt: NOON + 500 };
  const at = (later: number) => stateOf({ saying: waiting, now: later });

  it("begins when the care in course ends, and remembers when it was read", () => {
    const told = seeingStreak(reading(before), streakOf(counted), NOON + 500, { after: CARE_ENDS });

    expect(told.saying).toEqual(waiting);
  });

  it("begins at once when no care is in course, or the care ends before the read", () => {
    const told = reading(before);

    expect(seeingStreak(told, streakOf(counted), NOON + 500, { after: NOON + 100 }).saying).toEqual({
      kind: "counted",
      days: 8,
      at: NOON + 500,
      readAt: NOON + 500,
    });
    expect(seeingStreak(told, streakOf(counted), NOON + 500).saying?.at).toBe(NOON + 500);
  });

  it("leaves the care its 4 seconds: the care first, then the streak for 4 seconds, then the state", () => {
    expect(chooseBubble(at(NOON + 600), care, FIRST)).toBe(phrases.applied.pet[0]);
    expect(chooseBubble(at(CARE_ENDS - 1), care, FIRST)).toBe(phrases.applied.pet[0]);
    expect(chooseBubble(at(CARE_ENDS), care, FIRST)).toContain("contamos");
    expect(chooseBubble(at(CARE_ENDS + BUBBLE_MS - 1), care, FIRST)).toContain("contamos");
    expect(phrases.moods.normal).toContain(chooseBubble(at(CARE_ENDS + BUBBLE_MS), care, FIRST));
  });

  it("is a bubble of its own only once it begins, and then one key for all its time", () => {
    expect(bubbleId(at(CARE_ENDS - 1), care)).toBe(`outcome:${String(NOON)}`);
    expect(bubbleId(at(CARE_ENDS), care)).toBe(`streak:${String(CARE_ENDS)}`);
    expect(bubbleId(at(CARE_ENDS + BUBBLE_MS - 1), care)).toBe(`streak:${String(CARE_ENDS)}`);
    expect(bubbleId(at(CARE_ENDS + BUBBLE_MS), care)).toBe("state");
  });

  it("is about the care until it ends, and about the streak after", () => {
    expect(bubbleSituation(at(CARE_ENDS - 1), care)).toBe(`outcome:${String(NOON)}`);
    expect(bubbleSituation(at(CARE_ENDS), care)).toBe(`streak:counted:${String(CARE_ENDS)}`);
  });

  it("gives way to a care that comes after it was read, and has only what is left of its time", () => {
    const later = outcome("pet", NOON + 2000);

    expect(chooseBubble(at(CARE_ENDS + 500), later, FIRST)).toBe(phrases.applied.pet[0]);
    expect(bubbleId(at(CARE_ENDS + 500), later)).toBe(`outcome:${String(NOON + 2000)}`);
    expect(chooseBubble(at(NOON + 2000 + BUBBLE_MS), later, FIRST)).toContain("contamos");
  });
});

describe("a moment of the streak is said once, however many times Casa mounts", () => {
  const DAY = 24 * 3_600_000;
  const stored = () => {
    const values = new Map<string, string>();
    return {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => void values.set(key, value),
    };
  };
  const ended = { current: 0, best: 7, ended: 7, to_beat: 7 } as const;
  // A mount of Casa that reads the streak at `at`, as the hook does: what the memory
  // already holds is not said again, and what it says goes into the memory.
  const mount = (memory: ReturnType<typeof streakMemory>, at: number, ...streaks: Partial<Streak>[]) => {
    const told = streaks.reduce<StreakTold>(
      (before, streak, index) =>
        seeingStreak(before, streakOf(streak), at + index, { alreadySaid: (kind) => memory.has(kind, at) }),
      NOTHING,
    );
    if (told.saying !== null) memory.add(told.saying.kind, at);
    return told;
  };

  it("does not repeat the streak that ended when Casa mounts again that day, or after a reload", () => {
    const storage = stored();

    expect(mount(streakMemory("pet-1", storage), NOON, ended).saying?.kind).toBe("ended");
    expect(mount(streakMemory("pet-1", storage), NOON + 30_000, ended).saying).toBeNull();
    expect(mount(streakMemory("pet-1", storage), NOON + 90_000, ended, { ...ended, today: "you_missing" }).saying).toBeNull();
  });

  it("still reads the streak, so the next moment is not missed", () => {
    const storage = stored();
    mount(streakMemory("pet-1", storage), NOON, ended);
    const told = mount(streakMemory("pet-1", storage), NOON + 1000, ended);

    expect(told.seen?.streak.ended).toBe(7);
    expect(seeingStreak(told, streakOf({ current: 1, best: 7, today: "counted", to_beat: 7 }), NOON + 2000).saying?.kind).toBe(
      "counted",
    );
  });

  it("says each moment once a day, and again another day or to another pet", () => {
    const storage = stored();
    mount(streakMemory("pet-1", storage), NOON, ended);

    expect(mount(streakMemory("pet-1", storage), NOON + DAY, ended).saying?.kind).toBe("ended");
    expect(mount(streakMemory("pet-2", storage), NOON + DAY, ended).saying?.kind).toBe("ended");
  });

  it("does not repeat that today counts either", () => {
    const storage = stored();
    const play = [
      { current: 7, best: 7, today: "you_missing" },
      { current: 8, best: 8, today: "counted" },
    ] as const;

    expect(mount(streakMemory("pet-1", storage), NOON, ...play).saying?.kind).toBe("counted");
    expect(mount(streakMemory("pet-1", storage), NOON + 5000, ...play).saying).toBeNull();
    expect(mount(streakMemory("pet-1", storage), NOON + 5000, ...play).seen?.moment).toBe("counted");
  });

  it("says it as before without a place to remember it", () => {
    const memory = streakMemory("pet-1", null);

    expect(mount(memory, NOON, ended).saying?.kind).toBe("ended");
    expect(mount(memory, NOON + 1000, ended).saying?.kind).toBe("ended");
  });
});

describe("when a moment of the streak counts as said", () => {
  const saying: StreakSaying = { kind: "counted", days: 8, at: NOON + BUBBLE_MS, readAt: NOON + 500 };

  it("is only while it is on screen: from when it begins for its 4 seconds", () => {
    expect(sayingDue(saying, saying.at - 1, false)).toBe(false);
    expect(sayingDue(saying, saying.at, false)).toBe(true);
    expect(sayingDue(saying, saying.at + BUBBLE_MS - 1, false)).toBe(true);
    expect(sayingDue(saying, saying.at + BUBBLE_MS, false)).toBe(false);
  });

  it("is not while the pet sleeps, since asleep it says nothing of it, so it is said when it is awake", () => {
    expect(sayingDue(saying, saying.at, true)).toBe(false);
  });

  it("is the very rule of the bubble: it says it exactly when it is due", () => {
    for (const now of [saying.at - 1, saying.at, saying.at + BUBBLE_MS - 1, saying.at + BUBBLE_MS]) {
      const said = chooseBubble(stateOf({ saying, now }), null, FIRST).includes("contamos");

      expect(said).toBe(sayingDue(saying, now, false));
    }
  });
});

// TWO-133: a session of Casa as the hook lives it, with a fake clock. Casa's clock ticks each
// second (useNow), a read of the streak and a care go through the hook's own reducers, and
// what the bubble shows is what Casa remembers as said.
describe("a session of Casa: the streak is said after the last care, and once it is seen", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(NOON);
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  const RAISED = { pet: "affection", feed: "hunger" } as const;
  const resultOf = (action: keyof typeof RAISED): CareActionResult => ({
    applied: true,
    rejection: null,
    deltas: { [RAISED[action]]: 10 },
    reaction: null,
    sickness: null,
    pet: petOf({}),
  });

  function openCasa(first: Partial<Streak>) {
    const kept = new Map<string, string>();
    const memory = streakMemory("pet-1", {
      getItem: (key) => kept.get(key) ?? null,
      setItem: (key, value) => void kept.set(key, value),
    });
    const opened = Date.now();
    let clock = opened;
    let nextTick = opened + 1000;
    let said: Said = newSaid();
    let careFailed = false;
    const stateNow = () => stateOf({ saying: said.told.saying ?? undefined, now: clock, careFailed });
    // After each render the hook remembers what the bubble shows of the streak (useStreakSaid).
    const render = () => {
      const shown = streakShown(stateNow(), said.last);
      if (shown !== null) memory.add(shown.kind, Date.now());
    };
    const read = (streak: Partial<Streak>) => {
      said = streakRead(said, streakOf(streak), Date.now(), memory, clock);
      render();
    };
    // The first read comes a few milliseconds after the clock's first value, in the same render.
    vi.advanceTimersByTime(5);
    read(first);
    return {
      read,
      care: (action: keyof typeof RAISED) => {
        said = hearing(said, action, resultOf(action), Date.now());
        render();
      },
      // Moves on to `ms` after Casa opened, ticking the clock each second on the way.
      goTo: (ms: number) => {
        while (nextTick <= opened + ms) {
          vi.setSystemTime(nextTick);
          clock = nextTick;
          nextTick += 1000;
          render();
        }
        vi.setSystemTime(opened + ms);
      },
      // A care that fails shows its error until it is tried again.
      failing: (failed: boolean) => {
        careFailed = failed;
        render();
      },
      says: () => chooseBubble(stateNow(), said.last, FIRST),
      saidOf: (kind: StreakSaying["kind"]) => memory.has(kind, Date.now()),
    };
  }

  const waiting = { current: 4, best: 4, today: "you_missing" } as const;
  const counted = { current: 5, best: 5, today: "counted" } as const;

  it("says it after the last care when another one comes while it waits, and remembers it only then", () => {
    const casa = openCasa(waiting);
    casa.goTo(500);
    casa.care("pet");
    casa.goTo(600);
    casa.read(counted);
    casa.goTo(3000);
    expect(casa.says()).toBe(phrases.applied.pet[0]);
    casa.goTo(3200);
    casa.care("feed");
    casa.goTo(3300);
    casa.read({ ...counted });
    expect(casa.says()).toBe(phrases.applied.feed[0]);

    // The feeding's words end at 7.2 s; the streak was not on screen, so it is not said yet.
    casa.goTo(7000);
    expect(casa.says()).toBe(phrases.applied.feed[0]);
    expect(casa.saidOf("counted")).toBe(false);

    casa.goTo(8000);
    expect(casa.says()).toContain("contamos");
    expect(casa.saidOf("counted")).toBe(true);
    // Its 4 seconds whole: from 7.2 to 11.2.
    casa.goTo(11_000);
    expect(casa.says()).toContain("contamos");
    casa.goTo(12_000);
    expect(phrases.moods.normal).toContain(casa.says());
  });

  it("goes back to wait, for its 4 seconds whole, when a care comes while it is being said", () => {
    const casa = openCasa(waiting);
    casa.goTo(500);
    casa.care("pet");
    casa.goTo(600);
    casa.read(counted);
    casa.goTo(5000);
    expect(casa.says()).toContain("contamos");

    casa.goTo(6500);
    casa.care("feed");
    casa.goTo(10_000);
    expect(casa.says()).toBe(phrases.applied.feed[0]);
    // The feeding ends at 10.5 s: the streak again until 14.5 s.
    casa.goTo(11_000);
    expect(casa.says()).toContain("contamos");
    casa.goTo(14_000);
    expect(casa.says()).toContain("contamos");
    casa.goTo(15_000);
    expect(phrases.moods.normal).toContain(casa.says());
  });

  it("does not say it again for a care that comes once it was said", () => {
    const casa = openCasa(waiting);
    casa.goTo(500);
    casa.care("pet");
    casa.goTo(600);
    casa.read(counted);
    casa.goTo(5000);
    expect(casa.says()).toContain("contamos");
    casa.goTo(9000);
    expect(phrases.moods.normal).toContain(casa.says());

    casa.goTo(9500);
    casa.care("feed");
    casa.goTo(14_000);
    expect(phrases.moods.normal).toContain(casa.says());
    expect(casa.saidOf("counted")).toBe(true);
  });

  it("says the streak that ended first thing on opening Casa, for its 4 seconds, with no phrase before", () => {
    const casa = openCasa({ current: 0, best: 5, ended: 5, to_beat: 5 });

    expect(phrases.streak.ended).toContain(casa.says());
    expect(casa.saidOf("ended")).toBe(true);
    for (const ms of [1000, 2000, 3000]) {
      casa.goTo(ms);
      expect(phrases.streak.ended).toContain(casa.says());
    }
    casa.goTo(4000);
    expect(phrases.moods.normal).toContain(casa.says());
  });

  it("is not remembered while the bubble shows a failed care's error, but when it is shown after it", () => {
    const casa = openCasa(waiting);
    casa.goTo(500);
    casa.care("pet");
    casa.goTo(600);
    casa.read(counted);
    // The streak is due from 4.5 s to 8.5 s; a failure holds the bubble from 4.6 s to 7 s.
    casa.goTo(4600);
    casa.failing(true);
    casa.goTo(6000);
    expect(phrases.careTrouble).toContain(casa.says());
    expect(casa.saidOf("counted")).toBe(false);

    casa.goTo(7000);
    casa.failing(false);
    expect(casa.says()).toContain("contamos");
    expect(casa.saidOf("counted")).toBe(true);
  });

  it("does not take the bubble from a care whose words are still on the clock Casa shows", () => {
    const care = outcome("pet", NOON);
    const told = reading({ ...waiting });
    const read = streakRead(
      { ...newSaid(), last: care, told },
      streakOf(counted),
      NOON + BUBBLE_MS + 300,
      streakMemory("pet-1", null),
      NOON + BUBBLE_MS - 300,
    );

    // The care ended 300 ms ago by the read's time, but Casa still shows it: the streak
    // begins with the read, after the care's words, not on top of them.
    expect(read.told.saying?.at).toBe(NOON + BUBBLE_MS + 300);
  });

  it("begins at the clock Casa shows when it is a moment behind the read, not when it is a page that was not ticking", () => {
    const ended = streakOf({ current: 0, best: 5, ended: 5, to_beat: 5 });

    expect(seeingStreak(NOTHING, ended, NOON + 5, { clock: NOON }).saying?.at).toBe(NOON);
    expect(seeingStreak(NOTHING, ended, NOON + 5000, { clock: NOON }).saying?.at).toBe(NOON + 4000);
  });
});
