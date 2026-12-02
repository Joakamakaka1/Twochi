import { describe, expect, it } from "vitest";

import type { Pet } from "../../shared";
import { headerChips } from "./headerChips";

const MOODS: readonly Pet["mood"][] = ["happy", "normal", "sad", "sick"];

describe("headerChips", () => {
  it("says only the mood while the pet is awake, the usual state needing no chip", () => {
    for (const mood of MOODS) {
      expect(headerChips({ asleep: false, mood })).toEqual([{ kind: "mood", mood }]);
    }
  });

  it("says the sleep first and the mood after it while the pet sleeps", () => {
    for (const mood of MOODS) {
      expect(headerChips({ asleep: true, mood })).toEqual([{ kind: "asleep" }, { kind: "mood", mood }]);
    }
  });
});
