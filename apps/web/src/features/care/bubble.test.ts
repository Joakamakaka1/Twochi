import { describe, expect, it } from "vitest";

import { ACTIVITIES, FOODS, phrases } from "../../shared";
import type { Affinity, CareAction, CareActionResult, ItemKey, Mood, Need, Pet, Rejection } from "../../shared";
import { BUBBLE_MS, bubbleKey, bubbleSituation, celebrating, chooseBubble, heard, spoken, tickled } from "./bubble";
import type { BubbleState, LastOutcome } from "./bubble";
import { needBars } from "./needBars";
import type { Discovered } from "./tray";

// The device's local time, as the day parts read it: noon of a day in November.
const at = (hour: number) => new Date(2026, 10, 26, hour).getTime();
const NOW = at(12);
const FIRST = () => 0;
const LAST = () => 0.999_999;

type NeedValues = Record<Need, number>;
const FULL: NeedValues = { hunger: 80, energy: 80, hygiene: 80, fun: 80, affection: 80 };
// Every item of both trays given once: nothing left to try.
const ALL_TRIED: Discovered = Object.fromEntries([...FOODS, ...ACTIVITIES].map((key) => [key, 0]));

// The pet as Casa holds it, with its needs frozen at NOW (the clock `hour` overrides).
function stateOf(pet: {
  mood?: Mood;
  asleep?: boolean;
  needs?: Partial<NeedValues>;
  hour?: number;
  round?: number;
  careFailed?: boolean;
  discovered?: Discovered;
}): BubbleState & { pet: Pet } {
  const values = { ...FULL, ...pet.needs };
  const needs = Object.fromEntries(
    Object.entries(values).map(([need, value]) => [
      need,
      { value, updated_at: new Date(NOW).toISOString(), rate_per_hour: 0 },
    ]),
  ) as Pet["needs"];
  const full: Pet = {
    id: "00000000-0000-4000-8000-0000000fb20b",
    name: "Bru",
    model_key: "placeholder",
    asleep: pet.asleep ?? false,
    mood: pet.mood ?? "normal",
    needs,
  };
  return {
    pet: { ...full, discovered: pet.discovered ?? ALL_TRIED },
    bars: needBars(full, new Date(NOW)),
    now: pet.hour === undefined ? NOW : at(pet.hour),
    round: pet.round ?? 0,
    careFailed: pet.careFailed ?? false,
  };
}

function outcome(
  action: CareAction,
  result: Partial<CareActionResult>,
  at = NOW,
): Extract<LastOutcome, { result: CareActionResult }> {
  const applied: CareActionResult = {
    applied: true,
    rejection: null,
    deltas: {},
    reaction: null,
    sickness: null,
    pet: stateOf({}).pet,
  };
  return { action, result: { ...applied, ...result }, at };
}

const refused = (rejection: Rejection, asleep = false) =>
  outcome("feed", { applied: false, rejection, pet: { ...stateOf({}).pet, asleep } });
// What it was given raised its need, as the engine does unless it was already full.
const took = (action: "feed" | "play", item_key: ItemKey, affinity: Affinity) =>
  outcome(action, {
    deltas: action === "feed" ? { hunger: 30 } : { fun: 25, energy: -8 },
    reaction: { item_key, affinity },
  });

describe("the bubble at rest", () => {
  it("says something of its mood when nothing is urgent", () => {
    expect(chooseBubble(stateOf({ mood: "happy" }), null, FIRST)).toBe(phrases.moods.happy[0]);
    expect(chooseBubble(stateOf({ mood: "normal" }), null, FIRST)).toBe(phrases.moods.normal[0]);
    expect(chooseBubble(stateOf({ mood: "sad" }), null, FIRST)).toBe(phrases.moods.sad[0]);
  });

  it("asks for the most urgent need under 30, before its mood", () => {
    const state = stateOf({ mood: "sad", needs: { hunger: 25, hygiene: 15 } });

    expect(chooseBubble(state, null, FIRST)).toBe(phrases.asks.hygiene[0]);
  });

  it("asks for nothing at 30 or more, only softly under 70", () => {
    expect(chooseBubble(stateOf({ needs: { hunger: 30 } }), null, FIRST)).toBe(phrases.soft.hunger[0]);
    expect(chooseBubble(stateOf({ needs: { hunger: 70 } }), null, FIRST)).toBe(phrases.moods.normal[0]);
  });

  it("hints at what it lacks most when sick, even when nothing is under 30", () => {
    const state = stateOf({ mood: "sick", needs: { hunger: 35, energy: 50, hygiene: 32, fun: 60, affection: 45 } });

    expect(chooseBubble(state, null, FIRST)).toBe(phrases.sick.hygiene[0]);
  });

  it("gives the sick hint before any request", () => {
    const state = stateOf({ mood: "sick", needs: { hunger: 20, fun: 10 } });

    expect(chooseBubble(state, null, FIRST)).toBe(phrases.sick.fun[0]);
  });

  it("hints at sleep, not play, when it is bored and its energy asks for rest too", () => {
    const sick = stateOf({ mood: "sick", needs: { fun: 0, energy: 2, hunger: 60, hygiene: 60, affection: 60 } });
    const asking = stateOf({ mood: "sad", needs: { fun: 0, energy: 14, hunger: 60, hygiene: 60, affection: 60 } });

    expect(chooseBubble(sick, null, FIRST)).toBe(phrases.sick.energy[0]);
    expect(chooseBubble(asking, null, FIRST)).toBe(phrases.asks.energy[0]);
  });

  it("still hints at play when it is bored and its energy does not ask for rest", () => {
    const sick = stateOf({ mood: "sick", needs: { fun: 0, energy: 30, hunger: 60, hygiene: 60, affection: 60 } });
    const asking = stateOf({ mood: "sad", needs: { fun: 0, energy: 40, hunger: 60, hygiene: 60, affection: 60 } });

    expect(chooseBubble(sick, null, FIRST)).toBe(phrases.sick.fun[0]);
    expect(chooseBubble(asking, null, FIRST)).toBe(phrases.asks.fun[0]);
  });

  it("only says sleepy things while asleep, sick or asking", () => {
    const state = stateOf({ mood: "sick", asleep: true, needs: { hunger: 5 } });
    const healthy = stateOf({ asleep: true, needs: { hunger: 5 } });

    expect(chooseBubble(state, null, FIRST)).toBe(phrases.asleepSick.unwell[0]);
    expect(chooseBubble(state, null, LAST)).toBe(phrases.asleepSick.unwell.at(-1));
    expect(chooseBubble(healthy, null, FIRST)).toBe(phrases.asleep.afternoon[0]);
    expect(chooseBubble(healthy, null, LAST)).toBe(phrases.asleep.afternoon.at(-1));
  });
});

describe("the bubble after a care action", () => {
  it("says how the pet took each food, naming it", () => {
    const state = stateOf({});

    expect(chooseBubble(state, took("feed", "pizza", 2), FIRST)).toBe(phrases.reactions.food[2][0]("Pizza"));
    expect(chooseBubble(state, took("feed", "broccoli", -2), FIRST)).toBe(phrases.reactions.food[-2][0]("Brócoli"));
    expect(chooseBubble(state, took("feed", "pizza", 2), FIRST)).toContain("Pizza");
  });

  it("says how the pet took each activity, by its affinity", () => {
    const state = stateOf({});
    const affinities: readonly Affinity[] = [2, 1, 0, -1, -2];

    for (const affinity of affinities) {
      expect(chooseBubble(state, took("play", "dance", affinity), LAST)).toBe(
        phrases.reactions.activity[affinity].at(-1)?.("Bailar"),
      );
    }
  });

  it("has its own words for each refusal", () => {
    const rejections: readonly Rejection[] = ["not_caretaker", "asleep", "already_asleep", "already_awake", "too_tired"];

    for (const rejection of rejections) {
      expect(chooseBubble(stateOf({}), refused(rejection), FIRST)).toBe(phrases.rejections[rejection][0]);
    }
  });

  it("grumbles at a refusal even while asleep: the last outcome goes first", () => {
    const state = stateOf({ asleep: true });

    expect(chooseBubble(state, refused("asleep", true), FIRST)).toBe(phrases.rejections.asleep[0]);
  });

  it("grumbles when touched or petted asleep, with words of its own", () => {
    const touchedAsleep = outcome("pet", {
      applied: false,
      rejection: "asleep",
      pet: { ...stateOf({}).pet, asleep: true },
    });

    expect(chooseBubble(stateOf({ asleep: true }), touchedAsleep, FIRST)).toBe(phrases.grumble[0]);
    expect(chooseBubble(stateOf({ asleep: true }), touchedAsleep, LAST)).toBe(phrases.grumble.at(-1));
  });

  it("says «ya vale» to a petting that raised no affection", () => {
    const state = stateOf({});

    expect(chooseBubble(state, outcome("pet", { deltas: { affection: 0 } }), FIRST)).toBe(phrases.enough[0]);
    expect(chooseBubble(state, outcome("pet", { deltas: { affection: 15 } }), FIRST)).toBe(phrases.applied.pet[0]);
  });

  it("says «luego más mimos» to a petting that raised no affection while it still lacks affection", () => {
    const enough = outcome("pet", { deltas: { affection: 0 } });

    expect(chooseBubble(stateOf({ needs: { affection: 20 } }), enough, FIRST)).toBe(phrases.petLater[0]);
    expect(chooseBubble(stateOf({ needs: { affection: 29 } }), enough, LAST)).toBe(phrases.petLater.at(-1));
    // TWO-122, TWO-128: the same 70 as the hour's limit memory (SOFT_ASK_BELOW), not the 30 of the rings.
    expect(chooseBubble(stateOf({ needs: { affection: 69 } }), enough, FIRST)).toBe(phrases.petLater[0]);
    expect(chooseBubble(stateOf({ needs: { affection: 70 } }), enough, FIRST)).toBe(phrases.enough[0]);
  });

  it("says «luego más mimos» when sick and affection is what it lacks most, even from 30 up", () => {
    const enough = outcome("pet", { deltas: { affection: 0 } });
    const sick = (needs: Partial<NeedValues>) => stateOf({ mood: "sick", needs });

    expect(chooseBubble(sick({ affection: 35, hunger: 60, energy: 60 }), enough, FIRST)).toBe(phrases.petLater[0]);
    expect(chooseBubble(sick({ affection: 75, hunger: 20 }), enough, FIRST)).toBe(phrases.enough[0]);
  });

  it("says «luego más mimos» when sick and affection is under 30, whatever else it lacks more", () => {
    const enough = outcome("pet", { deltas: { affection: 0 } });

    expect(chooseBubble(stateOf({ mood: "sick", needs: { affection: 20, hunger: 10 } }), enough, FIRST)).toBe(
      phrases.petLater[0],
    );
  });

  it("says «ya vale» when the affection is not low, a petting near the top included", () => {
    const state = stateOf({ needs: { affection: 99.9 } });

    expect(chooseBubble(state, outcome("pet", { deltas: { affection: 0.1 } }), FIRST)).toBe(phrases.enough[0]);
    expect(chooseBubble(state, outcome("pet", { deltas: { affection: 0 } }), FIRST)).toBe(phrases.enough[0]);
  });

  it("thanks a petting that raised the affection as ever, whatever the affection", () => {
    const petted = outcome("pet", { deltas: { affection: 15 } });

    expect(chooseBubble(stateOf({ needs: { affection: 20 } }), petted, FIRST)).toBe(phrases.applied.pet[0]);
  });

  it("says it is full when what it was given did not raise its need, and still takes the action", () => {
    const state = stateOf({});
    const fed = outcome("feed", {
      deltas: { hunger: 0, affection: 10 },
      reaction: { item_key: "tortilla", affinity: 0 },
    });
    const played = outcome("play", {
      deltas: { fun: 0, energy: -8 },
      reaction: { item_key: "dance", affinity: 0 },
    });
    const bathed = outcome("bathe", { deltas: { hygiene: 0 } });

    expect(chooseBubble(state, fed, FIRST)).toBe(phrases.full.feed[0]);
    expect(chooseBubble(state, played, FIRST)).toBe(phrases.full.play[0]);
    expect(chooseBubble(state, bathed, LAST)).toBe(phrases.full.bathe.at(-1));
  });

  it("is full when the need rose by less than half a point: needs drift down, so «full» is never exactly 100", () => {
    const state = stateOf({});
    const rose = (hunger: number) =>
      outcome("feed", { deltas: { hunger }, reaction: { item_key: "tortilla", affinity: 0 } });

    expect(chooseBubble(state, rose(0.016_554), FIRST)).toBe(phrases.full.feed[0]);
    expect(chooseBubble(state, rose(0.49), FIRST)).toBe(phrases.full.feed[0]);
  });

  it("reacts to the item as ever when the need did rise, a little included", () => {
    const state = stateOf({});
    const fed = outcome("feed", { deltas: { hunger: 0.5 }, reaction: { item_key: "pizza", affinity: 1 } });
    const bathed = outcome("bathe", { deltas: { hygiene: 25 } });

    expect(chooseBubble(state, fed, FIRST)).toBe(phrases.reactions.food[1][0]("Pizza"));
    expect(chooseBubble(state, bathed, FIRST)).toBe(phrases.applied.bathe[0]);
  });

  it("celebrates healing before saying it is full, and says it is full before falling sick", () => {
    const healed = outcome("feed", { deltas: { hunger: 0 }, sickness: "healed" });
    const fellSick = outcome("bathe", { deltas: { hygiene: 0 }, sickness: "fell_sick" });

    expect(chooseBubble(stateOf({}), healed, FIRST)).toBe(phrases.healed[0]);
    expect(chooseBubble(stateOf({}), fellSick, FIRST)).toBe(phrases.full.bathe[0]);
  });

  it("has words for a bath applied without an item", () => {
    const bathed = outcome("bathe", { deltas: { hygiene: 25 } });

    expect(chooseBubble(stateOf({}), bathed, FIRST)).toBe(phrases.applied.bathe[0]);
  });

  it("celebrates healing above the reaction to what healed it", () => {
    const healed = outcome("feed", { reaction: { item_key: "broccoli", affinity: -2 }, sickness: "healed" });

    expect(chooseBubble(stateOf({}), healed, FIRST)).toBe(phrases.healed[0]);
  });

  it("says how it took what it was given, even when that left it sick", () => {
    const fellSick = outcome("play", {
      deltas: { fun: 40, energy: -8 },
      reaction: { item_key: "ball", affinity: 2 },
      sickness: "fell_sick",
    });

    expect(chooseBubble(stateOf({ mood: "sick" }), fellSick, FIRST)).toBe(phrases.reactions.activity[2][0]("Pelota"));
  });

  it("says it feels unwell when an action without an item left it sick", () => {
    const fellSick = outcome("pet", { deltas: { affection: 15 }, sickness: "fell_sick" });

    expect(chooseBubble(stateOf({ mood: "sick" }), fellSick, FIRST)).toBe(phrases.fellSick[0]);
  });

  it("lasts a few seconds, then goes back to the bubble of its state", () => {
    const state = stateOf({ needs: { hunger: 20 } });
    const fed = took("feed", "pizza", 1);

    expect(chooseBubble({ ...state, now: NOW + BUBBLE_MS - 1 }, fed, FIRST)).toBe(phrases.reactions.food[1][0]("Pizza"));
    expect(chooseBubble({ ...state, now: NOW + BUBBLE_MS }, fed, FIRST)).toBe(phrases.asks.hunger[0]);
  });
});

const TICKLE: LastOutcome = { action: "tickle", at: NOW };

describe("the bubble while tickled", () => {
  it("giggles for a few seconds, then goes back to the bubble of its state", () => {
    const state = stateOf({ mood: "happy" });

    expect(chooseBubble(state, TICKLE, FIRST)).toBe(phrases.tickles[0]);
    expect(chooseBubble({ ...state, now: NOW + BUBBLE_MS - 1 }, TICKLE, LAST)).toBe(phrases.tickles.at(-1));
    expect(chooseBubble({ ...state, now: NOW + BUBBLE_MS }, TICKLE, FIRST)).toBe(phrases.moods.happy[0]);
  });

  it("keeps the same giggle while the fit of tickles goes on", () => {
    expect(tickled(TICKLE, NOW + 300)).toBe(TICKLE);
    expect(tickled(TICKLE, NOW + BUBBLE_MS - 1)).toBe(TICKLE);
  });

  it("starts a new giggle after anything else, or once the last one is over", () => {
    expect(tickled(null, NOW)).toEqual({ action: "tickle", at: NOW });
    expect(tickled(TICKLE, NOW + BUBBLE_MS)).toEqual({ action: "tickle", at: NOW + BUBBLE_MS });
    expect(tickled(outcome("pet", { deltas: { affection: 15 } }), NOW + 100)).toEqual({
      action: "tickle",
      at: NOW + 100,
    });
  });
});

describe("an outcome heard during tickles", () => {
  const petted = outcome("pet", { deltas: { affection: 15 } }).result;

  it("leaves the giggle when it is a petting the engine applied, «ya vale» included", () => {
    const enough = outcome("pet", { deltas: { affection: 0 } }).result;

    expect(heard(TICKLE, "pet", petted, NOW + 300)).toBe(TICKLE);
    expect(heard(TICKLE, "pet", enough, NOW + 300)).toBe(TICKLE);
  });

  it("is said at once when it is a refusal or a change of health", () => {
    const refusal = outcome("pet", { applied: false, rejection: "not_caretaker" }).result;
    const healed = outcome("pet", { deltas: { affection: 15 }, sickness: "healed" }).result;
    const fellSick = outcome("pet", { deltas: { affection: 15 }, sickness: "fell_sick" }).result;

    for (const result of [refusal, healed, fellSick]) {
      expect(heard(TICKLE, "pet", result, NOW + 300)).toEqual({ action: "pet", result, at: NOW + 300 });
    }
  });

  it("is said as always once the giggle is over, or with no giggle", () => {
    expect(heard(TICKLE, "pet", petted, NOW + BUBBLE_MS)).toEqual({ action: "pet", result: petted, at: NOW + BUBBLE_MS });
    expect(heard(null, "pet", petted, NOW)).toEqual({ action: "pet", result: petted, at: NOW });
  });
});

describe("celebrating", () => {
  it("is true while the pet talks about having healed", () => {
    const healed = outcome("bathe", { sickness: "healed" });

    expect(celebrating(healed, NOW)).toBe(true);
    expect(celebrating(healed, NOW + BUBBLE_MS)).toBe(false);
  });

  it("is false after anything else, tickles included", () => {
    expect(celebrating(null, NOW)).toBe(false);
    expect(celebrating(TICKLE, NOW)).toBe(false);
    expect(celebrating(outcome("bathe", { sickness: "fell_sick" }), NOW)).toBe(false);
  });
});

describe("the bubble's variety", () => {
  it("picks among several phrases with the random given", () => {
    const state = stateOf({ mood: "happy" });

    const first = chooseBubble(state, null, FIRST);
    const last = chooseBubble(state, null, LAST);

    expect(first).not.toBe(last);
    expect(phrases.moods.happy).toContain(last);
  });

  it("has several phrases for every situation", () => {
    const lists: readonly (readonly unknown[])[] = [
      phrases.healed,
      phrases.fellSick,
      phrases.enough,
      phrases.petLater,
      ...Object.values(phrases.asleep),
      ...Object.values(phrases.woke),
      ...Object.values(phrases.slept),
      phrases.bedtime,
      phrases.tryNew,
      phrases.careTrouble,
      phrases.grumble,
      phrases.tickles,
      ...Object.values(phrases.reactions.food),
      ...Object.values(phrases.reactions.activity),
      ...Object.values(phrases.rejections),
      ...Object.values(phrases.full),
      ...Object.values(phrases.applied),
      ...Object.values(phrases.sick),
      ...Object.values(phrases.asks),
      ...Object.values(phrases.moods),
    ];

    for (const list of lists) expect(list.length).toBeGreaterThanOrEqual(2);
  });
});

describe("the bubble's key", () => {
  it("is new for each outcome, so the same phrase twice in a row is said again", () => {
    const first = outcome("pet", { deltas: { affection: 0 } }, NOW);
    const second = outcome("pet", { deltas: { affection: 0 } }, NOW + 1500);

    expect(chooseBubble({ ...stateOf({}), now: NOW + 1500 }, second, FIRST)).toBe(
      chooseBubble(stateOf({}), first, FIRST),
    );
    expect(bubbleKey(second, NOW + 1500)).not.toBe(bubbleKey(first, NOW));
  });

  it("is the state's once the outcome is over, the same with or without one", () => {
    const fed = took("feed", "pizza", 1);

    expect(bubbleKey(fed, NOW + BUBBLE_MS)).toBe(bubbleKey(null, NOW + BUBBLE_MS));
    expect(bubbleKey(fed, NOW + BUBBLE_MS - 1)).not.toBe(bubbleKey(null, NOW));
  });
});

// The state of each situation the bubble rotates through at rest, with its phrases.
const RESTING: readonly { name: string; state: Parameters<typeof stateOf>[0]; list: readonly string[] }[] = [
  { name: "happy", state: { mood: "happy" }, list: phrases.moods.happy },
  { name: "normal", state: { mood: "normal" }, list: phrases.moods.normal },
  { name: "sad", state: { mood: "sad" }, list: phrases.moods.sad },
  { name: "asking for food", state: { needs: { hunger: 10 } }, list: phrases.asks.hunger },
  { name: "asking for sleep", state: { needs: { energy: 10 } }, list: phrases.asks.energy },
  { name: "asking for a bath", state: { needs: { hygiene: 10 } }, list: phrases.asks.hygiene },
  { name: "asking for play", state: { needs: { fun: 10 } }, list: phrases.asks.fun },
  { name: "asking for affection", state: { needs: { affection: 10 } }, list: phrases.asks.affection },
  { name: "sick and hungry", state: { mood: "sick", needs: { hunger: 5 } }, list: phrases.sick.hunger },
  { name: "sick and bored", state: { mood: "sick", needs: { fun: 5 } }, list: phrases.sick.fun },
  { name: "asleep at night", state: { asleep: true, hour: 2 }, list: phrases.asleep.night },
  { name: "asleep in the morning", state: { asleep: true, hour: 10 }, list: phrases.asleep.morning },
  { name: "asleep in the afternoon", state: { asleep: true, hour: 15 }, list: phrases.asleep.afternoon },
];

const LUCKS = [0, 0.17, 0.5, 0.83, 0.999_999] as const;

// The phrases are literal types; what the bubble says is a string.
const asStrings = (list: readonly string[]): readonly string[] => list;

describe("the bubble changing its words while nothing happens", () => {
  it.each(RESTING)("has at least six phrases when $name", ({ list }) => {
    expect(list.length).toBeGreaterThanOrEqual(6);
  });

  it.each(RESTING)("says another phrase of the same situation each round when $name", ({ state, list }) => {
    for (const luck of LUCKS) {
      let before: string | null = null;
      for (let round = 0; round < 3 * list.length; round += 1) {
        const said = chooseBubble(stateOf({ ...state, round }), null, () => luck);

        expect(list).toContain(said);
        expect(said).not.toBe(before);
        before = said;
      }
    }
  });

  it.each(RESTING)("goes through every phrase of the situation when $name", ({ state, list }) => {
    for (const luck of LUCKS) {
      const said = new Set(list.map((_, round) => chooseBubble(stateOf({ ...state, round }), null, () => luck)));

      expect([...said].sort()).toEqual([...list].sort());
    }
  });

  it("keeps the phrase while the round does not change, however much time goes by", () => {
    const state = stateOf({ mood: "happy", round: 4 });

    expect(chooseBubble(state, null, () => 0.4)).toBe(chooseBubble({ ...state, now: state.now + 5000 }, null, () => 0.4));
  });

  it("does not rotate what it says about an outcome", () => {
    const fed = took("feed", "pizza", 2);

    expect(chooseBubble(stateOf({ round: 0 }), fed, FIRST)).toBe(chooseBubble(stateOf({ round: 7 }), fed, FIRST));
  });
});

describe("the bubble by the time of day", () => {
  it("sleeps with words for the morning, the afternoon and the night", () => {
    expect(phrases.asleep.morning).toContain(chooseBubble(stateOf({ asleep: true, hour: 10 }), null, FIRST));
    expect(phrases.asleep.afternoon).toContain(chooseBubble(stateOf({ asleep: true, hour: 15 }), null, FIRST));
    expect(phrases.asleep.night).toContain(chooseBubble(stateOf({ asleep: true, hour: 23 }), null, FIRST));
    expect(phrases.asleep.night).toContain(chooseBubble(stateOf({ asleep: true, hour: 3 }), null, FIRST));
  });

  it("changes its words at 6, 12 and 20 hours", () => {
    const sleeping = (hour: number) => chooseBubble(stateOf({ asleep: true, hour }), null, FIRST);

    expect(sleeping(5)).toBe(phrases.asleep.night[0]);
    expect(sleeping(6)).toBe(phrases.asleep.morning[0]);
    expect(sleeping(11)).toBe(phrases.asleep.morning[0]);
    expect(sleeping(12)).toBe(phrases.asleep.afternoon[0]);
    expect(sleeping(19)).toBe(phrases.asleep.afternoon[0]);
    expect(sleeping(20)).toBe(phrases.asleep.night[0]);
  });

  it("greets the day when it wakes in the morning, not in the afternoon or at night", () => {
    const woke = (hour: number) => chooseBubble(stateOf({ hour }), outcome("wake", {}, at(hour)), FIRST);

    expect(woke(8)).toBe(phrases.woke.morning[0]);
    expect(woke(17)).toBe(phrases.woke.afternoon[0]);
    expect(woke(23)).toBe(phrases.woke.night[0]);
    expect(phrases.woke.morning[0]).not.toBe(phrases.woke.afternoon[0]);
  });

  it("says goodnight when it goes to sleep at night, and something else by day", () => {
    const slept = (hour: number) => chooseBubble(stateOf({ hour }), outcome("sleep", {}, at(hour)), FIRST);

    expect(slept(23)).toBe(phrases.slept.night[0]);
    expect(slept(10)).toBe(phrases.slept.morning[0]);
    expect(slept(15)).toBe(phrases.slept.afternoon[0]);
  });

  const bedtimeAt = (hour: number, extra: Parameters<typeof stateOf>[0] = {}) =>
    Array.from({ length: 12 }, (_, round) =>
      chooseBubble(stateOf({ mood: "normal", hour, round, ...extra }), null, FIRST),
    ).some((said) => asStrings(phrases.bedtime).includes(said));

  it("suggests going to bed when it is awake from 21 hours until 5, with nothing urgent", () => {
    expect(bedtimeAt(21)).toBe(true);
    expect(bedtimeAt(22)).toBe(true);
    expect(bedtimeAt(23)).toBe(true);
    expect(bedtimeAt(1)).toBe(true);
    expect(bedtimeAt(4)).toBe(true);
  });

  it("does not suggest going to bed earlier or later", () => {
    expect(bedtimeAt(20)).toBe(false);
    expect(bedtimeAt(5)).toBe(false);
    expect(bedtimeAt(14)).toBe(false);
  });

  it("does not suggest going to bed when it asks for something or is sick", () => {
    expect(bedtimeAt(23, { needs: { hunger: 10 } })).toBe(false);
    expect(bedtimeAt(23, { mood: "sick" })).toBe(false);
  });
});

describe("the first phrase at night", () => {
  const first = (hour: number, extra: Parameters<typeof stateOf>[0] = {}, luck = FIRST) =>
    chooseBubble(stateOf({ hour, round: 0, ...extra }), null, luck);
  const invitesToBed = (said: string) => asStrings(phrases.bedtime).includes(said);

  it("invites to bed from 21 hours until 5, whatever the luck, whether happy or not, with nothing to ask", () => {
    for (const hour of [21, 22, 23, 0, 3, 4]) {
      for (const luck of [FIRST, LAST]) {
        expect(invitesToBed(first(hour, { mood: "happy" }, luck))).toBe(true);
        expect(invitesToBed(first(hour, { mood: "normal" }, luck))).toBe(true);
      }
    }
  });

  it("is the usual one by day and before 21 hours", () => {
    for (const hour of [5, 9, 14, 20]) expect(invitesToBed(first(hour, { mood: "happy" }))).toBe(false);
    expect(phrases.moods.happy).toContain(first(20, { mood: "happy" }));
  });

  it("is the soft request when there is one: it lacks something and is not happy", () => {
    expect(phrases.soft.hunger).toContain(first(22, { mood: "normal", needs: { hunger: 50 } }));
    expect(phrases.soft.hunger).toContain(first(21, { mood: "sad", needs: { hunger: 50 } }, LAST));
  });

  it("gives way to what the pet asks, the introduction, being asleep and being sick", () => {
    expect(phrases.asks.hunger).toContain(first(23, { needs: { hunger: 10 } }));
    expect(phrases.intro).toContain(chooseBubble({ ...stateOf({ hour: 23, round: 0 }), firstVisit: true }, null, FIRST));
    expect(phrases.asleep.night).toContain(first(23, { asleep: true }));
    expect(invitesToBed(first(23, { mood: "sick" }))).toBe(false);
  });

  it("goes on with the other phrases in the rounds that follow", () => {
    const rounds = Array.from({ length: 8 }, (_, round) =>
      chooseBubble(stateOf({ hour: 22, mood: "happy", round }), null, FIRST),
    );

    expect(rounds.some((said) => !invitesToBed(said))).toBe(true);
  });
});

describe("the bubble inviting to try something new", () => {
  const invitesWith = (extra: Parameters<typeof stateOf>[0]) =>
    Array.from({ length: 24 }, (_, round) => chooseBubble(stateOf({ ...extra, round }), null, FIRST)).some((said) =>
      asStrings(phrases.tryNew).includes(said),
    );
  // Every item tried but the ones named.
  const triedBut = (...keys: ItemKey[]): Discovered =>
    Object.fromEntries([...FOODS, ...ACTIVITIES].filter((key) => !keys.includes(key)).map((key) => [key, 0]));

  it("sometimes invites when nothing is urgent and the trays have something untried", () => {
    expect(invitesWith({ discovered: {} })).toBe(true);
    expect(invitesWith({ discovered: triedBut("ball") })).toBe(true);
    expect(invitesWith({ discovered: triedBut("pizza"), mood: "sad" })).toBe(true);
  });

  it("does not invite when every item was tried", () => {
    expect(invitesWith({ discovered: ALL_TRIED })).toBe(false);
  });

  it("does not invite when something is urgent, it is sick or it is asleep", () => {
    expect(invitesWith({ discovered: {}, needs: { fun: 10 } })).toBe(false);
    expect(invitesWith({ discovered: {}, mood: "sick" })).toBe(false);
    expect(invitesWith({ discovered: {}, asleep: true })).toBe(false);
  });
});

describe("the bubble after a care action failed", () => {
  const neutral = (extra: Parameters<typeof stateOf>[0]) =>
    chooseBubble(stateOf({ ...extra, careFailed: true }), null, FIRST);

  it("says something neutral instead of its mood", () => {
    expect(phrases.careTrouble).toContain(neutral({ mood: "happy" }));
    expect(phrases.careTrouble).toContain(neutral({ mood: "normal", discovered: {}, hour: 23 }));
  });

  it("keeps quiet about what it asks for or feels while the failure is there", () => {
    expect(phrases.careTrouble).toContain(neutral({ needs: { hunger: 10 } }));
    expect(phrases.careTrouble).toContain(neutral({ mood: "sick" }));
  });

  it("does not go on about the last outcome", () => {
    const state = stateOf({ careFailed: true });

    expect(phrases.careTrouble).toContain(chooseBubble(state, took("feed", "pizza", 2), FIRST));
  });

  it("is neutral in every round, never repeating the previous one", () => {
    let before: string | null = null;
    for (let round = 0; round < 8; round += 1) {
      const said = chooseBubble(stateOf({ careFailed: true, round }), null, FIRST);

      expect(phrases.careTrouble).toContain(said);
      expect(said).not.toBe(before);
      before = said;
    }
  });

  it("goes back to normal once the failure is gone", () => {
    expect(chooseBubble(stateOf({ mood: "happy", careFailed: false }), null, FIRST)).toBe(phrases.moods.happy[0]);
  });

  it("goes on sleeping when it is asleep", () => {
    expect(phrases.asleep.afternoon).toContain(neutral({ asleep: true }));
  });
});

describe("bubbleSituation: what the bubble is about, whichever phrase of it comes up", () => {
  const about = (state: Parameters<typeof stateOf>[0], last: LastOutcome | null = null) =>
    bubbleSituation(stateOf(state), last);

  it("stays the same while only the round or the clock moves", () => {
    for (const mood of ["happy", "normal", "sad"] as const) {
      expect(about({ mood, round: 5 })).toBe(about({ mood, round: 0 }));
    }
    expect(about({ needs: { hunger: 10 }, round: 3 })).toBe(about({ needs: { hunger: 10 }, round: 0 }));
    expect(about({ asleep: true, round: 2, hour: 3 })).toBe(about({ asleep: true, round: 0, hour: 14 }));
    expect(about({ mood: "normal", hour: 23 })).toBe(about({ mood: "normal", hour: 14 }));
    expect(about({ mood: "normal", discovered: {} })).toBe(about({ mood: "normal" }));
  });

  it("changes when its mood, its sleep, what it asks for or its sickness do", () => {
    const situations = [
      about({ mood: "happy" }),
      about({ mood: "sad" }),
      about({ asleep: true }),
      about({ needs: { hunger: 10 } }),
      about({ needs: { fun: 10 } }),
      about({ mood: "sick", needs: { hunger: 5 } }),
      about({ mood: "sick", needs: { fun: 5 } }),
      about({ careFailed: true }),
    ];

    expect(new Set(situations).size).toBe(situations.length);
  });

  it("is each outcome's own, even the same one twice", () => {
    const first = outcome("pet", { deltas: { affection: 0 } }, NOW);
    const second = outcome("pet", { deltas: { affection: 0 } }, NOW + 1500);

    expect(bubbleSituation({ ...stateOf({}), now: NOW + 1500 }, second)).not.toBe(bubbleSituation(stateOf({}), first));
  });

  it("is the failure's while a care action has failed, and the state's again after", () => {
    expect(about({ careFailed: true })).toBe(about({ careFailed: true, mood: "happy", round: 4 }));
    expect(about({ careFailed: false })).not.toBe(about({ careFailed: true }));
  });
});

describe("spoken: what a screen reader is told", () => {
  it("tells the first phrase", () => {
    expect(spoken(null, "mood:happy", "¡Hola!")).toEqual({ situation: "mood:happy", text: "¡Hola!" });
  });

  it("keeps what it told while the situation is the same, whatever phrase comes up", () => {
    const told = spoken(null, "mood:happy", "¡Hola!");

    expect(spoken(told, "mood:happy", "¡Qué bien!")).toBe(told);
  });

  it("tells the new phrase when the situation changes, or comes from a new outcome", () => {
    const told = spoken(null, "mood:happy", "¡Hola!");

    expect(spoken(told, "asks:hunger", "¡Tengo hambre!")).toEqual({ situation: "asks:hunger", text: "¡Tengo hambre!" });
    expect(spoken(told, "failure", "Vaya…")).toEqual({ situation: "failure", text: "Vaya…" });
  });
});
