import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo } from "react";

import { useApi } from "../../shared";
import type { Turn } from "../../shared";
import { chatFailureText, chatLines, messagesQuery, turnMutation, turnRequest } from "./chat";
import { feedbackMutation } from "./feedback";
import { historyMessages } from "./history";

/**
 * The chat with the pet the caller cares for: the whole history as lines, the API's
 * limits, how to send, how to read the older lines and how to mark an answer. `onTurn`
 * hears each turn of the pet, to play its clip.
 */
export function useChat(petId: string, onTurn: (turn: Turn) => void) {
  const api = useApi();
  const queryClient = useQueryClient();
  const messages = useInfiniteQuery(messagesQuery(api, petId));
  const options = useMemo(() => turnMutation(api, petId, queryClient, onTurn), [api, petId, queryClient, onTurn]);
  const turn = useMutation(options);
  const { mutate } = turn;
  const mark = useMutation(feedbackMutation(api, petId, queryClient));
  const { fetchNextPage } = messages;
  const send = useCallback(
    (text: string, onSent: () => void) => {
      mutate(turnRequest(text), { onSuccess: onSent });
    },
    [mutate],
  );
  return {
    lines: chatLines(historyMessages(messages.data?.pages), turn.isPending ? turn.variables : null),
    // The history is still being read: no «escribe algo» before knowing.
    loading: messages.isPending,
    // Unknown until the history is read: nothing is sent before.
    maxLength: messages.data?.pages[0]?.message_max_length ?? null,
    noteMaxLength: messages.data?.pages[0]?.note_max_length ?? null,
    loadFailed: messages.isError && !messages.isFetchNextPageError,
    reload: () => void messages.refetch(),
    hasOlder: messages.hasNextPage,
    loadingOlder: messages.isFetchingNextPage,
    olderFailed: messages.isFetchNextPageError,
    loadOlder: () => void fetchNextPage(),
    mark: mark.mutateAsync,
    send,
    isPending: turn.isPending,
    failure: chatFailureText(turn.error),
    // The buttons of the last answer, under it, until the next message goes: `turnKey`
    // names that turn, so a button tapped for one is never shown tapped for the next.
    asked:
      turn.isSuccess
        ? { turnKey: turn.variables.client_message_id, proposals: turn.data.proposed_actions }
        : null,
  };
}
