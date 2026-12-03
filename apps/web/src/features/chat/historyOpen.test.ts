import { describe, expect, it } from "vitest";

import { isLaidOut, scrollTopAfter } from "./history";

// The sheet is a dialog: until it is open its list has no height, and what is measured then
// says nothing. Measured as if it did, the lines of a reopened chat counted as seen and the
// list stayed at its top, with the oldest ones.
describe("a list whose dialog is not open yet", () => {
  const empty = { firstKey: null, lastKey: null, scrollTop: 0, scrollHeight: 0 };

  it("has no height to lay out", () => {
    expect(isLaidOut({ clientHeight: 0 })).toBe(false);
    expect(isLaidOut({ clientHeight: 103 })).toBe(true);
  });

  it("is not scrolled anywhere", () => {
    const closed = { firstKey: "1", lastKey: "74", scrollHeight: 0, clientHeight: 0 };

    expect(scrollTopAfter(empty, closed)).toBeNull();
  });

  it("goes to the newest line once it is open and measured", () => {
    const open = { firstKey: "1", lastKey: "74", scrollHeight: 4200, clientHeight: 103 };

    expect(scrollTopAfter(empty, open)).toBe(4200);
  });
});
