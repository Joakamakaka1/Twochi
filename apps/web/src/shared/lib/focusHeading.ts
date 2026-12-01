/**
 * Gives the focus to the top heading of `main`: what a screen shows first, and where focus
 * goes when the content changes under the person (a new screen, or the content arriving
 * after «Reintentar»). Content still loading has no heading yet: wait for it, until the person
 * does something else. Returns what stops the wait.
 */
export function focusHeading(main: HTMLElement): () => void {
  const focus = () => {
    const heading = main.querySelector("h1");
    if (heading === null) return false;
    heading.tabIndex = -1;
    heading.focus({ preventScroll: true });
    return true;
  };
  if (focus()) return () => undefined;
  const watching = new MutationObserver(() => {
    if (focus()) stop();
  });
  const stop = () => {
    watching.disconnect();
    document.removeEventListener("keydown", stop);
    document.removeEventListener("pointerdown", stop);
  };
  watching.observe(main, { childList: true, subtree: true });
  document.addEventListener("keydown", stop);
  document.addEventListener("pointerdown", stop);
  return stop;
}
