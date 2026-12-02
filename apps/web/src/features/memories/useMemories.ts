import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { errorKind, texts, useApi } from "../../shared";
import type { MemoryVisibility } from "../../shared";
import { memoriesQuery, visibilityMutation, visibilityNotice, writeFailure } from "./memories";
import type { MemoriesState } from "./MemoriesView";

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
