import { describe, expect, it } from "vitest";

import { coversPet, sheetBox } from "./sheetBox";
import type { VisibleViewport } from "./sheetBox";

const view = (over: Partial<VisibleViewport> & Pick<VisibleViewport, "width" | "height">): VisibleViewport => ({
  layoutHeight: over.height,
  offsetTop: 0,
  landscape: false,
  ...over,
});

const covers = (screen: VisibleViewport, tall = false) => coversPet(screen, sheetBox(screen, tall));

// Casa's pet stands below its header and the need rings: a sheet that rises past them hides it.
describe("whether the chat sheet hides Casa's pet", () => {
  it("does on a 320x568 phone, where the lowest sheet still reaches the pet's head", () => {
    expect(covers(view({ width: 320, height: 568 }))).toBe(true);
  });

  it("does not where the sheet at rest leaves the pet's head in sight", () => {
    expect(covers(view({ width: 375, height: 667 }))).toBe(false);
    expect(covers(view({ width: 375, height: 812 }))).toBe(false);
  });

  it("does when it is enlarged, even on a tall phone", () => {
    expect(covers(view({ width: 375, height: 812 }), true)).toBe(true);
  });

  it("does not as a column at the side of a phone on its side", () => {
    expect(covers(view({ width: 812, height: 375, landscape: true }))).toBe(false);
  });
});
