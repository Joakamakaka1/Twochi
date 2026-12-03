import { QueryClientProvider, useMutation, useQueryClient } from "@tanstack/react-query";
import { Component, Suspense, useRef } from "react";
import type { ReactNode } from "react";

import {
  AuthGate,
  careActionMutation,
  ChatSheet,
  HomeScreen,
  MemoriesScreen,
  PersonaScreen,
  SignOutButton,
  TastesSection,
  usePetName,
} from "../features";
import type { ChatSlot, MirrorSlot } from "../features";
import { ApiProvider, NoticeProvider, texts, useApi, useCloseOnBack } from "../shared";
import type { Screen } from "../shared";
import styles from "./App.module.css";
import { BottomBar } from "./BottomBar";
import { OfflineNotice } from "./OfflineNotice";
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
  // The buttons of the pet's answers take the care route Casa's own buttons take, with its
  // idempotency and its refusals; Casa shows the pet it leaves.
  const care = useMutation(careActionMutation(useApi(), props.petId, useQueryClient()));
  return <ChatSheet {...props} care={care.mutateAsync} />;
}

// The mirror's chat over the Ficha: the same sheet, with the person's own pet. The server gives
// it the mirror by who they are; it brings no buttons, so it needs no care route. Back closes it.
const mirror: MirrorSlot = (props) => <MirrorThatBackCloses {...props} />;

function MirrorThatBackCloses(props: Parameters<MirrorSlot>[0]) {
  useCloseOnBack(props.onClose);
  return <ChatSheet {...props} petName={texts.mirror.petName} mirror />;
}

// A screen's chunk that fails to load (offline, or a build that has since been replaced) would
// take the whole app down with it: this keeps the failure to that screen. The tabs stay, and a
// reload fetches the current build.
class ChunkBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  override render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div>
        <p role="alert">{texts.failure}</p>
        <button
          type="button"
          onClick={() => {
            window.location.reload();
          }}
        >
          {texts.retry}
        </button>
      </div>
    );
  }
}

// Recuerdos names the pet the person cares for, which Casa reads: composed here, as features never
// read each other's data.
function MemoriesWithNames() {
  return <MemoriesScreen petName={usePetName()} />;
}

// What each screen shows, with «Tus gustos» and the way out inside the Ficha. The Ficha
// loads on its own the first time it opens.
function ScreenView({ screen }: { screen: Screen }) {
  switch (screen) {
    case "home":
      return <HomeScreen chat={chat} />;
    case "persona":
      return (
        <ChunkBoundary>
          <Suspense fallback={<p>{texts.loading}</p>}>
            <PersonaScreen tastes={<TastesSection />} signOut={<SignOutButton />} mirror={mirror} />
          </Suspense>
        </ChunkBoundary>
      );
    case "memories":
      return (
        <ChunkBoundary>
          <Suspense fallback={<p>{texts.loading}</p>}>
            <MemoriesWithNames />
          </Suspense>
        </ChunkBoundary>
      );
  }
}

// The frame around the screens: the name on top (with the «sin conexión» notice) and the tabs
// at the bottom, both pinned.
// Inside the gate, so the next person who signs in does not inherit the one on screen.
function Shell() {
  const main = useRef<HTMLElement>(null);
  const { screen, go } = useNavigation(main);
  return (
    <div className={styles.shell}>
      <header className={styles.header}>
        <p className={styles.brand}>{texts.appName}</p>
        <OfflineNotice />
      </header>
      <main ref={main} className={styles.main}>
        {/* One notice for what a screen saves, which goes with the screen. */}
        <NoticeProvider key={screen}>
          <ScreenView screen={screen} />
        </NoticeProvider>
      </main>
      <BottomBar screen={screen} go={go} />
    </div>
  );
}
