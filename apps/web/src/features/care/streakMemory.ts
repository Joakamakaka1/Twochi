import type { StreakSaying } from "./bubble";

/** Where the memory is kept: the browser's `localStorage`, or anything that gets and sets text. */
type Place = Pick<Storage, "getItem" | "setItem">;

type Kind = StreakSaying["kind"];

/**
 * What the pet has already said of the streak, so a moment of it is said once a day however
 * often Casa mounts again (coming back from the Ficha or reloading the page): it outlives
 * the hook's state. `kind` is the moment and `now` the clock in milliseconds, whose local
 * day is the day it is remembered for.
 */
export interface StreakMemory {
  has: (kind: Kind, now: number) => boolean;
  add: (kind: Kind, now: number) => void;
}

interface Day {
  day: string;
  kinds: string[];
}

// The device's local day, as the day parts and the rest of the bubble read the time.
function localDay(now: number): string {
  const date = new Date(now);
  return `${String(date.getFullYear())}-${String(date.getMonth() + 1)}-${String(date.getDate())}`;
}

function isDay(value: unknown): value is Day {
  if (typeof value !== "object" || value === null) return false;
  const { day, kinds } = value as Partial<Record<keyof Day, unknown>>;
  return typeof day === "string" && Array.isArray(kinds) && kinds.every((kind) => typeof kind === "string");
}

/** The browser's `localStorage`, or null where there is none or it is not allowed (private windows). */
export function browserPlace(): Place | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

/**
 * The memory of one pet over `place`. With no place, or one that fails, it remembers
 * nothing: the pet says each moment as often as Casa mounts, as it would without it.
 */
export function streakMemory(petId: string, place: Place | null = browserPlace()): StreakMemory {
  const key = `twochi.streak-said.${petId}`;
  // What is kept for `now`'s day: nothing from another day, nor what cannot be read.
  const read = (now: number): Day => {
    const day = localDay(now);
    try {
      const raw = place?.getItem(key) ?? null;
      const kept: unknown = raw === null ? null : JSON.parse(raw);
      if (isDay(kept) && kept.day === day) return kept;
    } catch {
      // Unreadable or blocked: as if nothing was kept.
    }
    return { day, kinds: [] };
  };
  return {
    has: (kind, now) => read(now).kinds.includes(kind),
    add: (kind, now) => {
      const kept = read(now);
      if (kept.kinds.includes(kind)) return;
      try {
        place?.setItem(key, JSON.stringify({ day: kept.day, kinds: [...kept.kinds, kind] }));
      } catch {
        // Full or blocked: it is said again if Casa mounts again.
      }
    },
  };
}
