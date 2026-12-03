import { useEffect, useId, useRef, useState } from "react";
import type { KeyboardEvent } from "react";

import styles from "./ConfirmAction.module.css";

interface ConfirmActionProps {
  // The button that asks, in the place where the question will be: what it says, what a screen
  // reader reads (with the name of the thing in it) and, optionally, an id to send the focus to.
  label: string;
  name: string;
  id?: string;
  triggerClassName?: string;
  // The question and, under it, what it means, if that is not obvious.
  question: string;
  hint?: string;
  // The safe answer, first and with the focus, and the one that goes ahead, «Sí, …».
  keep: string;
  confirm: string;
  // The change is in flight, or another one is: taps are ignored.
  busy: boolean;
  // This very change is the one in flight (it is `busy` unless the caller says another one is).
  sending?: boolean;
  onConfirm: () => void;
  // A place for the question of its own, such as a card.
  className?: string;
}

/**
 * The one way to ask before something that cannot be undone (borrar un rasgo, olvidar un recuerdo,
 * cerrar sesión): the button turns into the question, then the safe answer first, which takes the
 * focus, and «Sí, …» after it. The safe answer, or Escape, gives the focus back to the button.
 * Once the change is stored the caller moves the focus on, as the thing may be gone; on a
 * refusal the question stays, with the failure shown by the caller.
 */
export function ConfirmAction({
  label,
  name,
  id,
  triggerClassName,
  question,
  hint,
  keep,
  confirm,
  busy,
  sending = busy,
  onConfirm,
  className,
}: ConfirmActionProps) {
  const [asking, setAsking] = useState(false);
  const questionId = useId();
  const hintId = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const keepButton = useRef<HTMLButtonElement>(null);
  // Where the focus goes once the question opens or closes; only a tap sets it.
  const focusNext = useRef<"keep" | "trigger" | null>(null);
  useEffect(() => {
    const target = focusNext.current === "keep" ? keepButton : focusNext.current === "trigger" ? trigger : null;
    focusNext.current = null;
    target?.current?.focus();
  }, [asking]);

  const close = () => {
    if (busy) return;
    focusNext.current = "trigger";
    setAsking(false);
  };

  if (!asking) {
    return (
      <button
        ref={trigger}
        type="button"
        id={id}
        className={triggerClassName}
        aria-label={name}
        // Held while another change is in flight, not disabled: it may have the focus.
        aria-disabled={busy || undefined}
        onClick={() => {
          if (busy) return;
          focusNext.current = "keep";
          setAsking(true);
        }}
      >
        {label}
      </button>
    );
  }
  return (
    <div
      role="group"
      aria-labelledby={questionId}
      aria-describedby={hint === undefined ? undefined : hintId}
      className={[styles.ask, className].filter((name) => typeof name === "string").join(" ")}
      onKeyDown={(event: KeyboardEvent) => {
        if (event.key === "Escape") {
          event.preventDefault();
          close();
        }
      }}
    >
      <p id={questionId} className={styles.question}>
        {question}
      </p>
      {hint !== undefined && (
        <p id={hintId} className={styles.hint}>
          {hint}
        </p>
      )}
      <div className={styles.answers}>
        <button ref={keepButton} type="button" className={styles.keep} aria-disabled={busy || undefined} onClick={close}>
          {keep}
        </button>
        <button
          type="button"
          className={styles.confirm}
          // Not `disabled`: a disabled button with the focus drops it to the page, and a
          // refusal would leave it there. Taps are ignored while the API has not answered.
          aria-disabled={busy || undefined}
          aria-busy={sending || undefined}
          onClick={() => {
            if (!busy) onConfirm();
          }}
        >
          {confirm}
        </button>
      </div>
    </div>
  );
}
