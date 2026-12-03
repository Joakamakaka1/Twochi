import { useRef } from "react";

import { MemoriesView } from "./MemoriesView";
import { useFocusOnChanges, useMemoriesState, useMemoryChanges } from "./useMemories";

// Recuerdos: what the pet the person cares for keeps of what they told it, which they can
// share with their partner, take back or ask the pet to forget, and apart from it what the
// partner shared with their own pet, read only. `petName` is the pet the person cares for, composed
// by app (a feature never reads another's data), or null while it is not known.
export function MemoriesScreen({ petName }: { petName: string | null }) {
  const { state, retry } = useMemoriesState();
  const changes = useMemoryChanges(petName);
  const screen = useRef<HTMLDivElement>(null);
  useFocusOnChanges(screen, state, changes.failure, changes.forgotten);

  return (
    <div ref={screen}>
      <MemoriesView
        state={state}
        petName={petName}
        saving={changes.saving}
        failure={changes.failure}
        onToggle={changes.change}
        onForget={changes.forget}
        onRetry={retry}
      />
    </div>
  );
}
