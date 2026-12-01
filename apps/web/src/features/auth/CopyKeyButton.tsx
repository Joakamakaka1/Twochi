import { texts } from "../../shared";
import styles from "./CopyKeyButton.module.css";
import { useCopy } from "./useCopy";

// «Copiar clave»: the secret to the clipboard for whoever enrols from the phone that holds
// the authenticator, where there is no second screen to scan the QR from. The status is
// always in the page, empty until a copy, because a live region announces what changes.
export function CopyKeyButton({ secret }: { secret: string }) {
  const { outcome, copy } = useCopy(secret);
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
