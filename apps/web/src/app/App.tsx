import { QueryClientProvider } from "@tanstack/react-query";
import { Suspense, useRef } from "react";

import { AuthGate, ChatSheet, HomeScreen, PersonaScreen, SignOutButton, TastesSection } from "../features";
import type { ChatSlot } from "../features";
import { ApiProvider, texts, useCloseOnBack } from "../shared";
import type { Screen } from "../shared";
import styles from "./App.module.css";
import { BottomBar } from "./BottomBar";
import { useNavigation } from "./useNavigation";
import type { Wiring } from "./wiring";

export function App({ wiring }: { wiring: Wiring }) {
  return (
    <QueryClientProvider client={wiring.queryClient}>
      <ApiProvider api={wiring.api}>
        <AuthGate auth={wiring.auth}>
          <Shell />
        </AuthGate>
      </ApiProvider>
    </QueryClientProvider>
  );
}

// The chat over Casa: a feature of its own, drawn by Casa where it belongs. Back closes it
// instead of leaving Casa.
const chat: ChatSlot = (props) => <ChatThatBackCloses {...props} />;

function ChatThatBackCloses(props: Parameters<ChatSlot>[0]) {
  useCloseOnBack(props.onClose);
  return <ChatSheet {...props} />;
}

// What each screen shows, with «Tus gustos» and the way out inside the Ficha. The Ficha
// loads on its own the first time it opens.
function Current({ screen }: { screen: Screen }) {
  switch (screen) {
    case "home":
      return <HomeScreen chat={chat} />;
    case "persona":
      return (
        <Suspense fallback={<p>{texts.loading}</p>}>
          <PersonaScreen tastes={<TastesSection />} signOut={<SignOutButton />} />
        </Suspense>
      );
  }
}

// The frame around the screens: the name on top and the tabs at the bottom, both pinned.
// Inside the gate, so the next person who signs in does not inherit the one on screen.
function Shell() {
  const main = useRef<HTMLElement>(null);
  const { screen, go } = useNavigation(main);
  return (
    <div className={styles.shell}>
      <header className={styles.header}>
        <p className={styles.brand}>{texts.appName}</p>
      </header>
      <main ref={main} className={styles.main}>
        <Current screen={screen} />
      </main>
      <BottomBar screen={screen} go={go} />
    </div>
  );
}
