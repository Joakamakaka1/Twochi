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
import type { Animation, ApiClient, ChatMessage, ChatMessages, Turn, TurnBody } from "../../shared";
import { olderPageParam } from "./history";
import { parseSse } from "./sse";
import { isTurn, readTurnEvent, turnFromExchange } from "./turnStream";
import type { TurnEvent } from "./turnStream";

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
// With the stream it is the whole turn's wait, from sending to the end; between two events the
// stream has its own, shorter one.
const TURN_TIMEOUT_MS = 30_000;

// The API says it is still there every 10 s while the pet thinks (a comment, or an event). Past
// this much silence the connection is taken as cut, and the answer is asked for by its message's
// key: the server keeps answering whether anyone listens or not.
const STREAM_IDLE_MS = 15_000;

// A turn cut before its end is asked for by the key of its message after each of these waits (about
// 25 s in all, the API's budget for the whole turn); the pet may still be answering.
const RECOVER_DELAYS_MS: readonly number[] = [1000, 1500, 2000, 3000, 3000, 4000, 5000, 5000];
// One of those questions to the API may not wait longer than this.
const RECOVER_REQUEST_MS = 10_000;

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
  /** The pet is still writing this line: it is not an answer yet, and it is not announced. */
  writing?: true;
}

/**
 * The history as lines, then the message on its way, unless the history already brings
 * it. A message still waiting says so; one the pet never answered too (a fixed phrase is
 * an answer: the API keeps it as the pet's). While the pet writes its answer, `writing` is what it
 * has said so far, as its line.
 */
export function chatLines(
  messages: readonly ChatMessage[],
  sending: TurnBody | null,
  writing: string | null = null,
): ChatLine[] {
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
  // What the pet has written so far, until the history brings its answer (the turn ended and was
  // read again, but the sending is not over yet).
  const last = messages.at(-1);
  const kept = last?.role === "pet" && last.text === writing;
  if (sending !== null && writing !== null && writing !== "" && !kept) {
    lines.push({ key: `writing-${sending.client_message_id}`, from: "pet", text: writing, note: null, writing: true });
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

/**
 * Runs `run` with a signal, and gives up after `timeoutMs`: the signal aborts the request and the
 * wait rejects as the server being too slow.
 */
async function withDeadline<T>(timeoutMs: number, run: (signal: AbortSignal) => Promise<T>): Promise<T> {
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
    return await Promise.race([run(wait.signal), expired]);
  } finally {
    clearTimeout(timer);
  }
}

/** What a caller of `sendTurn` may listen to or tune; its defaults are the app's. */
export interface TurnListen {
  /** Each event of the pet's turn as it arrives: its emotion and clip, its text, and how it ends. */
  onEvent?: (event: TurnEvent) => void;
  /** How long the stream may stay silent before it is taken as cut. */
  idleMs?: number;
  /** The waits before each time a cut turn is asked for by its key; their count is the tries. */
  recoverDelaysMs?: readonly number[];
}

/**
 * Sends a message and gives the pet's turn. The API answers by events (the pet reacts, then its
 * text grows, then the turn): `listen.onEvent` hears them. A turn it answers in JSON is read as
 * ever. If the stream is cut before its end, the answer is asked for by the key of the message,
 * as the API keeps answering for whoever left.
 */
export async function sendTurn(
  api: ApiClient,
  petId: string,
  body: TurnBody,
  timeoutMs: number = TURN_TIMEOUT_MS,
  listen: TurnListen = {},
): Promise<Turn> {
  const turn = await withDeadline(timeoutMs, (signal) => readTurn(api, petId, body, signal, listen));
  if (turn !== null) return turn;
  return await recoverTurn(api, petId, body.client_message_id, listen.recoverDelaysMs ?? RECOVER_DELAYS_MS);
}

// The turn the API sends, or null when the stream ended without saying how the turn ended.
async function readTurn(
  api: ApiClient,
  petId: string,
  body: TurnBody,
  signal: AbortSignal,
  listen: TurnListen,
): Promise<Turn | null> {
  const { data, error, response } = await api.POST("/api/pets/{pet_id}/turns", {
    params: { path: { pet_id: petId } },
    body,
    signal,
    headers: { Accept: "text/event-stream, application/json;q=0.5" },
    parseAs: "stream",
  });
  if (!response.ok) throw apiError(response.status, error);
  if (!(response.headers.get("content-type") ?? "").includes("text/event-stream")) {
    // The turn in JSON: no events, the whole of it at once.
    const turn: unknown = await response.json();
    if (!isTurn(turn)) throw new ApiError(response.status);
    return turn;
  }
  if (data === undefined || data === null) return null;
  return await readEvents(data, signal, listen);
}

// Reads the events until the turn ends; null if the stream ends, goes quiet or breaks first.
async function readEvents(
  stream: ReadableStream<Uint8Array>,
  signal: AbortSignal,
  listen: TurnListen,
): Promise<Turn | null> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  const idleMs = listen.idleMs ?? STREAM_IDLE_MS;
  let rest = "";
  try {
    for (;;) {
      const chunk = await readWithin(reader, idleMs);
      if (chunk === "idle" || chunk.done) return null;
      // Any bytes, a heartbeat included, show the line alive; only events say something.
      const parsed = parseSse(rest, decoder.decode(chunk.value, { stream: true }));
      rest = parsed.rest;
      for (const sse of parsed.events) {
        const event = readTurnEvent(sse);
        if (event === null) continue;
        listen.onEvent?.(event);
        if (event.kind === "end" || event.kind === "replace") return event.turn;
      }
    }
  } catch (cause) {
    // Our own wait running out is the caller's to report; a connection that broke mid-body is a cut.
    if (signal.aborted) throw cause;
    return null;
  } finally {
    void reader.cancel().catch(() => undefined);
  }
}

// The next chunk of the stream, or "idle" if none comes in `idleMs`.
async function readWithin(
  reader: ReadableStreamDefaultReader<Uint8Array>,
  idleMs: number,
): Promise<ReadableStreamReadResult<Uint8Array> | "idle"> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const quiet = new Promise<"idle">((resolve) => {
    timer = setTimeout(() => {
      resolve("idle");
    }, idleMs);
  });
  try {
    return await Promise.race([reader.read(), quiet]);
  } finally {
    clearTimeout(timer);
  }
}

/**
 * The turn of a message the stream was cut on, asked for by its key. The API goes on answering
 * whoever left, so the pet may still be answering: it is asked again after each wait, and a pet
 * that never answers in that time is the server being slow. A message the API never got (404) is
 * a lost connection, and the message is sent again with its same key.
 */
async function recoverTurn(
  api: ApiClient,
  petId: string,
  clientMessageId: string,
  delaysMs: readonly number[],
): Promise<Turn> {
  for (const delay of delaysMs) {
    await new Promise((resolve) => setTimeout(resolve, delay));
    const { data, error, response } = await withDeadline(RECOVER_REQUEST_MS, (signal) =>
      api.GET("/api/pets/{pet_id}/messages/{client_message_id}", {
        params: { path: { pet_id: petId, client_message_id: clientMessageId } },
        signal,
      }),
    );
    if (data === undefined) {
      if (response.status === 404) throw new NetworkError("server");
      throw apiError(response.status, error);
    }
    const turn = turnFromExchange(data);
    if (turn !== null) return turn;
  }
  throw new NetworkError("server", true);
}

const TURN_KEY = ["turn"] as const;

/**
 * Sending a message: the mutation keeps it as its variables, so each retry sends the
 * same key. `onTurn` hears the pet's turn at once; the mutation stays pending until the
 * conversation is read again, so the message sent never blinks out of the sheet.
 */
export function turnMutation(
  api: ApiClient,
  petId: string,
  queryClient: QueryClient,
  onTurn: (turn: Turn) => void,
  // Each event of the turn as it arrives, and null when an attempt starts: nothing is shown yet.
  onStream: (event: TurnEvent | null) => void = () => undefined,
) {
  // The clip already played for this attempt's turn: the pet reacts with its emotion and clip, before its
  // sentence is over, and the turn that ends it does not play the same clip again.
  let played: Animation | null = null;
  return mutationOptions({
    mutationKey: TURN_KEY,
    // With no network the send fails at once and says so, instead of waiting paused for a network
    // that may not come while the person looks at «está pensando».
    networkMode: "always",
    mutationFn: (body: TurnBody) => {
      if (!isStillWanted(queryClient, TURN_KEY, body)) return Promise.reject(new LeftBehindError());
      played = null;
      onStream(null);
      return sendTurn(api, petId, body, undefined, {
        onEvent: (event) => {
          onStream(event);
          if (event.kind === "state") {
            played = event.animation;
            onTurn(stateTurn(event));
          } else if (event.kind === "replace") {
            played = event.turn.animation;
            onTurn(event.turn);
          }
        },
      });
    },
    retry: retryTurn,
    retryDelay: retryTurnDelay,
    // The history says whether it arrived, which the error text cannot.
    onError: (error) => {
      if (mayHaveArrived(error)) void queryClient.invalidateQueries({ queryKey: messagesKey(petId) });
    },
    onSuccess: async (turn) => {
      if (turn.animation !== played) onTurn(turn);
      await queryClient.invalidateQueries({ queryKey: messagesKey(petId) });
    },
  });
}

// The turn the pet plays before its sentence is over: only its emotion and clip counts to Casa's scene.
function stateTurn(event: Extract<TurnEvent, { kind: "state" }>): Turn {
  return {
    emotion: event.emotion,
    animation: event.animation,
    text: "",
    proposed_actions: [],
    mode: "normal",
    fallback: false,
  };
}
