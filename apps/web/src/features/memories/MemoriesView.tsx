import { useEffect, useId, useRef, useState } from "react";

import { texts } from "../../shared";
import type { MemoryVisibility } from "../../shared";
import styles from "./MemoriesView.module.css";
import { rowsOfMine, rowsSharedWithMyPet } from "./memories";
import type { MemoriesState, MemoryRow, SharedRow } from "./memories";

interface MemoriesViewProps {
  state: MemoriesState;
  // The memory whose change is in flight: while it is, no other button works.
  saving: string | null;
  // What the status region announces, and why the last change did not save.
  notice: string | null;
  failure: string | null;
  onToggle: (id: string, to: MemoryVisibility) => void;
  onForget: (id: string) => void;
  onRetry: () => void;
}

// The Recuerdos screen, drawn from what it is given. The status region is always in the page,
// so what is put in it is announced; the heading is too, so focus has somewhere to land.
export function MemoriesView({ state, saving, notice, failure, onToggle, onForget, onRetry }: MemoriesViewProps) {
  return (
    <div className={styles.screen}>
      <h1>{texts.memories.title}</h1>
      <div className={styles.messages}>
        <p role="status" className={styles.notice}>
          {notice}
        </p>
        {failure !== null && (
          <p role="alert" className={styles.failure}>
            {failure}
          </p>
        )}
      </div>
      {state.kind === "loading" && <p>{texts.loading}</p>}
      {state.kind === "failed" && (
        <div className={styles.section}>
          <p role="alert">{state.message}</p>
          <button
            type="button"
            className={styles.retry}
            aria-disabled={state.retrying || undefined}
            onClick={() => {
              if (!state.retrying) onRetry();
            }}
          >
            {texts.retry}
          </button>
        </div>
      )}
      {state.kind === "ready" && (
        <>
          <p className={styles.hint}>{texts.memories.intro}</p>
          <MineSection
            rows={rowsOfMine(state.memories.mine)}
            saving={saving}
            onToggle={onToggle}
            onForget={onForget}
          />
          <SharedSection rows={rowsSharedWithMyPet(state.memories.shared_with_my_pet)} />
        </>
      )}
    </div>
  );
}

function MineSection({
  rows,
  saving,
  onToggle,
  onForget,
}: {
  rows: MemoryRow[];
  saving: string | null;
  onToggle: (id: string, to: MemoryVisibility) => void;
  onForget: (id: string) => void;
}) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className={styles.section}>
      <h2 id={headingId}>{texts.memories.mine.title}</h2>
      {rows.length === 0 ? (
        <p className={styles.empty}>{texts.memories.mine.empty}</p>
      ) : (
        <ul className={styles.list}>
          {rows.map((row) => (
            <li key={row.id} className={styles.card}>
              <p className={styles.content}>{row.content}</p>
              <div className={styles.meta}>
                <span className={styles.state}>{row.state}</span>
                <button
                  type="button"
                  className={styles.toggle}
                  aria-label={row.toggle.name}
                  aria-disabled={saving !== null || undefined}
                  aria-busy={saving === row.id || undefined}
                  onClick={() => {
                    if (saving === null) onToggle(row.id, row.toggle.to);
                  }}
                >
                  {row.toggle.label}
                </button>
                <ForgetControl row={row} busy={saving} onForget={onForget} />
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// «Olvida esto» asks before it forgets, in the memory's own place. «Conservar» takes the focus,
// the safe way out, and gives it back to «Olvida esto» when taken. Once the API has forgotten
// it, the screen moves the focus on, as the card is gone; on a refusal the question stays,
// with the failure above.
function ForgetControl({
  row,
  busy,
  onForget,
}: {
  row: MemoryRow;
  busy: string | null;
  onForget: (id: string) => void;
}) {
  const [asking, setAsking] = useState(false);
  const questionId = useId();
  const forgetButton = useRef<HTMLButtonElement>(null);
  const keepButton = useRef<HTMLButtonElement>(null);
  // Where the focus goes once the question opens or closes; only a tap sets it.
  const focusNext = useRef<"keep" | "forget" | null>(null);
  useEffect(() => {
    const target = focusNext.current === "keep" ? keepButton : focusNext.current === "forget" ? forgetButton : null;
    focusNext.current = null;
    target?.current?.focus();
  }, [asking]);
  const sending = busy === row.id;

  if (!asking) {
    return (
      <button
        ref={forgetButton}
        type="button"
        className={styles.toggle}
        aria-label={row.forget.name}
        aria-disabled={busy !== null || undefined}
        onClick={() => {
          if (busy !== null) return;
          focusNext.current = "keep";
          setAsking(true);
        }}
      >
        {row.forget.label}
      </button>
    );
  }
  return (
    <div role="group" aria-labelledby={questionId} className={styles.confirm}>
      <p id={questionId} className={styles.question}>
        {row.forget.question}
      </p>
      <p className={styles.hint}>{row.forget.hint}</p>
      <div className={styles.buttons}>
        <button
          ref={keepButton}
          type="button"
          className={styles.toggle}
          aria-disabled={busy !== null || undefined}
          onClick={() => {
            if (busy !== null) return;
            focusNext.current = "forget";
            setAsking(false);
          }}
        >
          {texts.memories.keep}
        </button>
        <button
          type="button"
          className={styles.toggle}
          // Not `disabled`: a disabled button with the focus drops it to the page, and a
          // refusal would leave it there. Taps are ignored while the API has not answered.
          aria-disabled={busy !== null || undefined}
          aria-busy={sending || undefined}
          onClick={() => {
            if (busy === null) onForget(row.id);
          }}
        >
          {texts.memories.confirmForget}
        </button>
      </div>
    </div>
  );
}

function SharedSection({ rows }: { rows: SharedRow[] }) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className={styles.section}>
      <h2 id={headingId}>{texts.memories.shared.title}</h2>
      <p className={styles.hint}>{texts.memories.shared.intro}</p>
      {rows.length === 0 ? (
        <p className={styles.empty}>{texts.memories.shared.empty}</p>
      ) : (
        <ul className={styles.list}>
          {rows.map((row) => (
            <li key={row.id} className={styles.card}>
              <p className={styles.content}>{row.content}</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
