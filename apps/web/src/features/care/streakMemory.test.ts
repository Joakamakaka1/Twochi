import { describe, expect, it } from "vitest";

import { streakMemory } from "./streakMemory";

const NOON = new Date(2026, 11, 2, 12).getTime();
const LATE = new Date(2026, 11, 2, 23, 59).getTime();
const NEXT_MORNING = new Date(2026, 11, 3, 0, 1).getTime();

function stored(): Pick<Storage, "getItem" | "setItem"> & { values: Map<string, string> } {
  const values = new Map<string, string>();
  return {
    values,
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => void values.set(key, value),
  };
}

describe("streakMemory", () => {
  it("remembers what was said, by kind, for the pet's local day", () => {
    const memory = streakMemory("pet-1", stored());

    expect(memory.has("ended", NOON)).toBe(false);
    memory.add("ended", NOON);

    expect(memory.has("ended", NOON)).toBe(true);
    expect(memory.has("ended", LATE)).toBe(true);
    expect(memory.has("counted", NOON)).toBe(false);
  });

  it("forgets it with the local midnight", () => {
    const memory = streakMemory("pet-1", stored());
    memory.add("ended", NOON);

    expect(memory.has("ended", NEXT_MORNING)).toBe(false);
  });

  it("keeps what each pet was told apart, and keeps it past the life of one memory", () => {
    const storage = stored();
    streakMemory("pet-1", storage).add("record", NOON);

    expect(streakMemory("pet-1", storage).has("record", NOON)).toBe(true);
    expect(streakMemory("pet-2", storage).has("record", NOON)).toBe(false);
  });

  it("keeps the earlier kinds of the day when it adds another", () => {
    const memory = streakMemory("pet-1", stored());
    memory.add("counted", NOON);
    memory.add("record", NOON);

    expect(memory.has("counted", NOON)).toBe(true);
    expect(memory.has("record", NOON)).toBe(true);
  });

  it("starts the new day clean when it adds the first thing of it", () => {
    const memory = streakMemory("pet-1", stored());
    memory.add("counted", NOON);
    memory.add("ended", NEXT_MORNING);

    expect(memory.has("counted", NEXT_MORNING)).toBe(false);
    expect(memory.has("ended", NEXT_MORNING)).toBe(true);
  });

  it("remembers nothing, and does not fail, without a place to keep it", () => {
    const memory = streakMemory("pet-1", null);
    memory.add("ended", NOON);

    expect(memory.has("ended", NOON)).toBe(false);
  });

  it("remembers nothing, and does not fail, when the storage throws", () => {
    const memory = streakMemory("pet-1", {
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("full");
      },
    });
    memory.add("ended", NOON);

    expect(memory.has("ended", NOON)).toBe(false);
  });

  it("ignores what it cannot read", () => {
    const storage = stored();
    for (const junk of ["not json", "null", "[]", '{"day":3,"kinds":"x"}', '{"day":"2026-12-02"}']) {
      storage.values.set("twochi.streak-said.pet-1", junk);
      const memory = streakMemory("pet-1", storage);

      expect(memory.has("ended", NOON)).toBe(false);
      memory.add("ended", NOON);
      expect(memory.has("ended", NOON)).toBe(true);
    }
  });
});
