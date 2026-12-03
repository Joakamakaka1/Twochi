import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";

import { texts } from "../../shared";
import type { CareAction, CareActionResult, Emotion, Turn } from "../../shared";
import { AnswerMarks } from "./AnswerMarks";
import { draftOf } from "./chat";
import { boxAfter } from "./composer";
import styles from "./ChatSheet.module.css";
import { isLaidOut, scrollTopAfter } from "./history";
import type { Viewport } from "./history";
import { sheetWords } from "./mirror";
import { ProposalButtons } from "./ProposalButtons";
import type { SendCare } from "./proposals";
import { useChat } from "./useChat";
import { useHistoryFailure } from "./useHistoryFailure";
import { useSheetBox } from "./useSheetBox";

export interface ChatSheetProps {
  petId: string;
  petName: string;
  /** The button that opened the sheet: focus goes back to it when the sheet goes. */
  opener: HTMLElement | null;
  /** The person a pet represents trying how it sounds (the mirror, ADR 0031) instead of caring for it. */
  mirror?: boolean;
  /** Each turn of the pet, to play its clip on Casa's scene; there is no scene in the mirror. */
  onTurn?: (turn: Turn) => void;
  /** The care route, for the buttons the pet's answer brings: a tap on one is a care action. The mirror has no buttons. */
  care?: SendCare;
  /** Each care those buttons ran, applied or refused: Casa's pet reacts to it. */
  onCare?: (action: CareAction, result: CareActionResult) => void;
  onClose: () => void;
}

/**
 * The chat as a sheet over Casa, the tray's pattern: a modal `dialog` that keeps the
 * focus inside and gives it back to the button that opened it, however it closes. It
 * covers half of the screen, so the pet stays in sight above it, and its form is always
 * in view: the history scrolls between the heading and the form, and the sheet rises
 * over the phone's keyboard. It shows the whole history, and reads the older lines a
 * page at a time as the list is scrolled back to its top.
 *
 * It closes with its button, Escape or the browser's back gesture, never with a tap
 * outside: what is outside is the pet, and a tap on it is not a wish to leave.
 *
 * In the mirror it is the same sheet, over the Ficha: the server gives the person their own
 * pet's chat, with its own history, no buttons and nothing remembered, and every answer can be
 * marked «eso no lo diría yo». Only the words change.
 */
export function ChatSheet({ petId, petName, opener, mirror = false, onTurn, care, onCare, onClose }: ChatSheetProps) {
  const words = sheetWords(mirror, petName);
  const dialog = useRef<HTMLDialogElement>(null);
  const log = useRef<HTMLOListElement>(null);
  const older = useRef<HTMLLIElement>(null);
  const seen = useRef<Pick<Viewport, "firstKey" | "lastKey" | "scrollHeight"> | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const fieldId = useId();
  const countId = useId();
  const [text, setText] = useState("");
  // The notes being written under the pet's answers: while there is one the sheet grows.
  const [openNotes, setOpenNotes] = useState(0);
  const onWriting = useCallback((writing: boolean) => {
    setOpenNotes((open) => open + (writing ? 1 : -1));
  }, []);
  // Enlarged by the person with the handle, or by a note being written.
  const [tall, setTall] = useState(false);
  const enlarged = tall || openNotes > 0;
  const box = useSheetBox(enlarged, content, log);
  // How the pet reacted to the last message, for a sheet that covers the pet to show it.
  const [reaction, setReaction] = useState<Emotion | null>(null);
  const heard = useCallback(
    (turn: Turn) => {
      setReaction(turn.emotion);
      onTurn?.(turn);
    },
    [onTurn],
  );
  const chat = useChat(petId, heard);
  // What a saved note asks to keep in sight, once the sheet has shrunk back to its size.
  const reveal = useRef<{ marks: HTMLElement; renders: number } | null>(null);
  const onNoteClosed = useCallback((marks: HTMLElement | null) => {
    reveal.current = marks === null ? null : { marks, renders: 0 };
  }, []);
  const readFailure = useHistoryFailure(petId);
  const max = chat.maxLength;
  const draft = max === null ? null : draftOf(text, max);
  const canSend = draft?.canSend === true && !chat.isPending;

  // A layout effect, ahead of the one that scrolls the list: that one measures the list, which
  // has no height until the dialog is open (a chat opened again has its lines already).
  useLayoutEffect(() => {
    // StrictMode runs this twice: the second time the sheet is already open.
    const sheet = dialog.current;
    if (sheet !== null && !sheet.open) {
      sheet.showModal();
      // The focus starts on the heading, not on the field: on a phone, focusing the field
      // raises the keyboard over the history before the person means to write. The heading
      // is named by the dialog and read first by a screen reader; the field is a tap or a
      // Tab away. showModal would focus the first button, the handle.
      heading.current?.focus();
    }
    return () => {
      // Every way out ends here, as closing unmounts the sheet (onClose).
      if (opener?.isConnected === true) opener.focus({ preventScroll: true });
    };
  }, [opener]);

  // The newest line in sight, as in any chat, unless older lines came in above the one
  // being read: that one stays where it is. After every render, so the height it compares
  // with is never older than the last one (a note opening makes a line taller).
  const firstKey = chat.lines[0]?.key ?? null;
  const lastKey = chat.lines.at(-1)?.key ?? null;
  useLayoutEffect(() => {
    const list = log.current;
    if (list === null || !isLaidOut(list)) return;
    const lastLine = list.lastElementChild;
    const last =
      lastLine instanceof HTMLElement
        ? {
            top: lastLine.getBoundingClientRect().top - list.getBoundingClientRect().top + list.scrollTop,
            height: lastLine.offsetHeight,
          }
        : undefined;
    const after = { firstKey, lastKey, scrollHeight: list.scrollHeight, clientHeight: list.clientHeight, last };
    const before = seen.current === null ? null : { ...seen.current, scrollTop: list.scrollTop };
    seen.current = after;
    if (firstKey === null) return;
    const top = scrollTopAfter(before ?? { firstKey: null, lastKey: null, scrollTop: 0, scrollHeight: 0 }, after);
    if (top !== null) list.scrollTop = top;
    // A note just saved or cancelled stays in sight: the sheet shrinks back as it closes, and
    // its answer would fall out of the list.
    // Two renders: the one that removes the note and the one that shrinks the sheet after it.
    const kept = reveal.current;
    if (kept !== null) {
      kept.marks.scrollIntoView({ block: "nearest" });
      kept.renders += 1;
      if (kept.renders >= 2) reveal.current = null;
    }
  });

  // Scrolling back to the top reads the page before: the button at the top comes into view.
  const { hasOlder, loadingOlder, olderFailed, loadOlder } = chat;
  useEffect(() => {
    const sentinel = older.current;
    if (sentinel === null || !hasOlder || loadingOlder || olderFailed) return;
    const watcher = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) loadOlder();
    });
    watcher.observe(sentinel);
    return () => {
      watcher.disconnect();
    };
  }, [hasOlder, loadingOlder, olderFailed, loadOlder]);

  const close = () => {
    dialog.current?.close();
  };

  // A care the buttons gave is also what the history says of them from now on.
  const { reread } = chat;
  const cared = (action: CareAction, result: CareActionResult) => {
    onCare?.(action, result);
    if (result.applied) reread();
  };

  // The box is emptied as the message goes, and what is written while the pet answers is the next
  // message: only a failure touches it again, giving the message back (composer.ts).
  const send = () => {
    if (!canSend) return;
    const sent = text;
    setText((current) => boxAfter(current, { kind: "sent" }));
    setReaction(null);
    chat.send(sent, () => {
      setText((current) => boxAfter(current, { kind: "failed", sent }));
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
      data-layout={box.layout}
      style={{ height: box.height, bottom: box.bottom }}
      onClose={onClose}
    >
      <div ref={content} className={styles.content}>
        <button
          type="button"
          className={styles.grabber}
          aria-label={texts.chat.expand}
          aria-expanded={enlarged}
          onClick={() => {
            setTall((open) => !open);
          }}
        >
          <span className={styles.grip} aria-hidden="true" />
        </button>
        <header className={styles.header}>
          <h2 id={titleId} ref={heading} tabIndex={-1} className={styles.title}>
            {words.title}
          </h2>
          {/* A sheet that hides the pet says how it reacted: its emotion, as Casa's scene plays it. */}
          {!mirror && box.coversPet && reaction !== null && (
            <span
              className={styles.reaction}
              role="img"
              aria-label={texts.chat.feels(petName, texts.chat.emotions[reaction].words)}
            >
              {texts.chat.emotions[reaction].icon}
            </span>
          )}
          <button type="button" className={styles.close} onClick={close}>
            {texts.chat.close}
          </button>
        </header>

        <ol ref={log} className={styles.lines} role="log" aria-labelledby={titleId} aria-busy={chat.loadingOlder}>
          {chat.hasOlder && (
            <li ref={older} className={styles.older}>
              <button type="button" className={styles.olderButton} onClick={chat.loadOlder}>
                {chat.loadingOlder ? texts.chat.olderLoading : texts.chat.older}
              </button>
            </li>
          )}
          {chat.lines.length === 0 && (
            <li className={styles.empty}>{chat.loading ? texts.loading : words.empty}</li>
          )}
          {chat.lines.map((line) => (
            <li key={line.key} className={styles.line} data-from={line.from} aria-busy={line.writing}>
              <span className={styles.who}>{line.from === "pet" ? petName : texts.chat.you}</span>
              <p className={styles.text}>{line.text}</p>
              {line.note !== null && <span className={styles.note}>{line.note}</span>}
              {line.answer !== undefined && chat.noteMaxLength !== null && (
                <AnswerMarks
                  words={words.marks}
                  messageId={line.answer.id}
                  feedback={line.answer.feedback}
                  noteMaxLength={chat.noteMaxLength}
                  onMark={chat.mark}
                  onWriting={onWriting}
                  onNoteClosed={onNoteClosed}
                />
              )}
            </li>
          ))}
        </ol>

        {!mirror && chat.asked !== null && care !== undefined && (
          <ProposalButtons key={chat.asked.turnKey} proposals={chat.asked.proposals} send={care} onCare={cared} />
        )}

        {chat.thinking && (
          <p className={styles.thinking} role="status">
            {words.thinking}
          </p>
        )}
        {chat.olderFailed && (
          <div className={styles.failure}>
            <p role="alert">{readFailure}</p>
            <button type="button" className={styles.close} onClick={chat.loadOlder}>
              {texts.retry}
            </button>
          </div>
        )}
        {chat.failure !== null && (
          <p className={styles.failure} role="alert">
            {chat.failure}
          </p>
        )}
        {chat.loadFailed && (
          <div className={styles.failure}>
            <p role="alert">{readFailure}</p>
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
          <textarea
            id={fieldId}
            className={styles.field}
            value={text}
            rows={1}
            aria-label={texts.chat.label}
            placeholder={words.placeholder}
            aria-describedby={countId}
            aria-invalid={draft?.over === true || undefined}
            onChange={(event) => {
              setText(event.target.value);
            }}
            onKeyDown={keyDown}
          />
          <button type="submit" className={styles.send} aria-disabled={!canSend || undefined}>
            {texts.chat.send}
          </button>
          <div className={styles.row}>
            {draft !== null && max !== null && (
              <span id={countId} className={styles.count} data-over={draft.over || undefined}>
                {texts.chat.count(draft.count, max)}
              </span>
            )}
            {draft?.over === true && <span className={styles.over}>{texts.chat.tooLong}</span>}
          </div>
        </form>
      </div>
    </dialog>
  );
}
