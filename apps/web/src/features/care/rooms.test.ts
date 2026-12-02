import { describe, expect, it } from "vitest";

import { asRoom, openingRoom, roomActions, ROOMS } from "./rooms";
import { opensTray } from "./tray";

describe("ROOMS", () => {
  it("are Cocina, Baño, Dormitorio and Salón, each with its own care", () => {
    expect(ROOMS.map(({ room, actions }) => [room, actions.filter((action) => action !== "pet")])).toEqual([
      ["kitchen", ["feed"]],
      ["bathroom", ["bathe"]],
      ["bedroom", ["sleep", "wake"]],
      ["living_room", ["play"]],
    ]);
  });

  it("let the carer pet the pet in every room", () => {
    for (const { actions } of ROOMS) expect(actions).toContain("pet");
  });
});

describe("roomActions", () => {
  it("offers the bedroom's «Dormir» to a pet that is awake, and not «Despertar»", () => {
    expect(roomActions("bedroom", false)).toEqual(["sleep", "pet"]);
  });

  it("offers the bedroom's «Despertar» to a pet that sleeps, and not «Dormir»", () => {
    expect(roomActions("bedroom", true)).toEqual(["wake", "pet"]);
  });

  it("leaves each other room as it is while the pet is awake", () => {
    expect(roomActions("kitchen", false)).toEqual(["feed", "pet"]);
    expect(roomActions("bathroom", false)).toEqual(["bathe", "pet"]);
    expect(roomActions("living_room", false)).toEqual(["play", "pet"]);
  });

  it("puts «Despertar» where feeding and playing were while the pet sleeps, so no tray opens", () => {
    for (const room of ["kitchen", "living_room"] as const) {
      const actions = roomActions(room, true);
      expect(actions).toEqual(["wake", "pet"]);
      expect(actions.some(opensTray)).toBe(false);
    }
  });

  it("keeps the bath while the pet sleeps: the engine answers it", () => {
    expect(roomActions("bathroom", true)).toEqual(["bathe", "pet"]);
  });

  it("gives every room two buttons in every state, so the care row has one height", () => {
    for (const { room } of ROOMS) {
      for (const asleep of [false, true]) expect(roomActions(room, asleep)).toHaveLength(2);
    }
  });
});

describe("openingRoom", () => {
  it("is the kitchen for a pet that is awake", () => {
    expect(openingRoom(false)).toBe("kitchen");
  });

  it("is the bedroom for a pet that sleeps: the first thing is to wake it", () => {
    expect(openingRoom(true)).toBe("bedroom");
  });

  it("is the room Casa was left in, whether the pet sleeps or not: the bedroom rule is for a first visit", () => {
    expect(openingRoom(false, "living_room")).toBe("living_room");
    expect(openingRoom(true, "living_room")).toBe("living_room");
    expect(openingRoom(true, null)).toBe("bedroom");
  });
});

describe("asRoom", () => {
  it("knows each of Casa's rooms by its name", () => {
    for (const { room } of ROOMS) expect(asRoom(room)).toBe(room);
  });

  it("knows nothing else: a stored value nobody can vouch for is no room", () => {
    for (const value of ["garage", "", "Kitchen", null, undefined, 3, {}]) expect(asRoom(value)).toBeNull();
  });
});
