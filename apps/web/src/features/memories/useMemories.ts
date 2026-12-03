import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { RefObject } from "react";

import { errorKind, focusHeading, texts, useApi, useNotice } from "../../shared";
import type { MemoryVisibility } from "../../shared";
import {
  forgetMutation,
  forgottenNotice,
  memoriesQuery,
  visibilityMutation,
  visibilityNotice,
  writeFailure,
} from "./memories";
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
 * Sharing a memory, taking it back and forgetting it, one at a time. What the API stored is said
 * to the app's notice, and `failure` says why the last change did not save, or null. `forgotten`
 * counts the memories forgotten, for the focus: a forgotten memory's card, and the button that
 * had the focus, are gone. `petName` is the pet the person cares for, the one that forgets.
 */
export function useMemoryChanges(petName: string | null) {
  const api = useApi();
  const queryClient = useQueryClient();
  const sharing = useMutation(visibilityMutation(api, queryClient));
  const forgetting = useMutation(forgetMutation(api, queryClient));
  const say = useNotice();
  const [forgotten, setForgotten] = useState(0);
  const { mutate: share, reset: resetSharing } = sharing;
  const { mutate: forget, reset: resetForgetting } = forgetting;
  return {
    change: (id: string, visibility: MemoryVisibility) => {
      say(null);
      resetForgetting();
      share(
        { id, visibility },
        {
          onSuccess: (stored) => {
            say(visibilityNotice(stored.visibility));
          },
        },
      );
    },
    forget: (id: string) => {
      say(null);
      resetSharing();
      forget(
        { id },
        {
          onSuccess: () => {
            say(forgottenNotice(petName));
            setForgotten((count) => count + 1);
          },
        },
      );
    },
    saving: sharing.isPending ? sharing.variables.id : forgetting.isPending ? forgetting.variables.id : null,
    forgotten,
    failure: writeFailure(forgetting.error ?? sharing.error),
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
 * its card), when a change was refused because the memory is no longer there (the list is
 * read again and its card goes, with the button that had focus), and when a memory was
 * forgotten (its card goes, with the button that was asked to confirm).
 */
export function useFocusOnChanges(
  screen: RefObject<HTMLElement | null>,
  state: MemoriesState,
  failure: string | null,
  forgotten: number,
) {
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

  // Only a memory forgotten since the last time moves the focus, never the first render.
  const seen = useRef(forgotten);
  useEffect(() => {
    if (forgotten === seen.current) return;
    seen.current = forgotten;
    const main = screen.current?.closest("main");
    if (main && focusFell()) return focusHeading(main);
  }, [forgotten, screen]);
}
