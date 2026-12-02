import { describe, expect, it } from "vitest";

import { proposalDone, raisesOf } from "./proposals";

describe("what a care raised, from the engine's deltas", () => {
  it("lists the needs that went up, whole, in Casa's order", () => {
    expect(raisesOf({ affection: 4.4, hunger: 20.6, fun: 0 })).toEqual([
      { need: "hunger", amount: 21 },
      { need: "affection", amount: 4 },
    ]);
  });

  it("leaves out what dropped, did not move or rounds to nothing", () => {
    expect(raisesOf({ energy: -3, hygiene: 0.2, hunger: 0 })).toEqual([]);
    expect(raisesOf({})).toEqual([]);
  });
});

describe("what a tapped button says", () => {
  it("is «hecho» when it raised nothing", () => {
    expect(proposalDone("Darle tortilla", [])).toBe("Darle tortilla: hecho");
  });

  it("adds what it raised, as Casa's «+N» do, so a sheet over the pet still shows them", () => {
    expect(proposalDone("Darle tortilla", [{ need: "hunger", amount: 21 }])).toBe(
      "Darle tortilla: hecho · Sube: Hambre +21",
    );
    expect(
      proposalDone("Jugar: pelota", [
        { need: "fun", amount: 12 },
        { need: "affection", amount: 3 },
      ]),
    ).toBe("Jugar: pelota: hecho · Sube: Diversión +12, Cariño +3");
  });
});
