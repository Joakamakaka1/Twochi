import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";

import { useApi } from "../../shared";
import type { Turn } from "../../shared";
import { chatFailureText, chatLines, messagesKey, messagesQuery, turnMutation, turnRequest } from "./chat";
import { feedbackMutation } from "./feedback";
import { historyMessages } from "./history";
import { askedAfterHistory } from "./proposals";
import { reduceMessage, thinking } from "./turnStream";
import type { TurnEvent } from "./turnStream";

/**
 * The chat with the pet the caller cares for: the whole history as lines, the API's
 * limits, how to send, how to read the older lines and how to mark an answer. `onTurn`
 * hears the pet's turn to play its clip: first its emotion and clip, as soon as the pet starts to answer,
 * and the turn itself if that is another clip.
 *
 * The answer comes by parts: while it does, its line grows with what the pet has said so far, and
 * «está pensando» shows only until the first words.
 */
export function useChat(petId: string, onTurn: (turn: Turn) => void) {
  const api = useApi();
  const queryClient = useQueryClient();
  const messages = useInfiniteQuery(messagesQuery(api, petId));
  const [streaming, setStreaming] = useState(thinking);
  // null: a new attempt, with nothing said yet.
  const onStream = useCallback((event: TurnEvent | null) => {
    setStreaming((state) => (event === null ? thinking : reduceMessage(state, event)));
  }, []);
  const options = useMemo(
    () => turnMutation(api, petId, queryClient, onTurn, onStream),
    [api, petId, queryClient, onTurn, onStream],
  );
  const turn = useMutation(options);
  const { mutate } = turn;
  const mark = useMutation(feedbackMutation(api, petId, queryClient));
  const { fetchNextPage } = messages;
  const send = useCallback(
    (text: string, onFailed: () => void) => {
      mutate(turnRequest(text), { onError: onFailed });
    },
    [mutate],
  );
  const history = historyMessages(messages.data?.pages);
  return {
    lines: chatLines(
      history,
      turn.isPending ? turn.variables : null,
      turn.isPending ? streaming.text : null,
    ),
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
    // Waiting for the first words of the pet's answer: nothing of it is shown yet.
    thinking: turn.isPending && streaming.text === "",
    failure: chatFailureText(turn.error),
    // The buttons of the last answer, under it, until the next message goes (even one that
    // fails). They come with the history, which is read again after each turn (also one
    // recovered by its key, which brings none of its own) and each time the sheet opens, and
    // which keeps the used ones.
    asked: turn.isPending || turn.isError ? null : askedAfterHistory(history),
    // Reads the history again, for the buttons to follow what the care route just did.
    reread: () => {
      void queryClient.invalidateQueries({ queryKey: messagesKey(petId) });
    },
  };
}
