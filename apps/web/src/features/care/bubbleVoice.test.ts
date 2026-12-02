import { describe, expect, it } from "vitest";

import { ACTIVITIES, FOODS, phrases, texts } from "../../shared";
import type { Affinity, CareAction, CareActionResult, ItemKey, Mood, Need, Pet } from "../../shared";
import { bubbleSituation, chooseBubble, givenCare, isFirstVisit } from "./bubble";
import type { BubbleState, LastOutcome } from "./bubble";
import { NEEDS, needBars } from "./needBars";
import type { Discovered } from "./tray";

// TWO-122: the pet's own voice. The device's local time, as the day parts read it.
const NOON = new Date(2026, 10, 26, 12).getTime();
const FIRST = () => 0;
const LUCKS = [0, 0.17, 0.5, 0.83, 0.999_999] as const;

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

function stateOf(options: {
  mood?: Mood;
  asleep?: boolean;
  needs?: Partial<NeedValues>;
  round?: number;
  firstVisit?: boolean;
  careFailed?: boolean;
}): BubbleState {
  const pet = petOf(options.needs ?? {}, options.mood, options.asleep);
  return {
    pet: { ...pet, discovered: ALL_TRIED },
    bars: needBars(pet, new Date(NOON)),
    now: NOON,
    round: options.round ?? 0,
    careFailed: options.careFailed ?? false,
    ...(options.firstVisit === undefined ? {} : { firstVisit: options.firstVisit }),
  };
}

function outcome(action: CareAction, result: Partial<CareActionResult>): LastOutcome {
  const applied: CareActionResult = {
    applied: true,
    rejection: null,
    deltas: {},
    reaction: null,
    sickness: null,
    pet: petOf({}),
  };
  return { action, result: { ...applied, ...result }, at: NOON };
}

// Given with its need already full: the engine applies it and raises nothing.
const fullWith = (action: "feed" | "play", item_key: ItemKey, affinity: Affinity) =>
  outcome(action, {
    deltas: action === "feed" ? { hunger: 0 } : { fun: 0, energy: -8 },
    reaction: { item_key, affinity },
  });

const AFFINITIES = [2, 1, -1, -2] as const;

describe("the taste that comes out with the need full", () => {
  it("says what it thinks of a food while saying it cannot eat more", () => {
    for (const affinity of AFFINITIES) {
      const said = chooseBubble(stateOf({}), fullWith("feed", "pizza", affinity), FIRST);

      expect(said).toBe(phrases.fullTaste.food[affinity][0]("Pizza"));
      expect(said).toContain("Pizza");
    }
  });

  it("rejects, comically, what it hates, even when it is full: «¿Leer? ¡Puaj!»", () => {
    const said = chooseBubble(stateOf({}), fullWith("play", "reading", -2), FIRST);

    expect(said).toBe(phrases.fullTaste.activity[-2][0](texts.care.items.reading));
    expect(said).toContain("Leer");
    expect(said).toContain("Puaj");
  });

  it("says what it thinks of an activity while saying it has played enough", () => {
    for (const affinity of AFFINITIES) {
      const said = chooseBubble(stateOf({}), fullWith("play", "dance", affinity), FIRST);

      expect(said).toBe(phrases.fullTaste.activity[affinity][0]("Bailar"));
    }
  });

  it("varies with the luck, and every phrase names the item and says it is enough", () => {
    for (const kind of ["food", "activity"] as const) {
      for (const affinity of AFFINITIES) {
        const list = phrases.fullTaste[kind][affinity];
        expect(list.length).toBeGreaterThanOrEqual(2);
        for (const phrase of list) expect(phrase("Item")).toContain("Item");
      }
    }
    const lucky = chooseBubble(stateOf({}), fullWith("play", "dance", 2), () => 0.999_999);
    expect(lucky).not.toBe(chooseBubble(stateOf({}), fullWith("play", "dance", 2), FIRST));
  });

  it("stays neutral when the taste is neutral, with nothing to say about it", () => {
    expect(chooseBubble(stateOf({}), fullWith("feed", "pizza", 0), FIRST)).toBe(phrases.full.feed[0]);
    expect(chooseBubble(stateOf({}), fullWith("play", "dance", 0), FIRST)).toBe(phrases.full.play[0]);
  });

  it("has no taste to tell for a bath, which has no item", () => {
    expect(chooseBubble(stateOf({}), outcome("bathe", { deltas: { hygiene: 0 } }), FIRST)).toBe(phrases.full.bathe[0]);
  });

  it("reacts as ever when the need rose", () => {
    const fed = outcome("feed", { deltas: { hunger: 30 }, reaction: { item_key: "pizza", affinity: -2 } });

    expect(chooseBubble(stateOf({}), fed, FIRST)).toBe(phrases.reactions.food[-2][0]("Pizza"));
  });
});

describe("the first visit", () => {
  const pet = { discovered: {} };

  it("is when nothing was given yet and the couple never had a streak", () => {
    expect(isFirstVisit(pet, { current: 0, best: 0, today: "both_missing" })).toBe(true);
  });

  it("is over once a taste is discovered", () => {
    expect(isFirstVisit({ discovered: { pizza: 0 } }, { current: 0, best: 0, today: "both_missing" })).toBe(false);
  });

  it("is over once the couple has had a streak, current or record", () => {
    expect(isFirstVisit(pet, { current: 0, best: 1, today: "both_missing" })).toBe(false);
    expect(isFirstVisit(pet, { current: 2, best: 2, today: "counted" })).toBe(false);
  });

  it("introduces the house in the pet's voice while nothing is urgent, rotating its phrases", () => {
    const state = stateOf({ firstVisit: true });
    const said = new Set<string>();
    for (const luck of LUCKS) {
      for (let round = 0; round < 12; round += 1) said.add(chooseBubble({ ...state, round }, null, () => luck));
    }

    expect([...said].every((phrase) => phrases.intro.includes(phrase))).toBe(true);
    expect(said.size).toBe(phrases.intro.length);
    expect(phrases.intro.length).toBeGreaterThanOrEqual(4);
    expect(phrases.intro.length).toBeLessThanOrEqual(6);
  });

  it("explains the rooms, what «sin probar» is and what the streak is", () => {
    const text = phrases.intro.join(" ");

    for (const room of ["cocina", "salón", "baño", "dormitorio"]) expect(text).toContain(room);
    expect(text).toContain("sin probar");
    expect(text).toContain("racha");
  });

  it("does not reveal any taste (ADR 0015)", () => {
    for (const phrase of phrases.intro) expect(phrase).not.toMatch(/me (encanta|gusta|chifla)|favorit|odio|asco/i);
  });

  it("is about this situation for a screen reader, not the mood's", () => {
    expect(bubbleSituation(stateOf({ firstVisit: true }), null)).toBe("intro");
    expect(bubbleSituation(stateOf({ firstVisit: false }), null)).toBe("mood:normal");
  });

  it("gives way to sleep, sickness, a failure and what just happened", () => {
    const asleep = chooseBubble(stateOf({ firstVisit: true, asleep: true }), null, FIRST);
    const sick = chooseBubble(stateOf({ firstVisit: true, mood: "sick", needs: { hunger: 10 } }), null, FIRST);
    const failed = chooseBubble(stateOf({ firstVisit: true, careFailed: true }), null, FIRST);
    const petted = chooseBubble(stateOf({ firstVisit: true }), outcome("pet", { deltas: { affection: 10 } }), FIRST);

    expect(phrases.intro).not.toContain(asleep);
    expect(phrases.intro).not.toContain(sick);
    expect(phrases.intro).not.toContain(failed);
    expect(phrases.intro).not.toContain(petted);
  });

  it("says its mood as before when it is not the first visit", () => {
    for (const firstVisit of [false, undefined]) {
      const said = chooseBubble(stateOf({ firstVisit }), null, FIRST);

      expect(phrases.moods.normal).toContain(said);
    }
  });
});

describe("the first care ends the introduction", () => {
  it("remembers a care the engine applied", () => {
    expect(givenCare(false, outcome("pet", {}).result as CareActionResult)).toBe(true);
  });

  it("does not take a refusal for a care", () => {
    const refused = outcome("feed", { applied: false, rejection: "asleep" }).result as CareActionResult;

    expect(givenCare(false, refused)).toBe(false);
  });

  it("never forgets one", () => {
    const refused = outcome("feed", { applied: false, rejection: "asleep" }).result as CareActionResult;

    expect(givenCare(true, refused)).toBe(true);
  });
});

describe("a petting that raised nothing with the affection low but not under 30", () => {
  const enough = outcome("pet", { deltas: { affection: 0 } });

  it("says «luego más» from 30 up to 60, as the hour's limit is remembered", () => {
    for (const affection of [30, 45, 59]) {
      expect(chooseBubble(stateOf({ needs: { affection } }), enough, FIRST)).toBe(phrases.petLater[0]);
    }
  });

  it("says «ya está bien de mimos» from 60 up", () => {
    for (const affection of [60, 80, 99.9]) {
      expect(chooseBubble(stateOf({ needs: { affection } }), enough, FIRST)).toBe(phrases.enough[0]);
    }
  });
});

describe("the header has no word with gender", () => {
  it("says the pet's state and sickness without an adjective that agrees with it", () => {
    expect(texts.care.asleep).toBe("Durmiendo");
    expect(texts.care.awake).toBe("Con los ojos abiertos");
    expect(texts.care.moods.sick).toBe("Con malestar");
  });
});
