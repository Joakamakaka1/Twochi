import { describe, expect, it } from "vitest";

import type { Pet } from "../../shared";
import { mostUrgent, needBars } from "./needBars";

const READ_AT = "2026-11-22T12:00:00Z";

function petWith(values: Record<keyof Pet["needs"], [number, number]>): Pet {
  const need = ([value, ratePerHour]: [number, number]) => ({
    value,
    updated_at: READ_AT,
    rate_per_hour: ratePerHour,
  });
  return {
    id: "00000000-0000-4000-8000-0000000fb20b",
    name: "Bru",
    model_key: "placeholder",
    asleep: false,
    mood: "normal",
    needs: {
      hunger: need(values.hunger),
      energy: need(values.energy),
      hygiene: need(values.hygiene),
      fun: need(values.fun),
      affection: need(values.affection),
    },
  };
}

const at = (iso: string) => new Date(iso);

describe("needBars", () => {
  it("shows the five needs in order, each at its value now", () => {
    const pet = petWith({ hunger: [80, -4], energy: [70, -3], hygiene: [60, -2], fun: [50, -6], affection: [40, -1] });

    const bars = needBars(pet, at("2026-11-22T14:00:00Z"));

    expect(bars.map((bar) => [bar.need, bar.value])).toEqual([
      ["hunger", 72],
      ["energy", 64],
      ["hygiene", 56],
      ["fun", 38],
      ["affection", 38],
    ]);
  });

  it("marks «la pide» on the needs under 30, and not at 30", () => {
    const pet = petWith({ hunger: [29.9, 0], energy: [30, 0], hygiene: [0, 0], fun: [31, 0], affection: [100, 0] });

    const asking = needBars(pet, at(READ_AT)).filter((bar) => bar.asks);

    expect(asking.map((bar) => bar.need)).toEqual(["hunger", "hygiene"]);
  });

  it("starts asking when the need drops under 30 while the screen is open", () => {
    const pet = petWith({ hunger: [34, -4], energy: [80, 0], hygiene: [80, 0], fun: [80, 0], affection: [80, 0] });
    const hunger = (iso: string) => needBars(pet, at(iso))[0];

    expect(hunger("2026-11-22T12:59:00Z")?.asks).toBe(false);
    expect(hunger("2026-11-22T13:01:00Z")?.asks).toBe(true);
  });

  it("does not go up when the device clock is behind the server", () => {
    const pet = petWith({ hunger: [25, -4], energy: [80, -3], hygiene: [80, -2], fun: [80, -5], affection: [80, -3] });

    const bars = needBars(pet, at("2026-11-22T10:00:00Z"));

    expect(bars.map((bar) => bar.value)).toEqual([25, 80, 80, 80, 80]);
    expect(bars[0]?.asks).toBe(true);
  });
});

describe("mostUrgent", () => {
  const urgentAt = (values: Record<keyof Pet["needs"], number>) => {
    const still = (value: number): [number, number] => [value, 0];
    const pet = petWith({
      hunger: still(values.hunger),
      energy: still(values.energy),
      hygiene: still(values.hygiene),
      fun: still(values.fun),
      affection: still(values.affection),
    });
    return mostUrgent(needBars(pet, at(READ_AT)));
  };

  it("highlights nothing while the pet asks for nothing", () => {
    expect(urgentAt({ hunger: 30, energy: 80, hygiene: 55, fun: 31, affection: 100 })).toBeNull();
  });

  it("highlights the need it asks for most: the lowest under 30", () => {
    expect(urgentAt({ hunger: 25, energy: 80, hygiene: 12, fun: 29, affection: 60 })).toBe("hygiene");
    expect(urgentAt({ hunger: 80, energy: 80, hygiene: 80, fun: 80, affection: 3 })).toBe("affection");
  });

  it("breaks a tie by the order the needs are shown in", () => {
    expect(urgentAt({ hunger: 50, energy: 10, hygiene: 80, fun: 10, affection: 10 })).toBe("energy");
  });
});

describe("the energy of a pet asleep", () => {
  // Asleep the API gives the energy a rising rate and the others falling ones.
  const asleepWith = (asleep: boolean) => ({
    ...petWith({
      hunger: [10, asleep ? -1 : -4],
      energy: [10, asleep ? 12 : -4],
      hygiene: [10, asleep ? -1.5 : -2],
      fun: [80, 0],
      affection: [80, 0],
    }),
    asleep,
  });
  const asking = (pet: Pet) =>
    needBars(pet, at(READ_AT))
      .filter((bar) => bar.asks)
      .map((bar) => bar.need);

  it("does not ask for rest while it sleeps: the energy is rising", () => {
    expect(asking(asleepWith(true))).toEqual(["hunger", "hygiene"]);
    expect(mostUrgent(needBars(asleepWith(true), at(READ_AT)))).toBe("hunger");
  });

  it("asks for any need that is not rising, whatever the pet does", () => {
    const pet = { ...asleepWith(true), asleep: false };

    expect(asking(pet)).toEqual(["hunger", "hygiene"]);
  });

  it("asks for rest while it is awake", () => {
    expect(asking(asleepWith(false))).toEqual(["hunger", "energy", "hygiene"]);
  });
});
