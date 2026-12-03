import { Fragment, useEffect, useId, useRef, useState } from "react";
import type { KeyboardEvent, ReactNode, SyntheticEvent } from "react";

import { errorKind, texts } from "../../shared";
import type { PersonaTrait, TraitCategory } from "../../shared";
import {
  draftProblem,
  missingForVoice,
  panelBlocks,
  personaNotice,
  personaTabs,
  removalFocus,
  sampleDraftProblem,
  styleSamplesSection,
  tabAfterKey,
  wasStored,
} from "./persona";
import type { PanelBlock, PersonaTab, SampleSection, TraitRow, TraitSection, VoiceMissing } from "./persona";
import styles from "./PersonaScreen.module.css";
import { usePersona, usePersonaWrites } from "./usePersona";

type Writes = ReturnType<typeof usePersonaWrites>;

/** What the Ficha gives the chat it opens over itself, to try how the pet sounds. */
export interface MirrorSlotProps {
  petId: string;
  /** The button that opened the chat: focus goes back to it when it closes. */
  opener: HTMLElement | null;
  onClose: () => void;
}

/** The mirror's chat over the Ficha, composed in app (a feature never imports another). */
export type MirrorSlot = (props: MirrorSlotProps) => ReactNode;

// CSS Module classes, some of them only on some states.
function classes(...names: (string | undefined | false)[]): string {
  return names.filter((name) => typeof name === "string").join(" ");
}

const TABS: readonly { id: PersonaTab["id"]; label: string }[] = [
  { id: "me", label: texts.persona.tabs.me },
  { id: "partner", label: texts.persona.tabs.partner },
];
const TAB_IDS = TABS.map((each) => each.id);

// What a deletion leaves behind is a gap in the focus: it goes to a neighbour or to the
// list's heading, by id (a trait's own «Editar» and a sample's «Borrar» are the way in).
const traitFocusId = (id: string) => `trait-edit-${id}`;
const sampleFocusId = (id: string) => `sample-delete-${id}`;

// Focuses the first of these that is in the page: a neighbour may be in its editor or asking
// «¿Borrar…?», so its button is not there, and the list's heading comes after it.
function focusById(...ids: string[]) {
  for (const id of ids) {
    const element = document.getElementById(id);
    if (element !== null) {
      element.focus();
      return;
    }
  }
}

// The blocks that wait for /api/personas/me; the others show whatever happens to it.
function isTraitBlock(block: PanelBlock): boolean {
  return block !== "missing" && block !== "mirror" && block !== "samples" && block !== "tastes";
}

// The Ficha: «Cómo soy yo» and «Cómo te veo». The tastes come composed by app, so this
// feature never imports the tastes one. They show whatever happens to the traits: only
// the traits wait for /api/personas/me, with their own loading, failure and retry. The way
// out of the account closes the screen, also composed by app. So does the mirror's chat.
export function PersonaScreen({
  tastes,
  signOut,
  mirror,
}: {
  tastes: ReactNode;
  signOut: ReactNode;
  mirror?: MirrorSlot | undefined;
}) {
  const persona = usePersona();
  const writes = usePersonaWrites();
  const [tabId, setTabId] = useState<PersonaTab["id"]>("me");
  const baseId = useId();

  const data = persona.data;
  const notice = data === undefined ? null : personaNotice(data);
  const missing = data === undefined ? null : missingForVoice(data);
  const sections = data === undefined ? [] : (personaTabs(data).find((each) => each.id === tabId)?.sections ?? []);
  const blocks = panelBlocks(tabId);
  // Without the traits yet, the first of their blocks says so for all of them.
  const pendingBlock = blocks.find(isTraitBlock);

  // The tabs' keyboard, as ARIA's pattern: the arrows, Home and End move to a tab and open it.
  const keyOnTabs = (event: KeyboardEvent) => {
    const next = tabAfterKey(TAB_IDS, tabId, event.key);
    if (next === null) return;
    event.preventDefault();
    setTabId(next);
    focusById(`${baseId}-tab-${next}`);
  };

  const show = (block: PanelBlock): ReactNode => {
    if (block === "tastes") return tastes;
    if (block === "missing") return missing === null ? null : <MissingView missing={missing} />;
    // Only once the pet that represents the person is born: there is nothing to try before.
    if (block === "mirror") {
      const petId = data?.about_me.pet_id ?? null;
      return mirror === undefined || petId === null ? null : <MirrorEntry petId={petId} chat={mirror} />;
    }
    if (data === undefined) {
      return block === pendingBlock ? (
        <TraitsPending failure={persona.isError ? texts.errors[errorKind(persona.error)] : null} retry={() => void persona.refetch()} />
      ) : null;
    }
    if (block === "samples") return <SamplesView section={styleSamplesSection(data)} writes={writes} />;
    const section = sections.find((each) => each.id === block);
    return section === undefined ? null : (
      <SectionView section={section} writes={writes} maxLength={data.trait_max_length} />
    );
  };

  return (
    <div className={styles.screen}>
      <h1>{texts.persona.title}</h1>
      {notice !== null && <p className={styles.notice}>{notice}</p>}
      {writes.failure !== null && <p role="alert">{writes.failure}</p>}
      {/* Always in the page, so what it says once a write is saved is announced. */}
      <p role="status" className={styles.status}>
        {writes.notice}
      </p>

      <div role="tablist" aria-label={texts.persona.title} className={styles.tabs} onKeyDown={keyOnTabs}>
        {TABS.map((each) => (
          <button
            key={each.id}
            type="button"
            role="tab"
            id={`${baseId}-tab-${each.id}`}
            aria-selected={each.id === tabId}
            aria-controls={`${baseId}-panel`}
            // Only the open tab is in the tab order: the arrows reach the other.
            tabIndex={each.id === tabId ? 0 : -1}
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
        {blocks.map((block) => (
          <Fragment key={block}>{show(block)}</Fragment>
        ))}
      </div>

      <div className={styles.signOut}>{signOut}</div>
    </div>
  );
}

// «Prueba cómo suenas»: opens the chat with the person's own pet, which the server answers in
// the mirror. The chat is a modal dialog, so the browser gives the focus back to this button.
function MirrorEntry({ petId, chat }: { petId: string; chat: MirrorSlot }) {
  const [opener, setOpener] = useState<HTMLElement | null>(null);
  const hintId = useId();
  return (
    <div className={styles.mirror}>
      <p id={hintId} className={styles.hint}>
        {texts.persona.mirror.hint}
      </p>
      <button
        type="button"
        className={styles.mirrorButton}
        aria-describedby={hintId}
        onClick={(event) => {
          setOpener(event.currentTarget);
        }}
      >
        {texts.persona.mirror.open}
      </button>
      {opener !== null &&
        chat({
          petId,
          opener,
          onClose: () => {
            setOpener(null);
          },
        })}
    </div>
  );
}

// The traits while /api/personas/me has not answered, or after it failed.
function TraitsPending({ failure, retry }: { failure: string | null; retry: () => void }) {
  if (failure === null) return <p>{texts.loading}</p>;
  return (
    <div className={styles.section}>
      <p role="alert">{failure}</p>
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
  // The traits that may be deleted, in the order shown: where the focus goes after one is.
  const editable = section.groups.flatMap((group) =>
    group.rows.filter((row) => row.action === "edit").map((row) => row.trait.id),
  );
  const removed = (removedId: string) => {
    const next = removalFocus(editable, removedId);
    focusById(...(next === null ? [] : [traitFocusId(next)]), headingId);
  };
  return (
    <section aria-labelledby={headingId} className={styles.section}>
      <h2 id={headingId} tabIndex={-1}>
        {section.title}
      </h2>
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
                <TraitItem key={row.trait.id} row={row} writes={writes} maxLength={maxLength} onRemoved={removed} />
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

function TraitItem({
  row,
  writes,
  maxLength,
  onRemoved,
}: {
  row: TraitRow;
  writes: Writes;
  maxLength: number;
  onRemoved: (id: string) => void;
}) {
  const { trait } = row;
  return (
    <li className={classes(styles.trait, !trait.is_active && styles.inactive)}>
      {row.action === "edit" ? (
        <EditableTrait trait={trait} note={row.note} writes={writes} maxLength={maxLength} onRemoved={onRemoved} />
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
                writes.change({ traitId: trait.id, body: { is_active: !trait.is_active } }, trait.content);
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
  onRemoved,
}: {
  trait: PersonaTrait;
  note: string | null;
  writes: Writes;
  maxLength: number;
  onRemoved: (id: string) => void;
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
          id={traitFocusId(trait.id)}
          className={styles.small}
          aria-label={texts.persona.editing(trait.content)}
          onClick={() => {
            setDraft(trait.content);
          }}
        >
          {texts.persona.edit}
        </button>
        <DeleteControl
          label={texts.persona.deleting(trait.content)}
          question={texts.persona.deleteQuestion(trait.content)}
          remove={() => writes.remove({ traitId: trait.id }, trait.content)}
          removed={() => {
            onRemoved(trait.id);
          }}
        />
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
  const ids = section.samples.map((sample) => sample.id);
  const removed = (removedId: string) => {
    const next = removalFocus(ids, removedId);
    focusById(...(next === null ? [] : [sampleFocusId(next)]), headingId);
  };
  return (
    <section aria-labelledby={headingId} className={styles.section}>
      <h2 id={headingId} tabIndex={-1}>
        {texts.persona.samples.title}
      </h2>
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
                <DeleteControl
                  id={sampleFocusId(sample.id)}
                  label={texts.persona.samples.deleting(sample.content)}
                  question={texts.persona.samples.deleteQuestion(sample.content)}
                  remove={() => writes.removeSample({ sampleId: sample.id }, sample.content)}
                  removed={() => {
                    removed(sample.id);
                  }}
                />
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

// «Borrar» asks before it deletes, in the item's own place. «Conservar» takes the focus,
// the safe way out, and gives it back to «Borrar» when taken. Once the API deleted it, the
// caller moves the focus on; on a refusal the question stays, with the failure above.
function DeleteControl({
  id,
  label,
  question,
  remove,
  removed,
}: {
  id?: string;
  label: string;
  question: string;
  remove: () => Promise<unknown>;
  removed: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const [sending, setSending] = useState(false);
  const questionId = useId();
  const deleteButton = useRef<HTMLButtonElement>(null);
  const keepButton = useRef<HTMLButtonElement>(null);
  // Where the focus goes once the question opens or closes; only a tap sets it.
  const focusNext = useRef<"keep" | "delete" | null>(null);
  useEffect(() => {
    const target = focusNext.current === "keep" ? keepButton : focusNext.current === "delete" ? deleteButton : null;
    focusNext.current = null;
    target?.current?.focus();
  }, [asking]);

  if (!asking) {
    return (
      <button
        ref={deleteButton}
        type="button"
        id={id}
        className={classes(styles.small, styles.quiet)}
        aria-label={label}
        onClick={() => {
          focusNext.current = "keep";
          setAsking(true);
        }}
      >
        {texts.persona.delete}
      </button>
    );
  }
  return (
    <div role="group" aria-labelledby={questionId} className={styles.confirm}>
      <p id={questionId} className={styles.question}>
        {question}
      </p>
      <div className={styles.buttons}>
        <button
          ref={keepButton}
          type="button"
          className={styles.small}
          aria-disabled={sending}
          onClick={() => {
            if (sending) return;
            focusNext.current = "delete";
            setAsking(false);
          }}
        >
          {texts.persona.keep}
        </button>
        <button
          type="button"
          className={classes(styles.small, styles.quiet)}
          // Not `disabled`: a disabled button with the focus drops it to the page, and a
          // refusal would leave it there. Taps are ignored while the API has not answered.
          aria-disabled={sending}
          onClick={() => {
            if (sending) return;
            setSending(true);
            remove()
              .then(removed)
              .catch(() => undefined)
              .finally(() => {
                setSending(false);
              });
          }}
        >
          {texts.persona.confirmDelete}
        </button>
      </div>
    </div>
  );
}
