import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo } from "react";

import { useApi } from "../../shared";
import type { Turn } from "../../shared";
import { chatFailureText, chatLines, messagesQuery, turnMutation, turnRequest } from "./chat";

/**
 * The chat with the pet the caller cares for: its lines, the API's length limit and how
 * to send. `onTurn` hears each turn of the pet, to play its clip.
 */
export function useChat(petId: string, onTurn: (turn: Turn) => void) {
  const api = useApi();
  const queryClient = useQueryClient();
  const messages = useQuery(messagesQuery(api, petId));
  const options = useMemo(() => turnMutation(api, petId, queryClient, onTurn), [api, petId, queryClient, onTurn]);
  const turn = useMutation(options);
  const { mutate } = turn;
  const send = useCallback(
    (text: string, onSent: () => void) => {
      mutate(turnRequest(text), { onSuccess: onSent });
    },
    [mutate],
  );
  return {
    lines: chatLines(messages.data?.messages ?? [], turn.isPending ? turn.variables : null),
    // The conversation is still being read: no «escribe algo» before knowing.
    loading: messages.isPending,
    // Unknown until the conversation is read: nothing is sent before.
    maxLength: messages.data?.message_max_length ?? null,
    loadFailed: messages.isError,
    reload: () => void messages.refetch(),
    send,
    isPending: turn.isPending,
    failure: chatFailureText(turn.error),
  };
}
