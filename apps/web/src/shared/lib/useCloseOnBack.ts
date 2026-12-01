import { useEffect, useRef } from "react";

import { holdsSheet, nextSheetLevel, stateFor } from "./navigation";

/**
 * For a sheet while it is open: «atrás» closes it instead of leaving the screen. It takes
 * one history entry on opening and gives it back on closing, however the sheet closes
 * (its own button, Escape, or back). `onClose` is what the sheet does to go away.
 */
export function useCloseOnBack(onClose: () => void): void {
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  // The entry this sheet took; StrictMode runs the effect twice and the sheet is one.
  const entry = useRef<{ level: number; mounted: boolean } | null>(null);

  useEffect(() => {
    entry.current ??= { level: nextSheetLevel(history.state), mounted: true };
    const taken = entry.current;
    taken.mounted = true;
    if (!holdsSheet(history.state, taken.level)) history.pushState(stateFor(taken.level), "");

    const popped = () => {
      if (!holdsSheet(history.state, taken.level)) close.current();
    };
    window.addEventListener("popstate", popped);
    return () => {
      window.removeEventListener("popstate", popped);
      taken.mounted = false;
      // After StrictMode's remount this is a no-op. A sheet that closed by itself still
      // has its entry: back removes it. One closed by back has already left it.
      queueMicrotask(() => {
        if (!taken.mounted && holdsSheet(history.state, taken.level)) history.back();
      });
    };
  }, []);
}
