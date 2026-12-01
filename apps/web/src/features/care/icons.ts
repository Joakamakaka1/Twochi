import type { CareAction, Need } from "../../shared";
import type { Room } from "./rooms";

// Casa's icons, next to the texts they go with: emoji today, and the seam where SVG art
// replaces them. They are decoration: every one sits beside its name.

export const NEED_ICONS: Readonly<Record<Need, string>> = {
  hunger: "🍗",
  energy: "⚡",
  hygiene: "🧼",
  fun: "🎈",
  affection: "💗",
};

export const ROOM_ICONS: Readonly<Record<Room, string>> = {
  kitchen: "🍽️",
  bathroom: "🛁",
  bedroom: "🛏️",
  living_room: "🛋️",
};

export const ACTION_ICONS: Readonly<Record<CareAction, string>> = {
  feed: "🥄",
  play: "🎲",
  pet: "✋",
  bathe: "🧽",
  sleep: "🌙",
  wake: "☀️",
};

// The pet's state, beside its mood: said in words too, to a screen reader and on a wide screen.
export const AWAKE_ICON = "☀️";
export const ASLEEP_ICON = "🌙";

// The way into the chat.
export const TALK_ICON = "💬";

// Next to the sick pet; its mood is already said in words.
export const SICK_ICON = "🤒";

// The confetti of a pet that healed.
export const CELEBRATION_ICONS: readonly string[] = ["🎉", "✨", "💖", "⭐", "🎊", "✨"];

// The couple's streak badge: lit once they have one, a seedling to invite them to start.
export const STREAK_ICON = "🔥";
export const STREAK_START_ICON = "🌱";
