import { mutationOptions } from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";

import { apiError, hasSomethingToRead } from "../../shared";
import type { ApiClient, ChatMessage } from "../../shared";
import { cleanMessageText, messagesKey } from "./chat";

/** What a person says of a pet's answer, and the mark they gave it. */
export type MessageFeedback = NonNullable<ChatMessage["feedback"]>;
export type Verdict = MessageFeedback["verdict"];

/** A mark as the API takes it: the note is left out when it has nothing to read. */
export interface FeedbackBody {
  verdict: Verdict;
  note?: string;
}

/** A note as the person writes it: how long it is and whether it may be saved. */
export interface NoteDraft {
  count: number;
  over: boolean;
  canSave: boolean;
}

/**
 * The note against the API's limit, counted as the API counts: characters (code points,
 * so an emoji is one) once cleaned and trimmed. It may be empty: the note is optional.
 */
export function noteDraft(text: string, max: number): NoteDraft {
  const count = Array.from(cleanMessageText(text).trim()).length;
  const over = count > max;
  return { count, over, canSave: !over };
}

/** The mark as the API takes it: the note trimmed, its lines kept and what the API refuses dropped. */
export function feedbackBody(verdict: Verdict, note: string): FeedbackBody {
  const clean = cleanMessageText(note).trim();
  return hasSomethingToRead(clean) ? { verdict, note: clean } : { verdict };
}

/** A mark to send: which answer, and what is said of it. */
export interface Mark {
  messageId: number;
  body: FeedbackBody;
}

export async function sendFeedback(api: ApiClient, mark: Mark): Promise<MessageFeedback> {
  const { data, error, response } = await api.POST("/api/messages/{message_id}/feedback", {
    params: { path: { message_id: mark.messageId } },
    body: mark.body,
  });
  if (data === undefined) throw apiError(response.status, error);
  return data;
}

/**
 * Marking an answer: the API keeps one mark per answer, so marking again, even a retry,
 * only replaces it. The history is read again so the answer shows the mark it has.
 */
export function feedbackMutation(api: ApiClient, petId: string, queryClient: QueryClient) {
  return mutationOptions({
    mutationFn: (mark: Mark) => sendFeedback(api, mark),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: messagesKey(petId) });
    },
  });
}
