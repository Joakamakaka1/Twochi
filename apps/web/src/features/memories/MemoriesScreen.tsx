import { useEffect, useRef } from "react";

import { focusHeading } from "../../shared";
import { MemoriesView } from "./MemoriesView";
import { useMemoriesState, useShareMemory } from "./useMemories";

// Recuerdos: what the pet the person cares for keeps of what they told it, which they can
// share with their partner or take back, and apart from it what the partner shared with
// their own pet, read only. Forgetting a memory is not here yet.
export function MemoriesScreen() {
  const { state, retry } = useMemoriesState();
  const share = useShareMemory();
  const screen = useRef<HTMLDivElement>(null);
  // When the list comes after a failure, the button that asked to try again is gone with its
  // card, and focus would fall to the page: it goes to the heading instead. Only when it fell:
  // a person who has gone on elsewhere keeps where they are.
  const failed = useRef(false);
  useEffect(() => {
    if (state.kind === "failed") failed.current = true;
    if (state.kind !== "ready" || !failed.current) return;
    failed.current = false;
    const main = screen.current?.closest("main");
    if (main !== null && main !== undefined && (document.activeElement === null || document.activeElement === document.body)) {
      return focusHeading(main);
    }
  }, [state.kind]);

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
