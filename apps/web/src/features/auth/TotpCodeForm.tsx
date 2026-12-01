import { useEffect, useId, useRef, useState } from "react";

import { texts } from "../../shared";
import styles from "./TotpCodeForm.module.css";
import { CODE_LENGTH, normalizeCode } from "./totp";
import { useTotpCode } from "./useAuth";

export function TotpCodeForm({ factorId }: { factorId: string }) {
  const [input, setInput] = useState("");
  const code = useTotpCode(factorId);
  const field = useRef<HTMLInputElement>(null);
  const problemId = useId();
  const problem = code.problem === null ? null : texts.auth.codeProblems[code.problem];

  // The person came to type the code: the keyboard opens on it. Without scrolling, so on
  // the enrollment screen they still see the key and the QR first.
  useEffect(() => {
    field.current?.focus({ preventScroll: true });
  }, []);

  return (
    <form
      className={styles.form}
      onSubmit={(event) => {
        event.preventDefault();
        code.submit(input);
      }}
    >
      <label className={styles.field}>
        {texts.auth.code}
        <input
          ref={field}
          className={styles.code}
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={CODE_LENGTH}
          required
          aria-invalid={problem !== null}
          aria-describedby={problem === null ? undefined : problemId}
          value={input}
          onChange={(event) => {
            setInput(normalizeCode(event.target.value));
          }}
          // The length limit would cut «123 456» at its sixth character, space included. A
          // longer paste stays whole, so it is told malformed here instead of sent cut.
          onPaste={(event) => {
            const pasted = normalizeCode(event.clipboardData.getData("text"));
            if (pasted === "") return;
            event.preventDefault();
            setInput(pasted);
          }}
        />
      </label>
      <button type="submit" disabled={code.isPending}>
        {texts.auth.submitCode}
      </button>
      {problem !== null && (
        <p id={problemId} role="alert">
          {problem}
        </p>
      )}
      {code.failed && <p role="alert">{texts.failure}</p>}
    </form>
  );
}
