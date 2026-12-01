import { texts } from "../ui/texts";

// Which screen is open, how the browser's history follows it, and when a sheet over it
// gives way to «atrás». Pure rules: the page's own wiring (pushState, popstate) is in app.

/** The screens, in the order the bottom bar lists them. Recuerdos (TWO-76) is one more line here. */
export const SCREENS = ["home", "persona"] as const;
export type Screen = (typeof SCREENS)[number];

const PATHS: Readonly<Record<Screen, string>> = { home: "/", persona: "/ficha" };

export function pathFor(screen: Screen): string {
  return PATHS[screen];
}

/** The screen an address opens; one that is no screen opens Casa. */
export function screenAt(pathname: string): Screen {
  const path = pathname.length > 1 ? pathname.replace(/\/$/, "") : pathname;
  return SCREENS.find((screen) => PATHS[screen] === path) ?? "home";
}

export function titleFor(screen: Screen): string {
  return `${texts.nav.screens[screen]} · ${texts.appName}`;
}

/*
 * The history. Every entry the app makes carries `sheets`: how many sheets (the tray, the
 * chat) are open over its screen. A sheet takes one more entry, so «atrás» lands on the
 * entry under it and that is how the sheet knows to close. Below any screen but Casa
 * sits Casa's own entry, so «atrás» from a screen never leaves the app.
 */

/** What the app stores in an entry. */
export interface EntryState {
  readonly sheets: number;
}

export function stateFor(sheets: number): EntryState {
  return { sheets };
}

// A browser entry is the app's own when it carries a count of sheets.
function sheetsIn(state: unknown): number | null {
  if (typeof state !== "object" || state === null || !("sheets" in state)) return null;
  const { sheets } = state;
  return typeof sheets === "number" && Number.isInteger(sheets) && sheets >= 0 ? sheets : null;
}

/** One step on the browser's history. */
export interface HistoryStep {
  op: "push" | "replace";
  screen: Screen;
}

/**
 * What to do with the history when the app opens, given the address and what the browser
 * kept in the entry. A reload keeps the entry (and the stack under it); a visit that
 * starts on a screen gets Casa's entry underneath; a sheet does not survive a reload.
 */
export function landing(pathname: string, state: unknown): HistoryStep[] {
  const screen = screenAt(pathname);
  const sheets = sheetsIn(state);
  if (sheets === null) {
    const stacked: HistoryStep[] = [{ op: "replace", screen: "home" }];
    return screen === "home" ? stacked : [...stacked, { op: "push", screen }];
  }
  return sheets > 0 ? [{ op: "replace", screen }] : [];
}

/** What a tab does to the history: the screens sit on top of Casa, and Casa is the way back. */
export type Move = { op: "none" } | { op: "back" } | HistoryStep;

export function moveTo(from: Screen, to: Screen): Move {
  if (from === to) return { op: "none" };
  if (to === "home") return { op: "back" };
  // From Casa the screen goes on top; from another screen it takes that one's place.
  return { op: from === "home" ? "push" : "replace", screen: to };
}

/** The level of the sheet that opens now: one above whatever is open at the current entry. */
export function nextSheetLevel(state: unknown): number {
  return (sheetsIn(state) ?? 0) + 1;
}

/** Whether the sheet of this level is still open at the entry the browser stands on. */
export function holdsSheet(state: unknown, level: number): boolean {
  return (sheetsIn(state) ?? 0) >= level;
}
