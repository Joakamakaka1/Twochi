import { useEffect, useRef } from "react";

import { failureText, texts } from "../../shared";
import { DevSignInForm } from "./DevSignInForm";
import styles from "./SignInScreen.module.css";
import { useAuth, useGoogleSignIn } from "./useAuth";

export function SignInScreen({ sessionExpired }: { sessionExpired: boolean }) {
  const auth = useAuth();
  const google = useGoogleSignIn();
  const notice = useRef<HTMLParagraphElement>(null);
  const failure = google.isError ? failureText(google.error) : null;

  // A live region announces what is put in it after it exists: a notice that is in the
  // page from the first paint is often not read. So the region is there empty and the
  // text goes in right after mount.
  useEffect(() => {
    const region = notice.current;
    if (region === null) return;
    region.textContent = sessionExpired ? texts.auth.sessionExpired : "";
    region.toggleAttribute("data-shown", sessionExpired);
  }, [sessionExpired]);

  return (
    <main className={styles.screen}>
      <div className={styles.hero}>
        <h1 className={styles.wordmark}>{texts.appName}</h1>
        <p className={styles.tagline}>{texts.auth.tagline}</p>
      </div>
      <div className={styles.actions}>
        <p ref={notice} role="status" className={styles.notice} />
        <button
          type="button"
          className={styles.google}
          disabled={google.isPending}
          onClick={() => {
            google.mutate();
          }}
        >
          {texts.auth.signInWithGoogle}
        </button>
        {failure !== null && <p role="alert">{failure}</p>}
        {import.meta.env.DEV && auth.signInWithPassword !== undefined && (
          <DevSignInForm signIn={auth.signInWithPassword} />
        )}
      </div>
    </main>
  );
}
