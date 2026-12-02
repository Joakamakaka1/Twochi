import { describe, expect, it } from "vitest";

import { ACTIVITIES, FOODS, phrases } from "../../shared";
import type { CareAction, CareActionResult, Mood, Need, Pet } from "../../shared";
import { BUBBLE_MS, bubbleSituation, chooseBubble, heard, hintedNeed, sameOutcome, tickled } from "./bubble";
import type { BubbleState, LastOutcome } from "./bubble";
import { NEEDS, needBars } from "./needBars";
import type { Discovered } from "./tray";

// TWO-120: hints that lead to a healthy pet. The device's local time, as the day parts read it.
const at = (hour: number, minute = 0) => new Date(2026, 10, 26, hour, minute).getTime();
const NOON = at(12);
const HOUR_MS = 3_600_000;
const FIRST = () => 0;
const LUCKS = [0, 0.17, 0.5, 0.83, 0.999_999] as const;

type NeedValues = Record<Need, number>;
const FULL: NeedValues = { hunger: 80, energy: 80, hygiene: 80, fun: 80, affection: 80 };
const ALL_TRIED: Discovered = Object.fromEntries([...FOODS, ...ACTIVITIES].map((key) => [key, 0]));

// The pet with its needs frozen at `now`.
function petOf(needs: Partial<NeedValues>, mood: Mood = "normal", asleep = false, now = NOON): Pet {
  const values = { ...FULL, ...needs };
  return {
    id: "00000000-0000-4000-8000-0000000fb20b",
    name: "Bru",
    model_key: "placeholder",
    asleep,
    mood,
    needs: Object.fromEntries(
      NEEDS.map((need) => [need, { value: values[need], updated_at: new Date(now).toISOString(), rate_per_hour: 0 }]),
    ) as Pet["needs"],
  };
}

function stateOf(options: {
  mood?: Mood;
  asleep?: boolean;
  needs?: Partial<NeedValues>;
  now?: number;
  round?: number;
}): BubbleState {
  const now = options.now ?? NOON;
  const pet = petOf(options.needs ?? {}, options.mood, options.asleep, now);
  return {
    pet: { ...pet, discovered: ALL_TRIED },
    bars: needBars(pet, new Date(now)),
    now,
    round: options.round ?? 0,
    careFailed: false,
  };
}

function result(options: Partial<CareActionResult> & { affection?: number }): CareActionResult {
  const { affection = 10, ...rest } = options;
  return {
    applied: true,
    rejection: null,
    deltas: {},
    reaction: null,
    sickness: null,
    pet: petOf({ affection }),
    ...rest,
  };
}

// The pettings of the hour are spent: the engine applies one that raises nothing.
const spentPetting = (affection = 10): CareActionResult => result({ deltas: { affection: 0 }, affection });
const pettingThatRaised = (): CareActionResult => result({ deltas: { affection: 15 } });
const capped = (when = NOON): LastOutcome => heard(null, "pet", spentPetting(), when);

// What the bubble says over a few rounds and lucks, once the last outcome is over.
function saidOver(state: BubbleState, last: LastOutcome | null, rounds = 12): Set<string> {
  const said = new Set<string>();
  for (const luck of LUCKS) {
    for (let round = 0; round < rounds; round += 1) {
      said.add(chooseBubble({ ...state, round }, last, () => luck));
    }
  }
  return said;
}

const within = (said: Set<string>, ...lists: readonly (readonly string[])[]) =>
  [...said].every((phrase) => lists.some((list) => list.includes(phrase)));

describe("what is urgent comes before the bed", () => {
  it("asks for food, not sleep, when hunger, energy and fun all ask", () => {
    const state = stateOf({ needs: { hunger: 25, energy: 20, fun: 15 } });

    expect(chooseBubble(state, null, FIRST)).toBe(phrases.asks.hunger[0]);
    expect(bubbleSituation(state, null)).toBe("asks:hunger");
  });

  it("asks for what it lacks most among hunger, hygiene and affection, and the bed last", () => {
    const late = stateOf({ mood: "sad", now: at(22, 30), needs: { hunger: 3, affection: 2, fun: 0, energy: 12 } });

    expect(chooseBubble(late, null, FIRST)).toBe(phrases.asks.affection[0]);
    expect(chooseBubble(stateOf({ needs: { hygiene: 12, energy: 5, fun: 0 } }), null, FIRST)).toBe(
      phrases.asks.hygiene[0],
    );
  });

  it("goes back to the bed once what was urgent is no longer under 30", () => {
    const fed = stateOf({ needs: { hunger: 60, energy: 20, fun: 15 } });

    expect(chooseBubble(fed, null, FIRST)).toBe(phrases.asks.energy[0]);
    expect(chooseBubble(stateOf({ needs: { hunger: 30, energy: 20 } }), null, FIRST)).toBe(phrases.asks.energy[0]);
  });

  it("still asks for the bed when it is all that is under 30", () => {
    expect(chooseBubble(stateOf({ needs: { energy: 20 } }), null, FIRST)).toBe(phrases.asks.energy[0]);
    expect(chooseBubble(stateOf({ needs: { energy: 20, fun: 10 } }), null, FIRST)).toBe(phrases.asks.energy[0]);
  });

  it("keeps asking for the most urgent when the bed is not the hint", () => {
    expect(chooseBubble(stateOf({ needs: { hunger: 25, energy: 40, fun: 15 } }), null, FIRST)).toBe(
      phrases.asks.fun[0],
    );
  });

  it("hints at what it lacks before the bed when sick too", () => {
    const sick = stateOf({ mood: "sick", needs: { energy: 2, hunger: 25, hygiene: 60, fun: 60, affection: 60 } });

    expect(chooseBubble(sick, null, FIRST)).toBe(phrases.sick.hunger[0]);
    expect(bubbleSituation(sick, null)).toBe("sick:hunger");
  });

  it("hints at the bed when sick and nothing else is under 30", () => {
    const sick = stateOf({ mood: "sick", needs: { energy: 2, hunger: 40, hygiene: 60, fun: 60, affection: 60 } });

    expect(chooseBubble(sick, null, FIRST)).toBe(phrases.sick.energy[0]);
  });
});

describe("a soft request when nothing is under 30", () => {
  const needing = (need: Need, value: number, mood: Mood = "normal") =>
    stateOf({ mood, needs: { [need]: value } });

  it.each(NEEDS)("alternates a soft request of %s with its mood when it is the lowest under 60", (need) => {
    const said = saidOver(needing(need, 45), null);

    expect(within(said, phrases.moods.normal, phrases.soft[need])).toBe(true);
    expect([...said].some((phrase) => phrases.soft[need].includes(phrase))).toBe(true);
    expect([...said].some((phrase) => phrases.moods.normal.includes(phrase))).toBe(true);
  });

  it("is also for a sad pet", () => {
    const said = saidOver(needing("hygiene", 35, "sad"), null);

    expect(within(said, phrases.moods.sad, phrases.soft.hygiene)).toBe(true);
    expect([...said].some((phrase) => phrases.soft.hygiene.includes(phrase))).toBe(true);
  });

  it("asks softly only for the lowest need", () => {
    const said = saidOver(stateOf({ needs: { hunger: 50, fun: 40, hygiene: 55 } }), null);

    expect(within(said, phrases.moods.normal, phrases.soft.fun)).toBe(true);
  });

  it("does not ask while it is happy", () => {
    expect(within(saidOver(needing("hunger", 45, "happy"), null), phrases.moods.happy)).toBe(true);
  });

  it("does not ask at 70 or more, the line of a happy pet (TWO-128)", () => {
    expect(within(saidOver(needing("hunger", 70), null), phrases.moods.normal)).toBe(true);
    expect([...saidOver(needing("hunger", 69), null)].some((phrase) => phrases.soft.hunger.includes(phrase))).toBe(true);
  });

  it("is the same situation as the mood, so a screen reader is not told each time it changes", () => {
    expect(bubbleSituation(needing("hunger", 45), null)).toBe("mood:normal");
  });

  it("gives way to a request under 30", () => {
    const said = saidOver(stateOf({ needs: { hunger: 20, fun: 45 } }), null);

    expect(within(said, phrases.asks.hunger)).toBe(true);
  });

});

describe("no more mimos once the pettings of the hour are spent", () => {
  const lacking = (needs: Partial<NeedValues> = {}, mood: Mood = "normal") =>
    stateOf({ mood, now: NOON + BUBBLE_MS, needs: { affection: 10, ...needs } });

  it("asks for something it loves instead, without saying what", () => {
    expect(within(saidOver(lacking(), capped()), phrases.asks.loved)).toBe(true);
    expect(within(saidOver(lacking(), null), phrases.asks.affection)).toBe(true);
    expect(bubbleSituation(lacking(), capped())).toBe("asks:loved");
  });

  it("asks for another pending need first", () => {
    expect(chooseBubble(lacking({ hunger: 25 }), capped(), FIRST)).toBe(phrases.asks.hunger[0]);
    expect(chooseBubble(lacking({ hunger: 25, energy: 5 }), capped(), FIRST)).toBe(phrases.asks.hunger[0]);
    expect(chooseBubble(lacking({ energy: 5 }), capped(), FIRST)).toBe(phrases.asks.energy[0]);
  });

  it("keeps the hint of what it loves when sick and affection is what it lacks most", () => {
    const sick = lacking({ hunger: 40, hygiene: 60, fun: 60, energy: 60 }, "sick");

    expect(within(saidOver(sick, capped()), phrases.sick.loved)).toBe(true);
    expect(within(saidOver(sick, null), phrases.sick.affection)).toBe(true);
    expect(chooseBubble(lacking({ hunger: 25 }, "sick"), capped(), FIRST)).toBe(phrases.sick.hunger[0]);
    expect(bubbleSituation(sick, capped())).toBe("sick:loved");
  });

  it("does not change what a sick pet lacking something else says", () => {
    const sick = lacking({ hunger: 5 }, "sick");

    expect(chooseBubble(sick, capped(), FIRST)).toBe(phrases.sick.hunger[0]);
  });

  it("asks softly for nothing that would be a mimo", () => {
    const state = stateOf({ now: NOON + BUBBLE_MS, needs: { affection: 45 } });

    expect(within(saidOver(state, capped()), phrases.moods.normal)).toBe(true);
    expect([...saidOver(state, null)].some((phrase) => phrases.soft.affection.includes(phrase))).toBe(true);
    const hungry = stateOf({ now: NOON + BUBBLE_MS, needs: { affection: 45, hunger: 50 } });
    expect(within(saidOver(hungry, capped()), phrases.moods.normal, phrases.soft.hunger)).toBe(true);
  });

  it("lasts the hour, then asks for mimos again", () => {
    const state = (later: number) => stateOf({ now: NOON + later, needs: { affection: 10 } });

    expect(within(saidOver(state(HOUR_MS - 1), capped()), phrases.asks.loved)).toBe(true);
    expect(within(saidOver(state(HOUR_MS), capped()), phrases.asks.affection)).toBe(true);
  });

  it("is renewed by another petting that raised nothing", () => {
    const again = heard(capped(), "pet", spentPetting(), NOON + HOUR_MS / 2);

    expect(within(saidOver(stateOf({ now: NOON + HOUR_MS, needs: { affection: 10 } }), again), phrases.asks.loved)).toBe(
      true,
    );
  });

  it("goes on after other care and tickles", () => {
    const fed = heard(capped(), "feed", result({ deltas: { hunger: 30 }, affection: 10 }), NOON + 10_000);
    const tickling = tickled(capped(), NOON + 5000);
    const later = stateOf({ now: NOON + 10_000 + BUBBLE_MS, needs: { affection: 10 } });

    expect(within(saidOver(later, fed), phrases.asks.loved)).toBe(true);
    expect(within(saidOver(later, tickling), phrases.asks.loved)).toBe(true);
  });

  it("is learned from a petting answered while tickling, which leaves the giggle on screen", () => {
    const giggling = tickled(null, NOON);
    const answered = heard(giggling, "pet", spentPetting(), NOON + 500);

    expect(answered.action).toBe("tickle");
    expect(within(saidOver(stateOf({ now: NOON + BUBBLE_MS, needs: { affection: 10 } }), answered), phrases.asks.loved)).toBe(
      true,
    );
  });

  it("keeps the giggle's identity when it only learns the pettings are spent, so its luck stays", () => {
    const giggling = tickled(null, NOON);
    const learned = heard(giggling, "pet", spentPetting(), NOON + 500);

    expect(learned).not.toBe(giggling);
    expect(sameOutcome(giggling, learned)).toBe(true);
    expect(sameOutcome(giggling, tickled(null, NOON + 9000))).toBe(false);
    expect(sameOutcome(giggling, heard(giggling, "feed", result({}), NOON + 500))).toBe(false);
    expect(sameOutcome(null, giggling)).toBe(false);
  });

  it("ends with a petting that raised the affection", () => {
    const petted = heard(capped(), "pet", pettingThatRaised(), NOON + 1000);

    expect(within(saidOver(stateOf({ now: NOON + 1000 + BUBBLE_MS, needs: { affection: 10 } }), petted), phrases.asks.affection)).toBe(
      true,
    );
  });

  it("is not learned from a petting that raised nothing because the affection was full", () => {
    const full = heard(null, "pet", spentPetting(99.9), NOON);

    expect(within(saidOver(lacking(), full), phrases.asks.affection)).toBe(true);
  });

  it("is not learned from a refusal", () => {
    const refused = heard(null, "pet", result({ applied: false, rejection: "asleep" }), NOON);

    expect(within(saidOver(lacking(), refused), phrases.asks.affection)).toBe(true);
  });

  it("is not learned from other actions that raised nothing", () => {
    for (const action of ["feed", "play", "bathe"] as const satisfies readonly CareAction[]) {
      const last = heard(null, action, result({ deltas: { hunger: 0, fun: 0, hygiene: 0 } }), NOON);

      expect(within(saidOver(lacking(), last), phrases.asks.affection)).toBe(true);
    }
  });

  it("has phrases for it", () => {
    expect(phrases.asks.loved.length).toBeGreaterThanOrEqual(6);
    expect(phrases.sick.loved.length).toBeGreaterThanOrEqual(6);
  });
});

// TWO-128: the bubble leads to a healthy pet.
describe("what it lacks comes first (round 0, on opening Casa and after each care)", () => {
  const needing = (need: Need, value: number, mood: Mood = "normal") => stateOf({ mood, needs: { [need]: value } });

  it.each(NEEDS)("starts with a soft request of %s, whatever the luck", (need) => {
    for (const luck of LUCKS) {
      expect(phrases.soft[need]).toContain(chooseBubble(needing(need, 45), null, () => luck));
    }
  });

  it("asks for the lowest of what it lacks, a sad pet too", () => {
    const state = stateOf({ mood: "sad", needs: { hunger: 55, hygiene: 35, fun: 65 } });

    for (const luck of LUCKS) expect(phrases.soft.hygiene).toContain(chooseBubble(state, null, () => luck));
  });

  it("comes before the bedtime phrases and the invitation to try something new", () => {
    const late = { ...needing("fun", 50), now: at(23) };
    const untried = { ...needing("fun", 50), pet: { ...needing("fun", 50).pet, discovered: {} } };

    for (const luck of LUCKS) {
      expect(phrases.soft.fun).toContain(chooseBubble(late, null, () => luck));
      expect(phrases.soft.fun).toContain(chooseBubble(untried, null, () => luck));
    }
  });

  it("is what is read once the care's own words are over", () => {
    const fed = heard(null, "feed", result({ deltas: { hunger: 30 } }), NOON);
    const state = { ...needing("hygiene", 40), now: NOON + BUBBLE_MS };

    expect(phrases.soft.hygiene).toContain(chooseBubble(state, fed, FIRST));
    expect(phrases.soft.hygiene).toContain(chooseBubble(state, fed, () => 0.999_999));
  });

  it("goes back to rotating its mood, its requests and the rest from the next round", () => {
    const state = needing("hunger", 45);
    const rested = new Set<string>();
    for (const luck of LUCKS) {
      for (let round = 1; round < 12; round += 1) rested.add(chooseBubble({ ...state, round }, null, () => luck));
    }

    expect(within(rested, phrases.moods.normal, phrases.soft.hunger)).toBe(true);
    expect([...rested].some((phrase) => phrases.moods.normal.includes(phrase))).toBe(true);
  });

  it("does not ask while it is happy", () => {
    for (const luck of LUCKS) {
      expect(phrases.moods.happy).toContain(chooseBubble(needing("hunger", 45, "happy"), null, () => luck));
    }
  });

  it("gives way to a request under 30, sleep, sickness and a failure", () => {
    expect(chooseBubble(stateOf({ needs: { hunger: 20, fun: 45 } }), null, FIRST)).toBe(phrases.asks.hunger[0]);
    expect(phrases.asleep.afternoon).toContain(chooseBubble(stateOf({ asleep: true, needs: { fun: 45 } }), null, FIRST));
    expect(chooseBubble(stateOf({ mood: "sick", needs: { fun: 45 } }), null, FIRST)).toBe(phrases.sick.fun[0]);
    expect(chooseBubble({ ...needing("fun", 45), careFailed: true }, null, FIRST)).toBe(phrases.careTrouble[0]);
  });

  it("asks for nothing that would be a mimo once the hour's pettings are spent", () => {
    const state = stateOf({ now: NOON + BUBBLE_MS, needs: { affection: 45 } });

    for (const luck of LUCKS) expect(phrases.moods.normal).toContain(chooseBubble(state, capped(), () => luck));
  });
});

describe("the soft request goes up to 70, the line of a happy pet", () => {
  it("asks from 69, not from 70", () => {
    const hungry = (value: number) => stateOf({ needs: { hunger: value } });

    expect(phrases.soft.hunger).toContain(chooseBubble(hungry(69), null, FIRST));
    expect(phrases.moods.normal).toContain(chooseBubble(hungry(70), null, FIRST));
  });

  it("remembers the hour's limit from a petting that raised nothing with the affection under 70", () => {
    const lacking = stateOf({ now: NOON + BUBBLE_MS, needs: { affection: 10 } });

    expect(within(saidOver(lacking, heard(null, "pet", spentPetting(65), NOON)), phrases.asks.loved)).toBe(true);
    expect(within(saidOver(lacking, heard(null, "pet", spentPetting(70), NOON)), phrases.asks.affection)).toBe(true);
  });
});

describe("the fun comes before the bed when it can still play", () => {
  it("asks to play, not to sleep, with the energy under 30 but at 15 or more", () => {
    expect(chooseBubble(stateOf({ needs: { energy: 20, fun: 15 } }), null, FIRST)).toBe(phrases.asks.fun[0]);
    expect(chooseBubble(stateOf({ needs: { energy: 15, fun: 15 } }), null, FIRST)).toBe(phrases.asks.fun[0]);
    expect(bubbleSituation(stateOf({ needs: { energy: 20, fun: 15 } }), null)).toBe("asks:fun");
  });

  it("asks for the bed when it is too tired to play: under 15", () => {
    expect(chooseBubble(stateOf({ needs: { energy: 14, fun: 15 } }), null, FIRST)).toBe(phrases.asks.energy[0]);
    expect(chooseBubble(stateOf({ needs: { energy: 5, fun: 0 } }), null, FIRST)).toBe(phrases.asks.energy[0]);
  });

  it("asks for the bed when the fun does not ask", () => {
    expect(chooseBubble(stateOf({ needs: { energy: 20, fun: 30 } }), null, FIRST)).toBe(phrases.asks.energy[0]);
    expect(chooseBubble(stateOf({ needs: { energy: 20, fun: 45 } }), null, FIRST)).toBe(phrases.asks.energy[0]);
  });

  it("still asks for food, bath or mimos first, then to play, then the bed", () => {
    const hungry = { hunger: 20, energy: 20, fun: 15 };

    expect(chooseBubble(stateOf({ needs: hungry }), null, FIRST)).toBe(phrases.asks.hunger[0]);
    expect(chooseBubble(stateOf({ needs: { ...hungry, hunger: 60 } }), null, FIRST)).toBe(phrases.asks.fun[0]);
    expect(chooseBubble(stateOf({ needs: { ...hungry, hunger: 60, fun: 60 } }), null, FIRST)).toBe(
      phrases.asks.energy[0],
    );
  });

  it("leaves mimos aside to play when the hour's pettings are spent", () => {
    const state = stateOf({ now: NOON + BUBBLE_MS, needs: { affection: 5, energy: 20, fun: 15 } });

    expect(chooseBubble(state, capped(), FIRST)).toBe(phrases.asks.fun[0]);
  });

  it("hints at it when sick too", () => {
    const sick = stateOf({ mood: "sick", needs: { energy: 20, fun: 15 } });

    expect(chooseBubble(sick, null, FIRST)).toBe(phrases.sick.fun[0]);
    expect(chooseBubble(stateOf({ mood: "sick", needs: { energy: 14, fun: 1 } }), null, FIRST)).toBe(
      phrases.sick.energy[0],
    );
  });
});

describe("the highlighted ring is the need the bubble hints at", () => {
  it("follows the bubble: food, then fun, then the bed", () => {
    const needs = { hunger: 20, energy: 20, fun: 15 };

    expect(hintedNeed(stateOf({ needs }), null)).toBe("hunger");
    expect(hintedNeed(stateOf({ needs: { ...needs, hunger: 60 } }), null)).toBe("fun");
    expect(hintedNeed(stateOf({ needs: { ...needs, hunger: 60, fun: 60 } }), null)).toBe("energy");
  });

  it("is the bed's ring, not fun's, when the fun is the lowest but it is too tired to play", () => {
    expect(hintedNeed(stateOf({ needs: { energy: 10, fun: 5, hunger: 60 } }), null)).toBe("energy");
  });

  it("is none when nothing asks", () => {
    expect(hintedNeed(stateOf({ needs: { hunger: 45 } }), null)).toBeNull();
    expect(hintedNeed(stateOf({ mood: "sick", needs: { hunger: 45 } }), null)).toBeNull();
  });

  it("is the need a sick pet hints at when it asks", () => {
    expect(hintedNeed(stateOf({ mood: "sick", needs: { hunger: 25, energy: 2, fun: 60 } }), null)).toBe("hunger");
  });

  it("is the affection while it asks for something it loves, the hour's pettings being spent", () => {
    const state = stateOf({ now: NOON + BUBBLE_MS, needs: { affection: 10 } });

    expect(hintedNeed(state, capped())).toBe("affection");
    expect(hintedNeed(stateOf({ now: NOON + BUBBLE_MS, needs: { affection: 10, hunger: 25 } }), capped())).toBe(
      "hunger",
    );
  });

  it("is the one that asks most when asleep, which hints at nothing", () => {
    expect(hintedNeed(stateOf({ asleep: true, needs: { hygiene: 10, fun: 25 } }), null)).toBe("hygiene");
  });
});
