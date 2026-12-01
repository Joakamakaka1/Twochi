import { useCallback, useEffect, useRef, useState } from "react";
import type { RefObject } from "react";

import { landing, moveTo, pathFor, screenAt, stateFor, texts, titleFor } from "../shared";
import type { HistoryStep, Screen } from "../shared";

function apply(step: HistoryStep): void {
  const path = pathFor(step.screen);
  if (step.op === "push") history.pushState(stateFor(0), "", path);
  else history.replaceState(stateFor(0), "", path);
}

// The top heading of the screen, which takes the focus when the screen changes. A screen
// that is still loading has none yet: wait for it, until the person does something else.
function focusHeading(main: HTMLElement): () => void {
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

/**
 * Which screen is open, kept in the browser's history: each screen is an entry, «atrás»
 * from a screen goes back to Casa, and a reload stays where it was. The tab's title
 * follows the screen and, when it changes, focus goes to its heading inside `main`.
 */
export function useNavigation(main: RefObject<HTMLElement | null>): { screen: Screen; go: (to: Screen) => void } {
  const [screen, setScreen] = useState<Screen>(() => screenAt(window.location.pathname));

  useEffect(() => {
    for (const step of landing(window.location.pathname, history.state)) apply(step);
    const follow = () => {
      setScreen(screenAt(window.location.pathname));
    };
    window.addEventListener("popstate", follow);
    return () => {
      window.removeEventListener("popstate", follow);
    };
  }, []);

  // The screens before Casa (signing in) have the app's own name.
  useEffect(() => {
    document.title = titleFor(screen);
    return () => {
      document.title = texts.appName;
    };
  }, [screen]);

  const shown = useRef(screen);
  useEffect(() => {
    if (shown.current === screen) return;
    shown.current = screen;
    return main.current === null ? undefined : focusHeading(main.current);
  }, [screen, main]);

  const go = useCallback(
    (to: Screen) => {
      const move = moveTo(screen, to);
      if (move.op === "back") history.back();
      else if (move.op !== "none") {
        apply(move);
        setScreen(to);
      }
    },
    [screen],
  );

  return { screen, go };
}
