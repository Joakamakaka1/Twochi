import { useId } from "react";

import { ConfirmAction, texts } from "../../shared";
import type { MemoryVisibility } from "../../shared";
import styles from "./MemoriesView.module.css";
import { rowsOfMine, rowsSharedWithMyPet } from "./memories";
import type { MemoriesState, MemoryRow, SharedRow } from "./memories";

interface MemoriesViewProps {
  state: MemoriesState;
  // The pet the person cares for, by name; null while it is not known.
  petName: string | null;
  // The memory whose change is in flight: while it is, no other button works.
  saving: string | null;
  // Why the last change did not save. What was saved is said by the app's notice.
  failure: string | null;
  onToggle: (id: string, to: MemoryVisibility) => void;
  onForget: (id: string) => void;
  onRetry: () => void;
}

// The Recuerdos screen, drawn from what it is given. The heading is always in the page, so focus
// has somewhere to land.
export function MemoriesView({ state, petName, saving, failure, onToggle, onForget, onRetry }: MemoriesViewProps) {
  return (
    <div className={styles.screen}>
      <h1>{texts.memories.title}</h1>
      {failure !== null && (
        <div className={styles.messages}>
          <p role="alert" className={styles.failure}>
            {failure}
          </p>
        </div>
      )}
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
          <p className={styles.hint}>{texts.memories.intro(petName)}</p>
          <MineSection
            petName={petName}
            rows={rowsOfMine(state.memories.mine, petName)}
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
  petName,
  rows,
  saving,
  onToggle,
  onForget,
}: {
  petName: string | null;
  rows: MemoryRow[];
  saving: string | null;
  onToggle: (id: string, to: MemoryVisibility) => void;
  onForget: (id: string) => void;
}) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className={styles.section}>
      <h2 id={headingId}>{texts.memories.mine.title(petName)}</h2>
      {rows.length === 0 ? (
        <p className={styles.empty}>{texts.memories.mine.empty(petName)}</p>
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

// «Olvida esto» asks before it forgets, as every confirmation of the app does (ConfirmAction).
// Once the API has forgotten it, the screen moves the focus on, as the card is gone; on a
// refusal the question stays, with the failure above.
function ForgetControl({
  row,
  busy,
  onForget,
}: {
  row: MemoryRow;
  busy: string | null;
  onForget: (id: string) => void;
}) {
  return (
    <ConfirmAction
      label={row.forget.label}
      name={row.forget.name}
      triggerClassName={styles.toggle}
      question={row.forget.question}
      hint={row.forget.hint}
      keep={texts.confirm.keep}
      confirm={texts.memories.confirmForget}
      busy={busy !== null}
      sending={busy === row.id}
      onConfirm={() => {
        onForget(row.id);
      }}
    />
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
