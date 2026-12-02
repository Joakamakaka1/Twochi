import { useRef } from "react";

import { MemoriesView } from "./MemoriesView";
import { useFocusOnChanges, useMemoriesState, useShareMemory } from "./useMemories";

// Recuerdos: what the pet the person cares for keeps of what they told it, which they can
// share with their partner or take back, and apart from it what the partner shared with
// their own pet, read only. Forgetting a memory is not here yet.
export function MemoriesScreen() {
  const { state, retry } = useMemoriesState();
  const share = useShareMemory();
  const screen = useRef<HTMLDivElement>(null);
  useFocusOnChanges(screen, state, share.failure);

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
