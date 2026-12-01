import { describe, expect, it } from "vitest";

import { needRaises } from "./needRaises";

describe("needRaises", () => {
  it("lists each need the care raised with its amount, in the order Casa draws the needs", () => {
    expect(needRaises({ affection: 10, hunger: 45 })).toEqual([
      { need: "hunger", amount: 45 },
      { need: "affection", amount: 10 },
    ]);
  });

  it("rounds each raise to the whole number the person reads", () => {
    expect(needRaises({ hunger: 44.6, fun: 9.4 })).toEqual([
      { need: "hunger", amount: 45 },
      { need: "fun", amount: 9 },
    ]);
  });

  it("leaves out a raise that rounds to nothing", () => {
    expect(needRaises({ hunger: 0.4, energy: 0.49, fun: 3 })).toEqual([{ need: "fun", amount: 3 }]);
  });

  it("shows nothing when nothing rose: no deltas, zeros or only drops", () => {
    expect(needRaises({})).toEqual([]);
    expect(needRaises({ hunger: 0, affection: 0 })).toEqual([]);
    expect(needRaises({ energy: -12, fun: -0.2 })).toEqual([]);
  });

  it("keeps the raises when another need dropped", () => {
    expect(needRaises({ hunger: 30, energy: -5 })).toEqual([{ need: "hunger", amount: 30 }]);
  });

  it("ignores keys that are not needs", () => {
    expect(needRaises({ mystery: 20 })).toEqual([]);
  });
});
