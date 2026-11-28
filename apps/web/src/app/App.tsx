import { QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";

import { AuthGate, ChatSheet, HomeScreen, PersonaScreen, SignOutButton, TastesSection } from "../features";
import type { ChatSlot } from "../features";
import { ApiProvider, texts } from "../shared";
import styles from "./App.module.css";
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

// The chat over Casa: a feature of its own, drawn by Casa where it belongs.
const chat: ChatSlot = (props) => <ChatSheet {...props} />;

// The two screens of the app: Casa and the Ficha, with «Tus gustos» inside it. Plain
// state, no router: inside the gate, so the next person who signs in starts in Casa.
type View = "home" | "persona";

function Shell() {
  const [view, setView] = useState<View>("home");
  return (
    <div className={styles.shell}>
      <header className={styles.header}>
        <p className={styles.brand}>{texts.appName}</p>
        <div className={styles.actions}>
          <button
            type="button"
            className={styles.switch}
            onClick={() => {
              setView(view === "home" ? "persona" : "home");
            }}
          >
            {view === "home" ? texts.persona.open : texts.persona.backHome}
          </button>
          <SignOutButton />
        </div>
      </header>
      <main className={styles.main}>
        {view === "home" ? <HomeScreen chat={chat} /> : <PersonaScreen tastes={<TastesSection />} />}
      </main>
    </div>
  );
}
