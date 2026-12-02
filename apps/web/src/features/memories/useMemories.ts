import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { RefObject } from "react";

import { errorKind, focusHeading, texts, useApi } from "../../shared";
import type { MemoryVisibility } from "../../shared";
import { memoriesQuery, visibilityMutation, visibilityNotice, writeFailure } from "./memories";
import type { MemoriesState } from "./memories";

/** The screen's reading: the memories, or why there are none yet. */
export function useMemoriesState(): { state: MemoriesState; retry: () => void } {
  const memories = useQuery(memoriesQuery(useApi()));
  // Query shows a read tried again as loading, not as failed: the failure stays until it answers.
  const failed =
    memories.isError || (memories.fetchStatus !== "idle" && memories.data === undefined && memories.errorUpdateCount > 0);
  const state: MemoriesState =
    memories.data !== undefined
      ? { kind: "ready", memories: memories.data }
      : failed
        ? {
            kind: "failed",
            message: memories.isError ? texts.errors[errorKind(memories.error)] : texts.errors.api,
            retrying: memories.isFetching,
          }
        : { kind: "loading" };
  return {
    state,
    retry: () => void memories.refetch(),
  };
}

/**
 * Sharing a memory and taking it back, one at a time. `notice` is what the API stored, for the
 * status region, and `failure` says why the last change did not save, or null.
 */
export function useShareMemory() {
  const mutation = useMutation(visibilityMutation(useApi(), useQueryClient()));
  const [notice, setNotice] = useState<string | null>(null);
  const { mutate } = mutation;
  return {
    change: (id: string, visibility: MemoryVisibility) => {
      setNotice(null);
      mutate(
        { id, visibility },
        {
          onSuccess: (stored) => {
            setNotice(visibilityNotice(stored.visibility));
          },
        },
      );
    },
    saving: mutation.isPending ? mutation.variables.id : null,
    notice,
    failure: writeFailure(mutation.error),
  };
}

// Whether focus fell to the page, as when the button that had it is gone: only then does it
// move; a person who has gone on elsewhere keeps where they are.
function focusFell(): boolean {
  return document.activeElement === null || document.activeElement === document.body;
}

/**
 * Where focus goes when the content changes under the person, to the screen's heading inside
 * `main`: when the list comes after a failure (the button that asked to try again is gone with
 * its card), and when a change was refused because the memory is no longer there (the list is
 * read again and its card goes, with the button that had focus).
 */
export function useFocusOnChanges(screen: RefObject<HTMLElement | null>, state: MemoriesState, failure: string | null) {
  const failed = useRef(false);
  useEffect(() => {
    if (state.kind === "failed") failed.current = true;
    if (state.kind !== "ready" || !failed.current) return;
    failed.current = false;
    const main = screen.current?.closest("main");
    if (main && focusFell()) return focusHeading(main);
  }, [state.kind, screen]);

  const memories = state.kind === "ready" ? state.memories : null;
  useEffect(() => {
    if (failure === null) return;
    const main = screen.current?.closest("main");
    if (main && focusFell()) return focusHeading(main);
  }, [failure, memories, screen]);
}
