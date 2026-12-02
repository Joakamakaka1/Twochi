import { texts } from "../ui/texts";

// Which screen is open, how the browser's history follows it, and when a sheet over it
// gives way to «atrás». Pure rules: the page's own wiring (pushState, popstate) is in app.

/**
 * The screens, in the order the bottom bar lists them. A new screen adds a line here and in
 * PATHS, the bar's icons (app), texts.nav and the screen switch in app.
 */
export const SCREENS = ["home", "persona", "memories"] as const;
export type Screen = (typeof SCREENS)[number];

const PATHS: Readonly<Record<Screen, string>> = { home: "/", persona: "/ficha", memories: "/recuerdos" };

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
 * The history. Every entry the app makes carries `sheets`: how many sheets are open over
 * its screen. A sheet that asks for it (useCloseOnBack) takes one more entry, so «atrás»
 * lands on the entry under it and that is how the sheet knows to close. Below any screen but Casa
 * sits Casa's own entry, so «atrás» from a screen never leaves the app.
 */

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

export interface HistoryStep {
  op: "push" | "replace";
  screen: Screen;
}

/**
 * What to do with the history when the app opens, given the address and what the browser
 * kept in the entry. A reload keeps the entry (and the stack under it); a visit that
 * starts on a screen gets Casa's entry underneath; a sheet does not survive a reload.
 * `back` is the one step that goes to the entry under it.
 */
export function landing(pathname: string, state: unknown): (HistoryStep | { op: "back" })[] {
  const screen = screenAt(pathname);
  const sheets = sheetsIn(state);
  if (sheets === null) {
    const stacked: HistoryStep[] = [{ op: "replace", screen: "home" }];
    return screen === "home" ? stacked : [...stacked, { op: "push", screen }];
  }
  // The entry under a sheet is the same screen: back to it, so the next back leaves the screen.
  return sheets > 0 ? [{ op: "back" }] : [];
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
