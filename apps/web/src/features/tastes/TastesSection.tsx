import { texts } from "../../shared";
import { FACES, tasteSections, tastesNotice } from "./tastes";
import styles from "./TastesSection.module.css";
import { useRateTaste, useTastes } from "./useTastes";

// Why the faces are off until the pet is born, read with each of them.
const NOTICE_ID = "tastes-notice";

// «Tus gustos», a section of the Ficha's «Cómo soy yo»: the catalogue by kind, five faces
// per item. Each tap saves at once.
export function TastesSection() {
  const tastes = useTastes();
  const rating = useRateTaste();

  if (tastes.data === undefined) {
    if (!tastes.isError) return <p>{texts.loading}</p>;
    return (
      <>
        <p role="alert">{texts.failure}</p>
        <button type="button" onClick={() => void tastes.refetch()}>
          {texts.retry}
        </button>
      </>
    );
  }

  const notice = tastesNotice(tastes.data);
  return (
    <section aria-labelledby="tastes-title" className={styles.screen}>
      <h2 id="tastes-title">{texts.tastes.title}</h2>
      <p className={styles.intro}>{texts.tastes.intro}</p>
      {notice !== null && (
        <p id={NOTICE_ID} className={styles.notice}>
          {notice}
        </p>
      )}
      {rating.failed && <p role="alert">{texts.failure}</p>}

      {tasteSections(tastes.data.tastes).map((section) => (
        <section key={section.kind} aria-labelledby={`tastes-${section.kind}`} className={styles.section}>
          <h3 id={`tastes-${section.kind}`} className={styles.kind}>
            {section.title}
          </h3>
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
    </section>
  );
}
