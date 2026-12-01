import { texts } from "../../shared";
import { homeHeadline } from "./home";
import styles from "./HomeScreen.module.css";
import { PetHome } from "./PetHome";
import type { ChatSlot } from "./PetHome";
import { useHome } from "./useHome";

/** Casa; `chat` draws the chat over it, composed in app as the features never import each other. */
export function HomeScreen({ chat }: { chat?: ChatSlot }) {
  const home = useHome();
  if (home.data !== undefined && home.data.pet !== null) {
    // No way into a chat that would not answer, as while the API has no voice.
    return <PetHome pet={home.data.pet} streak={home.data.streak} chat={home.data.chat_available ? chat : undefined} />;
  }
  return (
    <div className={styles.notice}>
      {home.data !== undefined ? (
        <h1 className={styles.title}>{homeHeadline(home.data)}</h1>
      ) : !home.isError ? (
        <p>{texts.loading}</p>
      ) : (
        <>
          <p role="alert">{texts.failure}</p>
          <button type="button" onClick={() => void home.refetch()}>
            {texts.retry}
          </button>
        </>
      )}
    </div>
  );
}
