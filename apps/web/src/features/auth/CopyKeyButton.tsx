import { useEffect, useRef, useState } from "react";

import { texts } from "../../shared";
import styles from "./CopyKeyButton.module.css";

const FEEDBACK_MS = 4000;

// «Copiar clave»: the secret to the clipboard for whoever enrols from the phone that holds
// the authenticator, where there is no second screen to scan the QR from. The status is
// always in the page, empty until a copy, because a live region announces what changes.
export function CopyKeyButton({ secret }: { secret: string }) {
  const [outcome, setOutcome] = useState<"copied" | "failed" | null>(null);
  const timer = useRef<number | undefined>(undefined);

  useEffect(
    () => () => {
      window.clearTimeout(timer.current);
    },
    [],
  );

  async function copy() {
    let result: "copied" | "failed" = "copied";
    try {
      // Missing outside secure contexts, and refused without permission.
      await navigator.clipboard.writeText(secret);
    } catch {
      result = "failed";
    }
    window.clearTimeout(timer.current);
    setOutcome(result);
    timer.current = window.setTimeout(() => {
      setOutcome(null);
    }, FEEDBACK_MS);
  }

  return (
    <div className={styles.copy}>
      <button
        type="button"
        className={styles.button}
        onClick={() => {
          void copy();
        }}
      >
        {texts.auth.enrollCopy}
      </button>
      <p role="status" className={styles.status} data-outcome={outcome ?? undefined}>
        {outcome === null ? "" : outcome === "copied" ? texts.auth.enrollCopied : texts.auth.enrollCopyFailed}
      </p>
    </div>
  );
}
