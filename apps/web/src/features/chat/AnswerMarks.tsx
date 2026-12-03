import { useEffect, useId, useRef, useState } from "react";
import type { SubmitEvent } from "react";

import { failureText, texts } from "../../shared";
import styles from "./AnswerMarks.module.css";
import { feedbackBody, noteDraft } from "./feedback";
import type { Mark, MessageFeedback, Verdict } from "./feedback";

export interface AnswerMarksProps {
  /** What the two marks are called, and what the group of them is called for a screen reader. */
  words: MarkWords;
  messageId: number;
  /** The mark the person already gave this answer, if any. */
  feedback: MessageFeedback | null;
  noteMaxLength: number;
  /** Sends the mark; rejects if the API did not keep it. */
  onMark: (mark: Mark) => Promise<unknown>;
  /** Tells the sheet a note is being written (true) or is done with (false), so it can make room. */
  onWriting: (writing: boolean) => void;
  /** Tells the sheet the note is closed, saved or not, so it keeps these marks in sight as it shrinks. */
  onNoteClosed: (marks: HTMLElement | null) => void;
}

const VERDICTS = ["not_me", "love_it"] as const;

export interface MarkWords {
  group: string;
  verdicts: Record<Verdict, string>;
}

/**
 * «Eso no lo diría» and «me encanta» under a pet's answer, each a toggle that shows the
 * mark given. Tapping one opens the note, optional, and saving sends the mark, which
 * replaces the earlier one.
 */
export function AnswerMarks({
  words,
  messageId,
  feedback,
  noteMaxLength,
  onMark,
  onWriting,
  onNoteClosed,
}: AnswerMarksProps) {
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [note, setNote] = useState("");
  // Why the last mark did not save, in words: nothing after an auth failure, as the gate takes over.
  const [failure, setFailure] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const marks = useRef<HTMLDivElement>(null);
  const buttons = useRef<Partial<Record<Verdict, HTMLButtonElement | null>>>({});
  // The mark whose note was just closed: the focus goes back to its button, as the note it was in is gone.
  const closed = useRef<Verdict | null>(null);
  const noteId = useId();
  const countId = useId();
  const draft = noteDraft(note, noteMaxLength);

  // The note opens ready to write, and in sight even when the answer is at the list's end.
  useEffect(() => {
    if (verdict !== null) {
      field.current?.focus();
      return;
    }
    // The note was saved or cancelled with the focus inside it: it would fall to the page's body.
    if (closed.current === null) return;
    // Only if the focus fell to the page's body: a person who moved on to the message box keeps it.
    const lost = document.activeElement === document.body || marks.current?.contains(document.activeElement) === true;
    if (lost) buttons.current[closed.current]?.focus({ preventScroll: true });
    closed.current = null;
    onNoteClosed(marks.current);
  }, [verdict, onNoteClosed]);

  // The sheet grows while the note is open, and goes back when it closes or the line goes.
  const writing = verdict !== null;
  useEffect(() => {
    if (!writing) return;
    onWriting(true);
    return () => {
      onWriting(false);
    };
  }, [writing, onWriting]);

  const open = (next: Verdict) => {
    setVerdict(next);
    setNote(feedback?.note ?? "");
    setFailure(null);
  };

  const save = (event: SubmitEvent) => {
    event.preventDefault();
    if (verdict === null || !draft.canSave || saving) return;
    setSaving(true);
    setFailure(null);
    onMark({ messageId, body: feedbackBody(verdict, note) })
      .then(() => {
        closed.current = verdict;
        setVerdict(null);
      })
      .catch((error: unknown) => {
        setFailure(failureText(error));
      })
      .finally(() => {
        setSaving(false);
      });
  };

  return (
    <div ref={marks} className={styles.marks}>
      <div role="group" aria-label={words.group} className={styles.verdicts}>
        {VERDICTS.map((candidate) => (
          <button
            key={candidate}
            ref={(button) => {
              buttons.current[candidate] = button;
            }}
            type="button"
            className={styles.verdict}
            aria-pressed={feedback?.verdict === candidate}
            onClick={() => {
              open(candidate);
            }}
          >
            {words.verdicts[candidate]}
          </button>
        ))}
      </div>
      {verdict === null && feedback?.note != null && <p className={styles.given}>{feedback.note}</p>}
      {verdict !== null && (
        <form className={styles.note} onSubmit={save}>
          <label htmlFor={noteId} className={styles.label}>
            {texts.chat.marks.note}
          </label>
          <textarea
            id={noteId}
            ref={field}
            className={styles.field}
            value={note}
            rows={3}
            aria-describedby={countId}
            aria-invalid={draft.over || undefined}
            onChange={(event) => {
              setNote(event.target.value);
            }}
          />
          <div className={styles.row}>
            <span id={countId} className={styles.count} data-over={draft.over || undefined}>
              {texts.chat.count(draft.count, noteMaxLength)}
            </span>
            <button
              type="button"
              className={styles.cancel}
              onClick={() => {
                closed.current = verdict;
                setVerdict(null);
              }}
            >
              {texts.chat.marks.cancel}
            </button>
            <button type="submit" className={styles.save} aria-disabled={!draft.canSave || saving || undefined}>
              {texts.chat.marks.save}
            </button>
          </div>
          {failure !== null && (
            <p className={styles.failure} role="alert">
              {failure}
            </p>
          )}
        </form>
      )}
    </div>
  );
}
