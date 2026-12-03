import { useEffect, useState, useSyncExternalStore } from "react";
import type { RefObject } from "react";

import { isLaidOut } from "./history";

import { coversPet, sheetBox } from "./sheetBox";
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

/**
 * What the sheet's `content` holds besides its `list`: all of it but the list, though it overflows
 * the sheet (the list shrinks to nothing first). It is measured when the content or the list change
 * size and when what they hold changes (buttons come, a notice goes), null until it is open.
 */
function useFixedHeight(content: RefObject<HTMLElement | null>, list: RefObject<HTMLElement | null>): number | null {
  const [fixed, setFixed] = useState<number | null>(null);
  useEffect(() => {
    const area = content.current;
    const lines = list.current;
    if (area === null || lines === null) return;
    const measure = () => {
      // The content is as high as the dialog once open; the list may be squeezed to nothing.
      if (!isLaidOut(area)) return;
      const rest = area.scrollHeight - lines.clientHeight;
      setFixed((now) => (now === rest ? now : rest));
    };
    const resized = new ResizeObserver(measure);
    resized.observe(area);
    resized.observe(lines);
    const changed = new MutationObserver(measure);
    changed.observe(area, { childList: true, subtree: true, characterData: true });
    return () => {
      resized.disconnect();
      changed.disconnect();
    };
  }, [content, list]);
  return fixed;
}

/**
 * The chat sheet's height and place for the screen as it is now, above the keyboard, and
 * whether it covers Casa's pet. It is never lower than its content needs (`content` and its
 * `list`, to measure it).
 */
export function useSheetBox(
  tall: boolean,
  content: RefObject<HTMLElement | null>,
  list: RefObject<HTMLElement | null>,
): SheetBox & { coversPet: boolean } {
  const view = useSyncExternalStore(subscribe, snapshot);
  const fixed = useFixedHeight(content, list);
  const box = sheetBox(view, tall, fixed);
  return { ...box, coversPet: coversPet(view, box) };
}
