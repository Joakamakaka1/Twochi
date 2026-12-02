import type { MouseEvent } from "react";

import { pathFor, SCREENS, texts } from "../shared";
import type { Screen } from "../shared";
import styles from "./BottomBar.module.css";

// Decoration beside each name, the seam where SVG art replaces them.
const ICONS: Readonly<Record<Screen, string>> = { home: "🏠", persona: "📝", memories: "💭" };

/** The bar at the bottom: one tab per screen, the open one marked for everyone. */
export function BottomBar({ screen, go }: { screen: Screen; go: (to: Screen) => void }) {
  // A tab is a link, so «abrir en otra pestaña» works; a plain tap stays in the app.
  const open = (to: Screen) => (event: MouseEvent<HTMLAnchorElement>) => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    go(to);
  };

  return (
    <nav className={styles.bar} aria-label={texts.nav.label}>
      <ul className={styles.tabs}>
        {SCREENS.map((each) => (
          <li key={each} className={styles.item}>
            <a
              href={pathFor(each)}
              className={styles.tab}
              aria-current={each === screen ? "page" : undefined}
              onClick={open(each)}
            >
              <span className={styles.icon} aria-hidden="true">
                {ICONS[each]}
              </span>
              {texts.nav.screens[each]}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}
