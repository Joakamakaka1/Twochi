import { useCallback, useEffect, useRef, useState } from "react";
import type { RefObject } from "react";

import { landing, moveTo, pathFor, screenAt, stateFor, texts, titleFor } from "../shared";
import type { HistoryStep, Screen } from "../shared";

function applyStep(step: HistoryStep): void {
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
  // A «back» to Casa that the browser has not carried out yet: a second tap must not go back again.
  const leaving = useRef(false);
  const mounted = useRef(true);
  const landed = useRef(false);

  useEffect(() => {
    mounted.current = true;
    // Once per visit: StrictMode runs this twice, and a «back» would go twice.
    if (!landed.current) {
      landed.current = true;
      for (const step of landing(window.location.pathname, history.state)) {
        if (step.op === "back") history.back();
        else applyStep(step);
      }
    }
    const follow = () => {
      leaving.current = false;
      setScreen(screenAt(window.location.pathname));
    };
    window.addEventListener("popstate", follow);
    return () => {
      window.removeEventListener("popstate", follow);
      mounted.current = false;
      // The app went away (signing out, in practice): whoever signs in next starts in Casa,
      // not where this person was. StrictMode mounts again at once, and then nothing changes.
      queueMicrotask(() => {
        if (!mounted.current) history.replaceState(stateFor(0), "", pathFor("home"));
      });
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
      if (move.op === "back") {
        if (leaving.current) return;
        leaving.current = true;
        history.back();
      } else if (move.op !== "none") {
        applyStep(move);
        setScreen(to);
      }
    },
    [screen],
  );

  return { screen, go };
}
