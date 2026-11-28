import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";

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
  // The last turn, when it was a fixed phrase: the API keeps no message for it.
  const [fallback, setFallback] = useState<string | null>(null);
  const heard = useCallback(
    (turn: Turn) => {
      setFallback(turn.fallback ? turn.text : null);
      onTurn(turn);
    },
    [onTurn],
  );
  const options = useMemo(() => turnMutation(api, petId, queryClient, heard), [api, petId, queryClient, heard]);
  const turn = useMutation(options);
  const { mutate } = turn;
  const send = useCallback(
    (text: string, onSent: () => void) => {
      setFallback(null);
      mutate(turnRequest(text), { onSuccess: onSent });
    },
    [mutate],
  );
  return {
    lines: chatLines(messages.data?.messages ?? [], {
      pending: turn.isPending ? turn.variables : null,
      fallback,
    }),
    // Unknown until the conversation is read: nothing is sent before.
    maxLength: messages.data?.message_max_length ?? null,
    loadFailed: messages.isError,
    reload: () => void messages.refetch(),
    send,
    isPending: turn.isPending,
    failure: chatFailureText(turn.error),
  };
}
