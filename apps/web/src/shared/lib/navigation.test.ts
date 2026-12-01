import { describe, expect, it } from "vitest";

import {
  holdsSheet,
  landing,
  moveTo,
  nextSheetLevel,
  pathFor,
  screenAt,
  SCREENS,
  stateFor,
  titleFor,
} from "./navigation";

describe("screenAt", () => {
  it("reads the screen from the address", () => {
    expect(screenAt("/")).toBe("home");
    expect(screenAt("/ficha")).toBe("persona");
  });

  it("tolerates a trailing slash", () => {
    expect(screenAt("/ficha/")).toBe("persona");
  });

  it("falls back to Casa for an address that is no screen", () => {
    expect(screenAt("/no-existe")).toBe("home");
    expect(screenAt("/ficha/otra")).toBe("home");
  });
});

describe("pathFor", () => {
  it("gives each screen its own address", () => {
    expect(pathFor("home")).toBe("/");
    expect(pathFor("persona")).toBe("/ficha");
  });

  it("is read back by screenAt for every screen", () => {
    for (const screen of SCREENS) expect(screenAt(pathFor(screen))).toBe(screen);
  });
});

describe("titleFor", () => {
  it("names each screen in the tab", () => {
    expect(titleFor("home")).toBe("Casa · Twochi");
    expect(titleFor("persona")).toBe("Ficha · Twochi");
  });
});

describe("landing", () => {
  it("marks the first entry as the app's own when the app opens in Casa", () => {
    expect(landing("/", null)).toEqual([{ op: "replace", screen: "home" }]);
  });

  it("puts Casa under a screen opened directly, so back from it lands in Casa", () => {
    expect(landing("/ficha", null)).toEqual([
      { op: "replace", screen: "home" },
      { op: "push", screen: "persona" },
    ]);
  });

  it("leaves the history alone on a reload of a screen the app already stacked", () => {
    expect(landing("/ficha", stateFor(0))).toEqual([]);
    expect(landing("/", stateFor(0))).toEqual([]);
  });

  it("takes a foreign entry for a new visit", () => {
    expect(landing("/ficha", { somethingElse: true })).toEqual([
      { op: "replace", screen: "home" },
      { op: "push", screen: "persona" },
    ]);
  });

  it("drops the sheet a reload closed, so the next back still leaves the screen", () => {
    expect(landing("/ficha", stateFor(1))).toEqual([{ op: "replace", screen: "persona" }]);
  });
});

describe("moveTo", () => {
  it("does nothing on the screen that is already open", () => {
    expect(moveTo("home", "home")).toEqual({ op: "none" });
    expect(moveTo("persona", "persona")).toEqual({ op: "none" });
  });

  it("stacks a screen on top of Casa", () => {
    expect(moveTo("home", "persona")).toEqual({ op: "push", screen: "persona" });
  });

  it("goes back to the Casa entry beneath instead of stacking another one", () => {
    expect(moveTo("persona", "home")).toEqual({ op: "back" });
  });
});

describe("sheets", () => {
  it("opens each sheet one entry above the last", () => {
    expect(nextSheetLevel(null)).toBe(1);
    expect(nextSheetLevel(stateFor(0))).toBe(1);
    expect(nextSheetLevel(stateFor(1))).toBe(2);
    expect(nextSheetLevel({ somethingElse: true })).toBe(1);
  });

  it("stays open while its own entry, or one above it, is where the browser stands", () => {
    expect(holdsSheet(stateFor(1), 1)).toBe(true);
    expect(holdsSheet(stateFor(2), 1)).toBe(true);
    expect(holdsSheet(stateFor(2), 2)).toBe(true);
  });

  it("is let go once back lands under its entry", () => {
    expect(holdsSheet(stateFor(0), 1)).toBe(false);
    expect(holdsSheet(null, 1)).toBe(false);
    expect(holdsSheet(stateFor(1), 2)).toBe(false);
  });
});
