import { useId } from "react";

import { texts } from "../../shared";
import type { Memories, MemoryVisibility } from "../../shared";
import styles from "./MemoriesView.module.css";
import { rowsOfMine, rowsSharedWithMyPet } from "./memories";
import type { MemoryRow, SharedRow } from "./memories";

/** What the screen has to show: the memories, or why it has none yet. */
export type MemoriesState =
  | { kind: "loading" }
  | { kind: "failed"; message: string; retrying: boolean }
  | { kind: "ready"; memories: Memories };

interface MemoriesViewProps {
  state: MemoriesState;
  // The memory whose change is in flight: while it is, no other button works.
  saving: string | null;
  // What the status region announces, and why the last change did not save.
  notice: string | null;
  failure: string | null;
  onToggle: (id: string, to: MemoryVisibility) => void;
  onRetry: () => void;
}

// The Recuerdos screen, drawn from what it is given. The status region is always in the page,
// so what is put in it is announced; the heading is too, so focus has somewhere to land.
export function MemoriesView({ state, saving, notice, failure, onToggle, onRetry }: MemoriesViewProps) {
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
          <MineSection rows={rowsOfMine(state.memories.mine)} saving={saving} onToggle={onToggle} />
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
}: {
  rows: MemoryRow[];
  saving: string | null;
  onToggle: (id: string, to: MemoryVisibility) => void;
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
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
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
