import { useEffect, useId, useRef, useState } from "react";
import type { KeyboardEvent } from "react";

import { texts } from "../../shared";
import type { Turn } from "../../shared";
import { draftOf } from "./chat";
import styles from "./ChatSheet.module.css";
import { useChat } from "./useChat";

export interface ChatSheetProps {
  petId: string;
  petName: string;
  /** The button that opened the sheet: focus goes back to it when the sheet goes. */
  opener: HTMLElement | null;
  /** Each turn of the pet, to play its clip on Casa's scene. */
  onTurn: (turn: Turn) => void;
  onClose: () => void;
}

/**
 * The chat as a sheet over Casa, the tray's pattern: a modal `dialog` that keeps the
 * focus inside and gives it back to the button that opened it, however it closes. The
 * pet stays in sight above it.
 */
export function ChatSheet({ petId, petName, opener, onTurn, onClose }: ChatSheetProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const log = useRef<HTMLOListElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const titleId = useId();
  const fieldId = useId();
  const countId = useId();
  const [text, setText] = useState("");
  const chat = useChat(petId, onTurn);
  const max = chat.maxLength;
  const draft = max === null ? null : draftOf(text, max);
  const canSend = draft?.canSend === true && !chat.isPending;

  useEffect(() => {
    // StrictMode runs this twice: the second time the sheet is already open.
    const sheet = dialog.current;
    if (sheet !== null && !sheet.open) {
      sheet.showModal();
      // The sheet opens to write: showModal would focus its first button, Cerrar.
      field.current?.focus();
    }
    return () => {
      // Every way out ends here, as closing unmounts the sheet (onClose).
      if (opener?.isConnected === true) opener.focus({ preventScroll: true });
    };
  }, [opener]);

  // The newest line in sight, as in any chat.
  const lineCount = chat.lines.length;
  useEffect(() => {
    const list = log.current;
    if (list !== null && lineCount > 0) list.scrollTop = list.scrollHeight;
  }, [lineCount]);

  const close = () => {
    dialog.current?.close();
  };

  const send = () => {
    if (!canSend) return;
    chat.send(text, () => {
      setText("");
    });
  };

  // Enter sends; Shift+Enter is a new line.
  const keyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      send();
    }
  };

  return (
    <dialog
      ref={dialog}
      className={styles.sheet}
      aria-labelledby={titleId}
      onClose={onClose}
      onClick={(event) => {
        // The dialog itself is only hit outside its content: on the backdrop.
        if (event.target === event.currentTarget) close();
      }}
    >
      <div className={styles.content}>
        <span className={styles.grabber} aria-hidden="true" />
        <header className={styles.header}>
          <h2 id={titleId} className={styles.title}>
            {texts.chat.title(petName)}
          </h2>
          <button type="button" className={styles.close} onClick={close}>
            {texts.chat.close}
          </button>
        </header>

        <ol ref={log} className={styles.lines} role="log" aria-labelledby={titleId}>
          {chat.lines.length === 0 && (
            <li className={styles.empty}>{chat.loading ? texts.loading : texts.chat.empty(petName)}</li>
          )}
          {chat.lines.map((line) => (
            <li key={line.key} className={styles.line} data-from={line.from}>
              <span className={styles.who}>{line.from === "pet" ? petName : texts.chat.you}</span>
              <p className={styles.text}>{line.text}</p>
              {line.note !== null && <span className={styles.note}>{line.note}</span>}
            </li>
          ))}
        </ol>

        {chat.isPending && (
          <p className={styles.thinking} role="status">
            {texts.chat.thinking(petName)}
          </p>
        )}
        {chat.failure !== null && (
          <p className={styles.failure} role="alert">
            {chat.failure}
          </p>
        )}
        {chat.loadFailed && (
          <div className={styles.failure}>
            <p role="alert">{texts.failure}</p>
            <button type="button" className={styles.close} onClick={chat.reload}>
              {texts.retry}
            </button>
          </div>
        )}

        <form
          className={styles.compose}
          onSubmit={(event) => {
            event.preventDefault();
            send();
          }}
        >
          <label className={styles.label} htmlFor={fieldId}>
            {texts.chat.label}
          </label>
          <textarea
            id={fieldId}
            className={styles.field}
            value={text}
            rows={2}
            placeholder={texts.chat.placeholder(petName)}
            aria-describedby={countId}
            ref={field}
            aria-invalid={draft?.over === true || undefined}
            onChange={(event) => {
              setText(event.target.value);
            }}
            onKeyDown={keyDown}
          />
          <div className={styles.row}>
            {draft !== null && max !== null && (
              <span id={countId} className={styles.count} data-over={draft.over || undefined}>
                {texts.chat.count(draft.count, max)}
              </span>
            )}
            {draft?.over === true && <span className={styles.over}>{texts.chat.tooLong}</span>}
            <button type="submit" className={styles.send} aria-disabled={!canSend || undefined}>
              {texts.chat.send}
            </button>
          </div>
        </form>
      </div>
    </dialog>
  );
}
