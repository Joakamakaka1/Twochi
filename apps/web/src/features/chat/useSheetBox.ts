import { useSyncExternalStore } from "react";

import { sheetBox } from "./sheetBox";
import type { SheetBox, VisibleViewport } from "./sheetBox";

function read(): VisibleViewport {
  const visual = window.visualViewport;
  const width = visual?.width ?? window.innerWidth;
  // iOS Safari before 16.4 has no screen.orientation.
  const orientation = window.screen.orientation as ScreenOrientation | undefined;
  const layoutHeight = document.documentElement.clientHeight;
  return {
    width,
    height: visual?.height ?? window.innerHeight,
    // The layout viewport, which pinching to zoom does not shrink as it does innerHeight on iOS.
    layoutHeight,
    offsetTop: visual?.offsetTop ?? 0,
    // The device's own orientation, so a keyboard that shrinks a portrait phone's window
    // below its width does not turn it on its side.
    landscape: (orientation?.type.startsWith("landscape") ?? true) && width > layoutHeight,
  };
}

// A snapshot that is the same object until the screen changes, as useSyncExternalStore needs.
let last: VisibleViewport | null = null;
function snapshot(): VisibleViewport {
  const next = read();
  if (last !== null && (Object.keys(next) as (keyof VisibleViewport)[]).every((key) => last?.[key] === next[key])) {
    return last;
  }
  last = next;
  return next;
}

function subscribe(onChange: () => void): () => void {
  // The visual viewport shrinks for the keyboard and moves when the page is panned to keep
  // the field in sight; the window's own resize covers browsers without one.
  const visual = window.visualViewport;
  visual?.addEventListener("resize", onChange);
  visual?.addEventListener("scroll", onChange);
  window.addEventListener("resize", onChange);
  return () => {
    visual?.removeEventListener("resize", onChange);
    visual?.removeEventListener("scroll", onChange);
    window.removeEventListener("resize", onChange);
  };
}

/** The chat sheet's height and place for the screen as it is now, above the keyboard. */
export function useSheetBox(tall: boolean): SheetBox {
  const view = useSyncExternalStore(subscribe, snapshot);
  return sheetBox(view, tall);
}
