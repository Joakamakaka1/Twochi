import { createContext, use, useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";

import styles from "./Notice.module.css";

// How long a notice stays on the screen, for whoever does not hear it.
const NOTICE_MS = 6000;

type Say = (text: string | null) => void;

// Without a provider (a feature drawn on its own) there is nobody to say it to.
const SayContext = createContext<Say>(() => undefined);

/**
 * What the app says once a change is stored («Guardado: …», «Compartido con tu pareja.»): one
 * line in one place, whichever screen said it, so the Ficha, Gustos and Recuerdos tell it the
 * same way. It floats under the name on top, so it takes no room and pushes nothing, and
 * its region is in the page from the first paint, empty, because a live region announces what
 * is put into one that was already there. It clears by itself after a few seconds.
 */
export function NoticeProvider({ children }: { children: ReactNode }) {
  const [text, setText] = useState("");
  const say = useCallback<Say>((next) => {
    setText(next ?? "");
  }, []);
  useEffect(() => {
    if (text === "") return;
    const timer = setTimeout(() => {
      setText("");
    }, NOTICE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [text]);
  return (
    <SayContext value={say}>
      {children}
      <p role="status" className={styles.notice}>
        {text}
      </p>
    </SayContext>
  );
}

/**
 * Says a notice, or clears the one on screen with `null`: a new write clears what the last
 * one said, so a repeated notice is announced again once it is stored.
 */
export function useNotice(): Say {
  return use(SayContext);
}
