import { describe, expect, it } from "vitest";

import { scrollTopAfter } from "./history";

// A line taller than the list (a pet's answer with its marks, in a sheet of a 320x568
// phone) is read from its start: its end is a pair of buttons, not the text.
describe("where the list scrolls to a line taller than itself", () => {
  const before = { firstKey: "3", lastKey: "6", scrollTop: 40, scrollHeight: 600 };

  it("starts at the new line's top, not at the bottom of the list", () => {
    const after = { firstKey: "3", lastKey: "8", scrollHeight: 760, clientHeight: 100, last: { top: 600, height: 160 } };

    expect(scrollTopAfter(before, after)).toBe(600);
  });

  it("does the same when the list is first filled", () => {
    const empty = { firstKey: null, lastKey: null, scrollTop: 0, scrollHeight: 100 };
    const after = { firstKey: "1", lastKey: "2", scrollHeight: 500, clientHeight: 100, last: { top: 340, height: 160 } };

    expect(scrollTopAfter(empty, after)).toBe(340);
  });

  it("still goes to the bottom for a line that fits", () => {
    const after = { firstKey: "3", lastKey: "8", scrollHeight: 700, clientHeight: 100, last: { top: 640, height: 60 } };

    expect(scrollTopAfter(before, after)).toBe(700);
  });
});
