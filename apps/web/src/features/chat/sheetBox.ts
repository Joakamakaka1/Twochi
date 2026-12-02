/** What the chat sheet needs to know of the screen, in CSS pixels. */
export interface VisibleViewport {
  width: number;
  /** The part of the screen the person sees: the keyboard is not in it. */
  height: number;
  /** The layout viewport's height: what a fixed element at the bottom is measured against. */
  layoutHeight: number;
  /** How far the page was panned down inside the layout viewport, as iOS does for a focused field. */
  offsetTop: number;
  /** The phone is held on its side: fixed by the device, so the keyboard does not flip it. */
  landscape: boolean;
}

export interface SheetBox {
  /** A sheet rising from the bottom, or a column at the right of a screen too short for one. */
  layout: "bottom" | "side";
  height: number;
  /** How far above the layout viewport's bottom edge the sheet sits: the keyboard's height. */
  bottom: number;
}

/** At rest the sheet leaves Casa's pet, its face at least, in sight above it. */
const REST_SHARE = 0.4;
/** Enlarged, to read more or to write a note: it takes most of it, the pet can wait. */
const TALL_SHARE = 0.8;
/** Below this the heading, a few lines and the form do not fit: a 320x568 phone gets exactly this. */
const MIN_HEIGHT = 288;
/** The few lines of the history that the sheet always leaves in sight: its answer, readable. */
const LIST_HEIGHT = 103;
/** A screen shorter than this, on its side, has no room for a sheet above the pet. */
const SHORT_HEIGHT = 500;

/**
 * How much of the bottom of the layout viewport the keyboard covers. Browsers that
 * resize the layout for the keyboard (`interactive-widget=resizes-content`) cover none;
 * the others only shrink the visual viewport.
 */
export function keyboardInset(view: Pick<VisibleViewport, "layoutHeight" | "height" | "offsetTop">): number {
  return Math.max(0, Math.round(view.layoutHeight - view.height - view.offsetTop));
}

/**
 * How far from the top of Casa's screen the pet's head starts, at least: under the header and
 * the need rings, which take about this much on a 320 px phone and more on a bigger one.
 */
const PET_TOP = 330;

/**
 * Whether the sheet rises past the pet's head, so the pet's reaction to what is said or tapped
 * cannot be seen over it: a 320x568 phone's lowest sheet does, a 375x667 phone's does not.
 * The sheet then shows that reaction itself.
 */
export function coversPet(view: Pick<VisibleViewport, "layoutHeight">, box: SheetBox): boolean {
  return box.layout === "bottom" && view.layoutHeight - box.bottom - box.height < PET_TOP;
}

/**
 * The sheet's height and place for the screen as it is now: at rest or enlarged (by the
 * person, or for a note), never lower than its content needs nor taller than what is visible, and above
 * the keyboard. `fixed` is what the sheet takes besides its list (its heading, its form, and the
 * buttons or notices an answer brings), once measured: the list keeps its few lines whatever the rest takes.
 */
export function sheetBox(view: VisibleViewport, tall: boolean, fixed: number | null = null): SheetBox {
  const bottom = keyboardInset(view);
  if (view.landscape && view.height < SHORT_HEIGHT) return { layout: "side", height: view.height, bottom };
  const wanted = Math.round(view.height * (tall ? TALL_SHARE : REST_SHARE));
  const needed = Math.max(MIN_HEIGHT, (fixed ?? 0) + LIST_HEIGHT);
  return { layout: "bottom", height: Math.min(Math.max(wanted, needed), view.height), bottom };
}
