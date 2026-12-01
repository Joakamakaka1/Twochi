import { infiniteQueryOptions, mutationOptions } from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";

import {
  ApiError,
  apiError,
  dropInvisible,
  errorKind,
  hasSomethingToRead,
  isAuthFailure,
  isStillWanted,
  LeftBehindError,
  LINE_BREAK,
  NetworkError,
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

// How long one attempt may wait for the API: its own budget for the pet's voice is 25 s, and
// after it the turn is a fixed phrase, so a longer wait is a lost connection, not a pet thinking.
const TURN_TIMEOUT_MS = 30_000;

// A failure on the server's side (a lost connection, a 5xx) is tried again twice, after 1 s
// and 2 s: a person told «sin respuesta» in about three seconds, not in a minute.
const SERVER_RETRIES = 2;

// A pet still answering the first sending (409) is waited for until the API's claim on it goes
// stale (60 s), after which the retry gets the fixed phrase: 2 + 4 + 8 + 5 × 10 seconds.
const IN_PROGRESS_RETRIES = 8;

function turnInProgress(error: unknown): boolean {
  return error instanceof ApiError && error.status === 409 && error.code === "turn_in_progress";
}

/**
 * A message is sent again, with its same key, when the API may not have it yet (the
 * server unreachable, or a 5xx) or while the first sending is still waiting for the pet
 * (409): a retry gets the stored turn, never a second answer. Not with no network, nor
 * after an attempt waited out its whole timeout (the person is told, and the history shows
 * whether the message arrived); and any other refusal would get the same answer, so a chat
 * without a voice stays without one.
 */
export function retryTurn(failureCount: number, error: unknown): boolean {
  if (turnInProgress(error)) return failureCount < IN_PROGRESS_RETRIES;
  if (failureCount >= SERVER_RETRIES) return false;
  if (error instanceof NetworkError) return error.kind === "server" && !error.timedOut;
  return error instanceof ApiError && error.code !== "chat_unavailable" && error.status >= 500;
}

/** Waits to send again: 1 s then 2 s after a failure, but 2, 4, 8 and then 10 s for a pet still answering. */
export function retryTurnDelay(failureCount: number, error: unknown): number {
  if (turnInProgress(error)) return Math.min(2000 * 2 ** failureCount, 10_000);
  return 1000 * 2 ** failureCount;
}

/**
 * Whether the message may have reached the API even though the person got an error: the wait
 * ran out, or a gateway or the API itself failed once it had it. After a refused connection
 * it cannot have.
 */
export function mayHaveArrived(error: unknown): boolean {
  if (error instanceof NetworkError) return error.timedOut;
  return error instanceof ApiError && error.status >= 500;
}

/** What the chat says when a message failed: nothing after an auth failure, as the gate takes over. */
export function chatFailureText(error: unknown): string | null {
  if (error === null || isAuthFailure(error)) return null;
  if (error instanceof ApiError && error.code === "message_too_long") return texts.chat.tooLong;
  if (error instanceof ApiError && error.code === "chat_unavailable") return texts.chat.unavailable;
  const kind = errorKind(error);
  return kind === "api" ? texts.failure : texts.chat.errors[kind];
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

export async function sendTurn(
  api: ApiClient,
  petId: string,
  body: TurnBody,
  timeoutMs: number = TURN_TIMEOUT_MS,
): Promise<Turn> {
  // A timer of our own rather than AbortSignal.timeout, which Safari before 16.4 lacks. It aborts
  // the request and also rejects by itself: a Request made from another one follows its signal
  // only weakly in Node, so the abort alone cannot be counted on to reach a request in flight.
  const wait = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const expired = new Promise<never>((_resolve, reject) => {
    timer = setTimeout(() => {
      wait.abort(new DOMException("The turn got no answer in time", "TimeoutError"));
      reject(new NetworkError("server", true));
    }, timeoutMs);
  });
  try {
    const { data, error, response } = await Promise.race([
      api.POST("/api/pets/{pet_id}/turns", {
        params: { path: { pet_id: petId } },
        body,
        signal: wait.signal,
      }),
      expired,
    ]);
    if (data === undefined) throw apiError(response.status, error);
    return data;
  } finally {
    clearTimeout(timer);
  }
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
    // With no network the send fails at once and says so, instead of waiting paused for a network
    // that may not come while the person looks at «está pensando».
    networkMode: "always",
    mutationFn: (body: TurnBody) => {
      if (!isStillWanted(queryClient, TURN_KEY, body)) return Promise.reject(new LeftBehindError());
      return sendTurn(api, petId, body);
    },
    retry: retryTurn,
    retryDelay: retryTurnDelay,
    // The history says whether it arrived, which the error text cannot.
    onError: (error) => {
      if (mayHaveArrived(error)) void queryClient.invalidateQueries({ queryKey: messagesKey(petId) });
    },
    onSuccess: async (turn) => {
      onTurn(turn);
      await queryClient.invalidateQueries({ queryKey: messagesKey(petId) });
    },
  });
}
