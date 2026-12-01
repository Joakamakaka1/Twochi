import { describe, expect, it } from "vitest";

import { keyboardInset, sheetBox } from "./sheetBox";
import type { VisibleViewport } from "./sheetBox";

const view = (over: Partial<VisibleViewport> & Pick<VisibleViewport, "width" | "height">): VisibleViewport => ({
  layoutHeight: over.height,
  offsetTop: 0,
  landscape: false,
  ...over,
});

describe("the keyboard's height over the layout viewport", () => {
  it("is nothing when the browser resizes the layout for the keyboard", () => {
    expect(keyboardInset({ layoutHeight: 308, height: 308, offsetTop: 0 })).toBe(0);
  });

  it("is what the visual viewport lost at the bottom when the layout keeps its size", () => {
    expect(keyboardInset({ layoutHeight: 568, height: 308, offsetTop: 0 })).toBe(260);
  });

  it("leaves out what the page was panned down to keep the field in sight", () => {
    expect(keyboardInset({ layoutHeight: 568, height: 308, offsetTop: 40 })).toBe(220);
  });

  it("is never negative, as on a page zoomed in", () => {
    expect(keyboardInset({ layoutHeight: 568, height: 600, offsetTop: 0 })).toBe(0);
  });
});

describe("the chat sheet's box", () => {
  it("rests at under half of a tall phone, so the pet stays in sight above it", () => {
    expect(sheetBox(view({ width: 375, height: 812 }), false)).toEqual({ layout: "bottom", height: 325, bottom: 0 });
  });

  it("never gets lower than what fits the heading, a few lines and the form", () => {
    expect(sheetBox(view({ width: 320, height: 568 }), false)).toEqual({ layout: "bottom", height: 288, bottom: 0 });
  });

  it("grows when it is enlarged, by the person or for a note", () => {
    expect(sheetBox(view({ width: 375, height: 812 }), true).height).toBe(650);
    expect(sheetBox(view({ width: 320, height: 568 }), true).height).toBe(454);
  });

  it("rises over the keyboard and takes what is left, never more than the visible viewport", () => {
    const keyboard = view({ width: 375, height: 250, layoutHeight: 568 });
    expect(sheetBox(keyboard, false)).toEqual({ layout: "bottom", height: 250, bottom: 318 });
  });

  it("is a column at the side of a phone on its side, where there is no height for a sheet", () => {
    expect(sheetBox(view({ width: 812, height: 375, landscape: true }), false)).toEqual({
      layout: "side",
      height: 375,
      bottom: 0,
    });
  });

  it("stays at the bottom on a wide, tall screen and on a phone whose keyboard shrank it", () => {
    expect(sheetBox(view({ width: 1280, height: 800, landscape: true }), false).layout).toBe("bottom");
    expect(sheetBox(view({ width: 375, height: 350, layoutHeight: 667 }), false).layout).toBe("bottom");
  });
});
