import { useEffect, useRef } from "react";

import { focusHeading } from "../../shared";
import { MemoriesView } from "./MemoriesView";
import { useMemoriesState, useShareMemory } from "./useMemories";

// Whether focus fell to the page, as when the button that had it is gone: only then does it
// move; a person who has gone on elsewhere keeps where they are.
function focusFell(): boolean {
  return document.activeElement === null || document.activeElement === document.body;
}

// Recuerdos: what the pet the person cares for keeps of what they told it, which they can
// share with their partner or take back, and apart from it what the partner shared with
// their own pet, read only. Forgetting a memory is not here yet.
export function MemoriesScreen() {
  const { state, retry } = useMemoriesState();
  const share = useShareMemory();
  const screen = useRef<HTMLDivElement>(null);

  // When the list comes after a failure, the button that asked to try again is gone with its
  // card, and focus would fall to the page: it goes to the heading instead.
  const failed = useRef(false);
  useEffect(() => {
    if (state.kind === "failed") failed.current = true;
    if (state.kind !== "ready" || !failed.current) return;
    failed.current = false;
    const main = screen.current?.closest("main");
    if (main && focusFell()) return focusHeading(main);
  }, [state.kind]);

  // A change refused because the memory is no longer there: the list is read again and its
  // card goes, with the button that had focus. The heading is where the alert is.
  const memories = state.kind === "ready" ? state.memories : null;
  useEffect(() => {
    if (share.failure === null) return;
    const main = screen.current?.closest("main");
    if (main && focusFell()) return focusHeading(main);
  }, [share.failure, memories]);

  return (
    <div ref={screen}>
      <MemoriesView
        state={state}
        saving={share.saving}
        notice={share.notice}
        failure={share.failure}
        onToggle={share.change}
        onRetry={retry}
      />
    </div>
  );
}
