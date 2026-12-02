import type { ReactNode } from "react";

import { errorKind, texts } from "../../shared";
import { FACES, tasteSections, tastesNotice } from "./tastes";
import styles from "./TastesSection.module.css";
import { useRateTaste, useTastes } from "./useTastes";

// Why the faces are off until the pet is born, read with each of them.
const NOTICE_ID = "tastes-notice";
const SUMMARY_ID = "tastes-title";

// «Tus gustos», a section of the Ficha's «Cómo soy yo»: the catalogue by kind, five faces
// per item. Each tap saves at once. It comes folded: the traits matter more for the pet's
// voice, and the list is long. The name of the section is the summary's text, not a heading
// (screen readers drop a heading inside a summary), so the kinds are the headings in it.
export function TastesSection() {
  const tastes = useTastes();
  const rating = useRateTaste();

  const body = ((): ReactNode => {
    if (tastes.data === undefined) {
      if (!tastes.isError) return <p>{texts.loading}</p>;
      return (
        <>
          <p role="alert">{texts.errors[errorKind(tastes.error)]}</p>
          <button type="button" className={styles.retry} onClick={() => void tastes.refetch()}>
            {texts.retry}
          </button>
        </>
      );
    }
    const notice = tastesNotice(tastes.data);
    return (
      <>
        <p className={styles.intro}>{texts.tastes.intro}</p>
        {notice !== null && (
          <p id={NOTICE_ID} className={styles.notice}>
            {notice}
          </p>
        )}
        {rating.failure !== null && <p role="alert">{rating.failure}</p>}
        {/* Always in the page, so what it says once a rating is saved is announced. */}
        <p role="status" className={styles.status}>
          {rating.saved}
        </p>

        {tasteSections(tastes.data.tastes).map((section) => (
          <section key={section.kind} aria-labelledby={`tastes-${section.kind}`} className={styles.section}>
            <h2 id={`tastes-${section.kind}`} className={styles.kind}>
              {section.title}
            </h2>
            <ul className={styles.items}>
              {section.items.map((item) => (
                <li key={item.key} className={styles.item}>
                  <p className={styles.name}>
                    <span aria-hidden="true" className={styles.icon}>
                      {item.icon}
                    </span>
                    {/* The group's name: the item's, without its icon. */}
                    <span id={`taste-${item.key}`}>{item.name}</span>
                  </p>
                  <div role="group" aria-labelledby={`taste-${item.key}`} className={styles.faces}>
                    {FACES.map((face) => (
                      <button
                        key={face.affinity}
                        type="button"
                        className={styles.face}
                        aria-label={face.label}
                        aria-pressed={face.affinity === item.affinity}
                        title={face.label}
                        // Without a pet yet there is nothing to save: the list shows as it will be.
                        disabled={notice !== null}
                        aria-describedby={notice === null ? undefined : NOTICE_ID}
                        onClick={() => {
                          if (face.affinity !== item.affinity) rating.rate({ item_key: item.key, affinity: face.affinity });
                        }}
                      >
                        <span aria-hidden="true">{face.icon}</span>
                      </button>
                    ))}
                  </div>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </>
    );
  })();

  return (
    <details className={styles.details}>
      <summary id={SUMMARY_ID} className={styles.summary}>
        {texts.tastes.title}
      </summary>
      <section aria-labelledby={SUMMARY_ID} className={styles.screen}>
        {body}
      </section>
    </details>
  );
}
