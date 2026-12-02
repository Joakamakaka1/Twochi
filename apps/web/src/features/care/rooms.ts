import type { CareAction } from "../../shared";
import { opensTray } from "./tray";

// Rooms are interface only: the API knows care actions, not where they happen.
export type Room = "kitchen" | "bathroom" | "bedroom" | "living_room";

export interface RoomCare {
  room: Room;
  actions: readonly CareAction[];
}

/** Casa's four rooms, in order, with the care each one offers; petting is in all. */
export const ROOMS: readonly RoomCare[] = [
  { room: "kitchen", actions: ["feed", "pet"] },
  { room: "bathroom", actions: ["bathe", "pet"] },
  { room: "bedroom", actions: ["sleep", "wake", "pet"] },
  { room: "living_room", actions: ["play", "pet"] },
];

/**
 * The care a room offers to a pet that is `asleep` or not: the bedroom shows the one of
 * «Dormir» and «Despertar» that makes sense, and while the pet sleeps feeding and playing
 * give way to «Despertar», so no tray opens for a pet that cannot answer it. Every room
 * keeps two buttons, so the care row has the same height whatever the pet does.
 */
export function roomActions(room: Room, asleep: boolean): readonly CareAction[] {
  const actions = ROOMS.find((each) => each.room === room)?.actions ?? [];
  const offered = actions.filter((action) => (asleep ? action !== "sleep" : action !== "wake"));
  const shown = asleep ? offered.map((action) => (opensTray(action) ? "wake" : action)) : offered;
  return [...new Set(shown)];
}

/**
 * The room Casa opens in: the one it was `kept` in, else (nobody has been there yet) where the
 * sleeper is, or the kitchen. A pet asleep can be woken from any room, so it does not move Casa.
 */
export function openingRoom(asleep: boolean, kept: Room | null = null): Room {
  return kept ?? (asleep ? "bedroom" : "kitchen");
}

/** The room a stored or typed-in value names, or none: a value that comes from outside is checked. */
export function asRoom(value: unknown): Room | null {
  return ROOMS.find((each) => each.room === value)?.room ?? null;
}
