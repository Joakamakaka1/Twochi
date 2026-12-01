import { describe, expect, it } from "vitest";

import { ACTIVITIES, FOODS, phrases } from "../../shared";
import type { CareAction, CareActionResult, Mood, Need, Pet } from "../../shared";
import { BUBBLE_MS, bubbleSituation, chooseBubble, heard, sameOutcome, tickled } from "./bubble";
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

  it("does not ask at 60 or more", () => {
    expect(within(saidOver(needing("hunger", 60), null), phrases.moods.normal)).toBe(true);
    expect([...saidOver(needing("hunger", 59), null)].some((phrase) => phrases.soft.hunger.includes(phrase))).toBe(true);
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
