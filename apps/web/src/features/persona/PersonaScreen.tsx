import { Fragment, useId, useState } from "react";
import type { ReactNode, SyntheticEvent } from "react";

import { texts } from "../../shared";
import type { PersonaTrait, TraitCategory } from "../../shared";
import {
  draftProblem,
  missingForVoice,
  personaNotice,
  personaTabs,
  sampleDraftProblem,
  styleSamplesSection,
  wasStored,
} from "./persona";
import type { PersonaTab, SampleSection, TraitRow, TraitSection, VoiceMissing } from "./persona";
import styles from "./PersonaScreen.module.css";
import { usePersona, usePersonaWrites } from "./usePersona";

type Writes = ReturnType<typeof usePersonaWrites>;

// CSS Module classes, some of them only on some states.
function classes(...names: (string | undefined | false)[]): string {
  return names.filter((name) => typeof name === "string").join(" ");
}

const TABS: readonly { id: PersonaTab["id"]; label: string }[] = [
  { id: "me", label: texts.persona.tabs.me },
  { id: "partner", label: texts.persona.tabs.partner },
];

// The Ficha: «Cómo soy yo» and «Cómo te veo». The tastes come composed by app, so this
// feature never imports the tastes one. They show whatever happens to the traits: only
// the traits wait for /api/personas/me, with their own loading, failure and retry. The way
// out of the account closes the screen, also composed by app.
export function PersonaScreen({ tastes, signOut }: { tastes: ReactNode; signOut: ReactNode }) {
  const persona = usePersona();
  const writes = usePersonaWrites();
  const [tabId, setTabId] = useState<PersonaTab["id"]>("me");
  const baseId = useId();

  const data = persona.data;
  const notice = data === undefined ? null : personaNotice(data);
  const missing = data === undefined ? null : missingForVoice(data);
  const sections = data === undefined ? [] : (personaTabs(data).find((each) => each.id === tabId)?.sections ?? []);
  return (
    <div className={styles.screen}>
      <h1>{texts.persona.title}</h1>
      {notice !== null && <p className={styles.notice}>{notice}</p>}
      {writes.failure !== null && <p role="alert">{writes.failure}</p>}

      <div role="tablist" aria-label={texts.persona.title} className={styles.tabs}>
        {TABS.map((each) => (
          <button
            key={each.id}
            type="button"
            role="tab"
            id={`${baseId}-tab-${each.id}`}
            aria-selected={each.id === tabId}
            aria-controls={`${baseId}-panel`}
            className={styles.tab}
            onClick={() => {
              setTabId(each.id);
            }}
          >
            {each.label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id={`${baseId}-panel`} aria-labelledby={`${baseId}-tab-${tabId}`} className={styles.panel}>
        {tabId === "me" && missing !== null && <MissingView missing={missing} />}
        {tabId === "me" && tastes}
        {data === undefined ? (
          <TraitsPending failed={persona.isError} retry={() => void persona.refetch()} />
        ) : (
          sections.map((section) => (
            <Fragment key={section.id}>
              <SectionView section={section} writes={writes} maxLength={data.trait_max_length} />
              {section.id === "mine" && <SamplesView section={styleSamplesSection(data)} writes={writes} />}
            </Fragment>
          ))
        )}
      </div>

      <div className={styles.signOut}>{signOut}</div>
    </div>
  );
}

// The traits while /api/personas/me has not answered, or after it failed.
function TraitsPending({ failed, retry }: { failed: boolean; retry: () => void }) {
  if (!failed) return <p>{texts.loading}</p>;
  return (
    <div className={styles.section}>
      <p role="alert">{texts.failure}</p>
      <button type="button" className={styles.retry} onClick={retry}>
        {texts.retry}
      </button>
    </div>
  );
}

function SectionView({ section, writes, maxLength }: { section: TraitSection; writes: Writes; maxLength: number }) {
  const headingId = useId();
  const hint =
    section.add !== null ? texts.persona.hint : section.id === "aboutMeByPartner" ? texts.persona.switchHint : null;
  return (
    <section aria-labelledby={headingId} className={styles.section}>
      <h2 id={headingId}>{section.title}</h2>
      {hint !== null && <p className={styles.hint}>{hint}</p>}
      {section.add !== null && <AddTraitForm add={section.add} writes={writes} maxLength={maxLength} />}
      {section.groups.length === 0 ? (
        <p className={styles.empty}>{section.empty}</p>
      ) : (
        section.groups.map((group) => (
          <div key={group.category} className={styles.group}>
            <h3 className={styles.groupTitle}>{group.title}</h3>
            <ul className={styles.traits}>
              {group.rows.map((row) => (
                <TraitItem key={row.trait.id} row={row} writes={writes} maxLength={maxLength} />
              ))}
            </ul>
          </div>
        ))
      )}
    </section>
  );
}

function AddTraitForm({
  add,
  writes,
  maxLength,
}: {
  add: NonNullable<TraitSection["add"]>;
  writes: Writes;
  maxLength: number;
}) {
  const [category, setCategory] = useState<TraitCategory>(add.categories[0] ?? "likes");
  const [content, setContent] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const inputId = useId();
  const problemId = useId();
  const groupId = useId();

  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    const found = draftProblem(content, maxLength);
    setProblem(found);
    if (found !== null) return;
    setSending(true);
    // One key per «añadir»: the mutation sends it again on its retries. The box empties
    // only once the API stored the trait, and only if nothing else was typed meanwhile:
    // refused (the cap, say), what was written stays.
    const sent = content;
    void wasStored(
      writes.add({ petId: add.petId, body: { category, content: sent, idempotency_key: crypto.randomUUID() } }),
    ).then((stored) => {
      if (stored) setContent((now) => (now === sent ? "" : now));
      setSending(false);
    });
  };

  return (
    <form className={styles.form} onSubmit={submit} noValidate>
      <p id={groupId} className={styles.label}>
        {texts.persona.category}
      </p>
      <div role="group" aria-labelledby={groupId} className={styles.chips}>
        {add.categories.map((each) => (
          <button
            key={each}
            type="button"
            className={styles.chip}
            aria-pressed={each === category}
            onClick={() => {
              setCategory(each);
            }}
          >
            {texts.persona.categories[each]}
          </button>
        ))}
      </div>
      <label htmlFor={inputId}>{texts.persona.content}</label>
      <input
        id={inputId}
        value={content}
        autoComplete="off"
        aria-invalid={problem !== null}
        aria-describedby={problem === null ? undefined : problemId}
        onChange={(event) => {
          setContent(event.target.value);
          setProblem(null);
        }}
      />
      {problem !== null && (
        <p id={problemId} role="alert">
          {problem}
        </p>
      )}
      <button type="submit" className={styles.submit} disabled={sending}>
        {texts.persona.add}
      </button>
    </form>
  );
}

function TraitItem({ row, writes, maxLength }: { row: TraitRow; writes: Writes; maxLength: number }) {
  const { trait } = row;
  return (
    <li className={classes(styles.trait, !trait.is_active && styles.inactive)}>
      {row.action === "edit" ? (
        <EditableTrait trait={trait} note={row.note} writes={writes} maxLength={maxLength} />
      ) : (
        <>
          <p className={styles.content}>{trait.content}</p>
          {row.note !== null && <p className={styles.note}>{row.note}</p>}
          {row.action === "switch" && (
            <button
              type="button"
              className={styles.switch}
              aria-pressed={trait.is_active}
              aria-label={texts.persona.switchLabel(trait.content)}
              onClick={() => {
                writes.change({ traitId: trait.id, body: { is_active: !trait.is_active } });
              }}
            >
              {trait.is_active ? texts.persona.active : texts.persona.inactive}
            </button>
          )}
        </>
      )}
    </li>
  );
}

function EditableTrait({
  trait,
  note,
  writes,
  maxLength,
}: {
  trait: PersonaTrait;
  note: string | null;
  writes: Writes;
  maxLength: number;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const inputId = useId();
  const problemId = useId();

  if (draft !== null) {
    return (
      <form
        className={styles.edit}
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          const found = draftProblem(draft, maxLength);
          setProblem(found);
          if (found !== null) return;
          setSaving(true);
          // The editor closes only once the API stored it: on a failure the text stays.
          writes
            .changeAsync({ traitId: trait.id, body: { content: draft } })
            .then(() => {
              setDraft(null);
            })
            .catch(() => undefined)
            .finally(() => {
              setSaving(false);
            });
        }}
      >
        <label htmlFor={inputId} className={styles.label}>
          {texts.persona.editing(trait.content)}
        </label>
        <input
          id={inputId}
          value={draft}
          autoComplete="off"
          aria-invalid={problem !== null}
          aria-describedby={problem === null ? undefined : problemId}
          onChange={(event) => {
            setDraft(event.target.value);
            setProblem(null);
          }}
        />
        {problem !== null && (
          <p id={problemId} role="alert">
            {problem}
          </p>
        )}
        <div className={styles.buttons}>
          <button type="submit" className={styles.small} disabled={saving}>
            {texts.persona.save}
          </button>
          <button
            type="button"
            className={classes(styles.small, styles.quiet)}
            onClick={() => {
              setDraft(null);
              setProblem(null);
            }}
          >
            {texts.persona.cancel}
          </button>
        </div>
      </form>
    );
  }

  return (
    <>
      <p className={styles.content}>{trait.content}</p>
      {note !== null && <p className={styles.note}>{note}</p>}
      <div className={styles.buttons}>
        <button
          type="button"
          className={styles.small}
          aria-label={texts.persona.editing(trait.content)}
          onClick={() => {
            setDraft(trait.content);
          }}
        >
          {texts.persona.edit}
        </button>
        <button
          type="button"
          className={classes(styles.small, styles.quiet)}
          aria-label={texts.persona.deleting(trait.content)}
          onClick={() => {
            writes.remove({ traitId: trait.id });
          }}
        >
          {texts.persona.delete}
        </button>
      </div>
    </>
  );
}

// What the Ficha still needs for the pet to sound like its person.
function MissingView({ missing }: { missing: VoiceMissing }) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className={classes(styles.section, styles.missing)}>
      <h2 id={headingId}>{texts.persona.missing.title}</h2>
      {missing.done ? (
        <p>{missing.lines[0]}</p>
      ) : (
        <ul className={styles.missingList}>
          {missing.lines.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

// «Cómo escribes»: the caller's own style samples, which only they see.
function SamplesView({ section, writes }: { section: SampleSection; writes: Writes }) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className={styles.section}>
      <h2 id={headingId}>{texts.persona.samples.title}</h2>
      {section.hint !== null && <p className={styles.hint}>{section.hint}</p>}
      {section.count !== null && <p className={styles.note}>{section.count}</p>}
      {section.full !== null && <p className={styles.note}>{section.full}</p>}
      {section.add !== null && <AddSampleForm petId={section.add.petId} writes={writes} maxLength={section.maxLength} />}
      {section.samples.length === 0 ? (
        <p className={styles.empty}>{texts.persona.samples.empty}</p>
      ) : (
        <ul className={styles.traits}>
          {section.samples.map((sample) => (
            <li key={sample.id} className={styles.trait}>
              <p className={styles.content}>{sample.content}</p>
              <div className={styles.buttons}>
                <button
                  type="button"
                  className={classes(styles.small, styles.quiet)}
                  aria-label={texts.persona.samples.deleting(sample.content)}
                  onClick={() => {
                    writes.removeSample({ sampleId: sample.id });
                  }}
                >
                  {texts.persona.delete}
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function AddSampleForm({ petId, writes, maxLength }: { petId: string; writes: Writes; maxLength: number }) {
  const [content, setContent] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const inputId = useId();
  const problemId = useId();

  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    const found = sampleDraftProblem(content, maxLength);
    setProblem(found);
    if (found !== null) return;
    setSending(true);
    // One key per «añadir»: the mutation sends it again on its retries.
    writes
      .addSample({ petId, body: { content, idempotency_key: crypto.randomUUID() } })
      .then(() => {
        setContent("");
      })
      .catch(() => undefined)
      .finally(() => {
        setSending(false);
      });
  };

  return (
    <form className={styles.form} onSubmit={submit} noValidate>
      <label htmlFor={inputId}>{texts.persona.samples.label}</label>
      <input
        id={inputId}
        value={content}
        autoComplete="off"
        aria-invalid={problem !== null}
        aria-describedby={problem === null ? undefined : problemId}
        onChange={(event) => {
          setContent(event.target.value);
          setProblem(null);
        }}
      />
      {problem !== null && (
        <p id={problemId} role="alert">
          {problem}
        </p>
      )}
      <button type="submit" className={styles.submit} disabled={sending}>
        {texts.persona.add}
      </button>
    </form>
  );
}
