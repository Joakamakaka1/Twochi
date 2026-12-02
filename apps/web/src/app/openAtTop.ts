/**
 * Takes the page back to its top when a screen opens. The page is one document: what scrolled
 * the screen before (the sign-in steps with the keyboard open, or the Ficha) carries over to
 * the next one when this is tall enough to keep it, and its heading would sit above the
 * pinned bar. A page already at its top is left alone.
 */
export function openAtTop(page: Pick<Window, "scrollY" | "scrollTo">): void {
  if (page.scrollY !== 0) page.scrollTo(0, 0);
}
