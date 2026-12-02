// The turn as it arrives by events, and the message it makes while it does. Pure: the events
// of the API go in (already cut by sse.ts) and the state of the message comes out.

import type { Animation, ChatMessage, Emotion, Turn } from "../../shared";
import type { SseEvent } from "./sse";

/** What the stream says, read: the pet's emotion and clip, its text so far, and the two ways it ends. */
export type TurnEvent =
  | { kind: "state"; emotion: Emotion; animation: Animation }
  | { kind: "text"; text: string }
  | { kind: "end"; turn: Turn }
  | { kind: "replace"; turn: Turn };

// Written as records so that adding a value to the contract fails here until it is added.
const EMOTIONS = {
  happy: true,
  sad: true,
  angry: true,
  surprised: true,
  calm: true,
  sleepy: true,
} satisfies Record<Emotion, true>;

const ANIMATIONS = {
  idle: true,
  happy: true,
  sad: true,
  eat: true,
  sleep: true,
  angry: true,
  surprised: true,
} satisfies Record<Animation, true>;

function isEmotion(value: unknown): value is Emotion {
  return typeof value === "string" && Object.hasOwn(EMOTIONS, value);
}

function isAnimation(value: unknown): value is Animation {
  return typeof value === "string" && Object.hasOwn(ANIMATIONS, value);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isProposal(value: unknown): boolean {
  return isRecord(value) && typeof value.action === "string" && (value.item_key === null || typeof value.item_key === "string");
}

/** Whether a value is a turn as the API sends it: the stream is not trusted to be well formed. */
export function isTurn(value: unknown): value is Turn {
  return (
    isRecord(value) &&
    isEmotion(value.emotion) &&
    isAnimation(value.animation) &&
    typeof value.text === "string" &&
    Array.isArray(value.proposed_actions) &&
    value.proposed_actions.every(isProposal) &&
    (value.mode === "normal" || value.mode === "mirror") &&
    typeof value.fallback === "boolean"
  );
}

function parse(data: string): unknown {
  try {
    return JSON.parse(data) as unknown;
  } catch {
    return null;
  }
}

/**
 * One event of the stream, read: null for one it does not know (a newer API may send more) or
 * one that is malformed. A bad event never breaks a turn: without its end the app asks for the
 * answer by the key of the message.
 */
export function readTurnEvent(sse: SseEvent): TurnEvent | null {
  const data = parse(sse.data);
  switch (sse.event) {
    case "estado":
      return isRecord(data) && isEmotion(data.emotion) && isAnimation(data.animation)
        ? { kind: "state", emotion: data.emotion, animation: data.animation }
        : null;
    case "texto":
      return isRecord(data) && typeof data.text === "string" ? { kind: "text", text: data.text } : null;
    case "fin":
      return isTurn(data) ? { kind: "end", turn: data } : null;
    case "reemplazo":
      return isTurn(data) ? { kind: "replace", turn: data } : null;
    default:
      return null;
  }
}

/**
 * The message of the pet while it is written. `thinking` until anything comes, `speaking` while
 * its emotion and clip and text arrive, `done` once the end (or the replacement) says what the turn was: only
 * then is anything final.
 */
export interface Streaming {
  phase: "thinking" | "speaking" | "done";
  state: { emotion: Emotion; animation: Animation } | null;
  text: string;
  turn: Turn | null;
  /** The fixed phrase took the place of what was shown. */
  replaced: boolean;
}

export const thinking: Streaming = { phase: "thinking", state: null, text: "", turn: null, replaced: false };

/**
 * The message after one more event. The text only ever grows (what does not extend what is shown
 * is ignored), and once the turn is done nothing changes it.
 */
export function reduceMessage(state: Streaming, event: TurnEvent): Streaming {
  if (state.phase === "done") return state;
  switch (event.kind) {
    case "state":
      return { ...state, phase: "speaking", state: { emotion: event.emotion, animation: event.animation } };
    case "text":
      if (event.text.length <= state.text.length || !event.text.startsWith(state.text)) return state;
      return { ...state, phase: "speaking", text: event.text };
    case "end":
      return { ...state, phase: "done", text: event.turn.text, turn: event.turn };
    case "replace":
      return {
        phase: "done",
        state: { emotion: event.turn.emotion, animation: event.turn.animation },
        text: event.turn.text,
        turn: event.turn,
        replaced: true,
      };
  }
}

/** A message by its key, with the pet's answer if it has one (what the API gives for a key). */
export interface ChatExchange {
  message: ChatMessage;
  reply: ChatMessage | null;
}

/**
 * The turn the pet gave, as the API keeps it for the key of a message: null while the pet has not
 * answered. It brings no buttons: the sheet reads the history again when the turn ends, and the
 * buttons of the last answer come with it (TWO-125).
 */
export function turnFromExchange(exchange: ChatExchange): Turn | null {
  const { message, reply } = exchange;
  if (reply === null) return null;
  return {
    emotion: reply.emotion ?? "calm",
    animation: reply.animation ?? "idle",
    text: reply.text,
    proposed_actions: [],
    mode: "normal",
    fallback: message.status === "failed",
  };
}
