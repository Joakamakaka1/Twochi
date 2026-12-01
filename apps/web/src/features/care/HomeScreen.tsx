import { useEffect, useRef } from "react";

import { errorKind, focusHeading, texts } from "../../shared";
import { homeHeadline } from "./home";
import styles from "./HomeScreen.module.css";
import { PetHome } from "./PetHome";
import type { ChatSlot } from "./PetHome";
import { ROOMS } from "./rooms";
import { useHome } from "./useHome";

const NEED_COUNT = 5;
const ACTION_COUNT = 2;

// Casa's shape while it loads: the same boxes in the same places, so what arrives takes
// their place without moving anything. The shapes are hidden from a screen reader, which
// gets the word «Cargando…» once, and the region says it is busy.
function HomeSkeleton() {
  return (
    <div className={styles.skeleton} aria-busy="true">
      <p className={styles.skeletonLabel}>{texts.loading}</p>
      <div className={styles.skeletonStatus} aria-hidden="true">
        <span className={styles.skeletonName} />
        <span className={styles.skeletonChips}>
          <span className={styles.skeletonChip} />
          <span className={styles.skeletonChip} />
          <span className={styles.skeletonBadge} />
        </span>
      </div>
      <div className={styles.skeletonRings} aria-hidden="true">
        {Array.from({ length: NEED_COUNT }, (_, index) => (
          <span key={index} className={styles.skeletonNeed}>
            <span className={styles.skeletonRing} />
            <span className={styles.skeletonNeedName} />
          </span>
        ))}
      </div>
      <div className={styles.skeletonStage} aria-hidden="true" />
      <div className={styles.skeletonCare} aria-hidden="true">
        {Array.from({ length: ACTION_COUNT }, (_, index) => (
          <span key={index} className={styles.skeletonAction} />
        ))}
      </div>
      <div className={styles.skeletonRooms} aria-hidden="true">
        {Array.from({ length: ROOMS.length }, (_, index) => (
          <span key={index} className={styles.skeletonRoom} />
        ))}
      </div>
    </div>
  );
}

// When Casa comes after a failure, the button that was asked to try again is gone with its
// card, and focus would fall to the page: it goes to Casa's heading instead. Only when it fell:
// a person who has gone on elsewhere keeps where they are.
function useFocusOnRecovery(failed: boolean, recovered: boolean) {
  const main = useRef<HTMLElement | null>(null);
  const card = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (failed) main.current = card.current?.closest("main") ?? null;
  }, [failed]);
  useEffect(() => {
    if (!recovered || main.current === null) return;
    const where = main.current;
    main.current = null;
    return document.activeElement === null || document.activeElement === document.body
      ? focusHeading(where)
      : undefined;
  }, [recovered]);
  return card;
}

/** Casa; `chat` draws the chat over it, composed in app as the features never import each other. */
export function HomeScreen({ chat }: { chat?: ChatSlot }) {
  const home = useHome();
  // Query shows a read tried again as loading, not as failed: the card stays until it answers
  // (or while it waits for the network).
  const failed = home.isError || (home.fetchStatus !== "idle" && home.data === undefined && home.errorUpdateCount > 0);
  const card = useFocusOnRecovery(failed, home.data !== undefined);
  if (home.data !== undefined && home.data.pet !== null) {
    // No way into a chat that would not answer, as while the API has no voice.
    return <PetHome pet={home.data.pet} streak={home.data.streak} chat={home.data.chat_available ? chat : undefined} />;
  }
  if (home.data === undefined && !failed) return <HomeSkeleton />;
  return (
    <div ref={card} className={styles.notice}>
      {home.data !== undefined ? (
        <h1 className={styles.title}>{homeHeadline(home.data)}</h1>
      ) : (
        <>
          {home.isError ? <p role="alert">{texts.errors[errorKind(home.error)]}</p> : <p>{texts.loading}</p>}
          <button
            type="button"
            aria-disabled={home.isFetching || undefined}
            onClick={() => {
              if (!home.isFetching) void home.refetch();
            }}
          >
            {texts.retry}
          </button>
        </>
      )}
    </div>
  );
}
