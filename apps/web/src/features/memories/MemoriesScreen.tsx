import { useRef } from "react";

import { MemoriesView } from "./MemoriesView";
import { useFocusOnChanges, useMemoriesState, useMemoryChanges } from "./useMemories";

// Recuerdos: what the pet the person cares for keeps of what they told it, which they can
// share with their partner, take back or ask the pet to forget, and apart from it what the
// partner shared with their own pet, read only.
export function MemoriesScreen() {
  const { state, retry } = useMemoriesState();
  const changes = useMemoryChanges();
  const screen = useRef<HTMLDivElement>(null);
  useFocusOnChanges(screen, state, changes.failure, changes.forgotten);

  return (
    <div ref={screen}>
      <MemoriesView
        state={state}
        saving={changes.saving}
        notice={changes.notice}
        failure={changes.failure}
        onToggle={changes.change}
        onForget={changes.forget}
        onRetry={retry}
      />
    </div>
  );
}
