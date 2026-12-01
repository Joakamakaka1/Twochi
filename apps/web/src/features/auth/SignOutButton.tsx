import { useEffect, useId, useRef, useState } from "react";

import { texts } from "../../shared";
import styles from "./SignOutButton.module.css";
import { useSignOut } from "./useAuth";

// One tap too many would mean signing in again with the authenticator's code, so leaving
// asks first. Focus goes to «Cancelar» (the safe answer) and, once answered, back to the button.
export function SignOutButton() {
  const signOut = useSignOut();
  const [asking, setAsking] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const asked = useRef(false);
  const questionId = useId();

  useEffect(() => {
    if (asking) {
      asked.current = true;
      cancel.current?.focus();
    } else if (asked.current) {
      opener.current?.focus();
    }
  }, [asking]);

  return (
    <div className={styles.signOut}>
      {asking ? (
        <div role="group" aria-labelledby={questionId} className={styles.ask}>
          <p id={questionId} className={styles.question}>
            {texts.auth.signOutAsk}
          </p>
          <p className={styles.warning}>{texts.auth.signOutWarning}</p>
          <div className={styles.answers}>
            <button
              type="button"
              className={styles.confirm}
              disabled={signOut.isPending}
              onClick={() => {
                signOut.mutate();
              }}
            >
              {texts.auth.signOutConfirm}
            </button>
            <button
              ref={cancel}
              type="button"
              className={styles.button}
              onClick={() => {
                setAsking(false);
              }}
            >
              {texts.auth.signOutCancel}
            </button>
          </div>
        </div>
      ) : (
        <button
          ref={opener}
          type="button"
          className={styles.button}
          onClick={() => {
            setAsking(true);
          }}
        >
          {texts.auth.signOut}
        </button>
      )}
      {signOut.isError && <p role="alert">{texts.failure}</p>}
    </div>
  );
}
