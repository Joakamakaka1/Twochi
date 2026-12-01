import { infiniteQueryOptions, mutationOptions } from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";

import {
  ApiError,
  apiError,
  dropInvisible,
  hasSomethingToRead,
  isAuthFailure,
  isStillWanted,
  LeftBehindError,
  LINE_BREAK,
  retryApiRead,
  texts,
} from "../../shared";
import type { ApiClient, ChatMessage, ChatMessages, Turn, TurnBody } from "../../shared";
import { olderPageParam } from "./history";

/** A message as the person writes it: how long it is and whether it may go. */
export interface Draft {
  count: number;
  over: boolean;
  canSend: boolean;
}

// Line breaks of every system become one LF; a tab, a space.
const BREAKS = /\r\n?/g;

/** The message as the API takes it: its lines kept, what it refuses dropped. */
export function cleanMessageText(text: string): string {
  return dropInvisible(text.replace(BREAKS, LINE_BREAK).replace(/\t/g, " "), LINE_BREAK);
}

/**
 * The draft against the API's limit, counted as the API counts: characters (code points,
 * so an emoji is one) once cleaned and trimmed.
 */
export function draftOf(text: string, max: number): Draft {
  const clean = cleanMessageText(text).trim();
  const count = Array.from(clean).length;
  const over = count > max;
  return { count, over, canSend: hasSomethingToRead(clean) && !over };
}

/** A new message, with a key of its own that every retry of it reuses. */
export function turnRequest(text: string): TurnBody {
  return { client_message_id: crypto.randomUUID(), text: cleanMessageText(text).trim() };
}

// Enough to outlast the API's 60 s, after which a message lost on the way gets the fixed
// phrase instead of another 409: 2 + 4 + 8 + 10 × 5 seconds.
const TURN_RETRIES = 8;

/**
 * A message is sent again, with its same key, when the API may not have it yet (a network
 * failure or a 5xx) or while the first sending is still waiting for the pet (409): a
 * retry gets the stored turn, never a second answer. Any other refusal would get the
 * same answer, and a chat without a voice stays without one.
 */
export function retryTurn(failureCount: number, error: unknown): boolean {
  if (failureCount >= TURN_RETRIES || error instanceof LeftBehindError) return false;
  if (!(error instanceof ApiError)) return true;
  if (error.code === "chat_unavailable") return false;
  return error.status >= 500 || (error.status === 409 && error.code === "turn_in_progress");
}

/** Waits for a pet still answering: 2, 4 and 8 seconds, then 10 each time. */
export function retryTurnDelay(failureCount: number): number {
  return Math.min(2000 * 2 ** failureCount, 10_000);
}

/** What the chat says when a message failed: nothing after an auth failure, as the gate takes over. */
export function chatFailureText(error: unknown): string | null {
  if (error === null || isAuthFailure(error)) return null;
  if (error instanceof ApiError && error.code === "message_too_long") return texts.chat.tooLong;
  if (error instanceof ApiError && error.code === "chat_unavailable") return texts.chat.unavailable;
  return texts.failure;
}

/** One line of the chat: who says it, and a short note under it, or null. A pet's answer
 * brings its id and the mark its person gave it, to mark it or change the mark. */
export interface ChatLine {
  key: string;
  from: "me" | "pet";
  text: string;
  note: string | null;
  answer?: { id: number; feedback: ChatMessage["feedback"] };
}

/**
 * The history as lines, then the message on its way, unless the history already brings
 * it. A message still waiting says so; one the pet never answered too (a fixed phrase is
 * an answer: the API keeps it as the pet's).
 */
export function chatLines(messages: readonly ChatMessage[], sending: TurnBody | null): ChatLine[] {
  const lines: ChatLine[] = messages.map((message, index) =>
    message.role === "user"
      ? { key: String(message.id), from: "me", text: message.text, note: userNote(message, messages[index + 1]) }
      : {
          key: String(message.id),
          from: "pet",
          text: message.text,
          note: null,
          answer: { id: message.id, feedback: message.feedback },
        },
  );
  const listed = messages.some(
    (message) => message.role === "user" && message.status === "pending" && message.text === sending?.text,
  );
  if (sending !== null && !listed) {
    lines.push({ key: `pending-${sending.client_message_id}`, from: "me", text: sending.text, note: null });
  }
  return lines;
}

function userNote(message: ChatMessage, next: ChatMessage | undefined): string | null {
  if (message.status === "pending") return texts.chat.waiting;
  if (message.status === "failed" && next?.role !== "pet") return texts.chat.unanswered;
  return null;
}

// The caller's whole history with the pet they care for, a page at a time.
export const messagesKey = (petId: string) => ["messages", petId] as const;

/** One page of the history: the newest, or the one before the message `before`. */
export async function readMessages(api: ApiClient, petId: string, before?: number): Promise<ChatMessages> {
  const { data, error, response } = await api.GET("/api/pets/{pet_id}/messages", {
    params: { path: { pet_id: petId }, query: { before } },
  });
  if (data === undefined) throw apiError(response.status, error);
  return data;
}

export function messagesQuery(api: ApiClient, petId: string) {
  return infiniteQueryOptions({
    queryKey: messagesKey(petId),
    queryFn: ({ pageParam }) => readMessages(api, petId, pageParam),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: olderPageParam,
    retry: retryApiRead,
  });
}

export async function sendTurn(api: ApiClient, petId: string, body: TurnBody): Promise<Turn> {
  const { data, error, response } = await api.POST("/api/pets/{pet_id}/turns", {
    params: { path: { pet_id: petId } },
    body,
  });
  if (data === undefined) throw apiError(response.status, error);
  return data;
}

const TURN_KEY = ["turn"] as const;

/**
 * Sending a message: the mutation keeps it as its variables, so each retry sends the
 * same key. `onTurn` hears the pet's turn at once; the mutation stays pending until the
 * conversation is read again, so the message sent never blinks out of the sheet.
 */
export function turnMutation(api: ApiClient, petId: string, queryClient: QueryClient, onTurn: (turn: Turn) => void) {
  return mutationOptions({
    mutationKey: TURN_KEY,
    mutationFn: (body: TurnBody) => {
      if (!isStillWanted(queryClient, TURN_KEY, body)) return Promise.reject(new LeftBehindError());
      return sendTurn(api, petId, body);
    },
    retry: retryTurn,
    retryDelay: retryTurnDelay,
    onSuccess: async (turn) => {
      onTurn(turn);
      await queryClient.invalidateQueries({ queryKey: messagesKey(petId) });
    },
  });
}
