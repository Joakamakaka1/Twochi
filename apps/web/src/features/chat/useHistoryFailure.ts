import { useQueryClient } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";

import { failureText, texts } from "../../shared";
import { messagesKey } from "./chat";

/**
 * What the sheet says when the history could not be read: by the kind of failure (no
 * connection, the server down or slow), or the usual failure. `useChat` says only that the
 * read failed; the error is in the query, which this follows.
 */
export function useHistoryFailure(petId: string): string {
  const queryClient = useQueryClient();
  const cache = queryClient.getQueryCache();
  const error = useSyncExternalStore(
    (onChange) => cache.subscribe(onChange),
    () => queryClient.getQueryState(messagesKey(petId))?.error,
  );
  return failureText(error) ?? texts.failure;
}
