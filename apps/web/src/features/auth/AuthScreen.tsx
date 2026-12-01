import { useEffect, useRef } from "react";
import type { ReactNode } from "react";

import styles from "./AuthScreen.module.css";
import { SignOutButton } from "./SignOutButton";

interface AuthScreenProps {
  title?: string;
  // Every step after signing in offers a way out.
  signOut?: boolean;
  // Focus starts on the title: a screen that explains steps is read from its start, and
  // no keyboard opens over them.
  focusTitle?: boolean;
  children: ReactNode;
}

// The frame every step before Casa shares: one card in a phone-wide column.
export function AuthScreen({ title, signOut = false, focusTitle = false, children }: AuthScreenProps) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (focusTitle) heading.current?.focus({ preventScroll: true });
  }, [focusTitle]);
  return (
    <main className={styles.screen}>
      <div className={styles.card}>
        {title !== undefined && (
          <h1 ref={heading} tabIndex={focusTitle ? -1 : undefined} className={styles.title}>
            {title}
          </h1>
        )}
        {children}
      </div>
      {signOut && <SignOutButton />}
    </main>
  );
}
