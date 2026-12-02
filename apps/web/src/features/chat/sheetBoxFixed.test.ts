import { describe, expect, it } from "vitest";

import { sheetBox } from "./sheetBox";
import type { VisibleViewport } from "./sheetBox";

const view = (over: Partial<VisibleViewport> & Pick<VisibleViewport, "width" | "height">): VisibleViewport => ({
  layoutHeight: over.height,
  offsetTop: 0,
  landscape: false,
  ...over,
});

// What the sheet takes besides its list (grabber, heading, form, and the buttons or notices the
// pet's answer brings) is `fixed`: the sheet is never lower than that plus a few lines of the list.
describe("the chat sheet's height for what it holds besides its list", () => {
  const phone = view({ width: 320, height: 568 });

  it("is the usual minimum while it holds only its heading and its form", () => {
    expect(sheetBox(phone, false, 185).height).toBe(288);
    expect(sheetBox(phone, false, null).height).toBe(288);
  });

  it("grows by what the pet's buttons take, so the answer above them stays readable", () => {
    expect(sheetBox(phone, false, 243).height).toBe(346);
    expect(sheetBox(view({ width: 375, height: 812 }), false, 300).height).toBe(403);
  });

  it("keeps its usual share of a tall screen while that is more than it needs", () => {
    expect(sheetBox(view({ width: 375, height: 812 }), false, 185).height).toBe(325);
    expect(sheetBox(view({ width: 375, height: 812 }), true, 243).height).toBe(650);
  });

  it("is never taller than what is visible, whatever it holds", () => {
    expect(sheetBox(phone, false, 900).height).toBe(568);
    expect(sheetBox(view({ width: 375, height: 250, layoutHeight: 568 }), false, 243)).toEqual({
      layout: "bottom",
      height: 250,
      bottom: 318,
    });
  });
});
