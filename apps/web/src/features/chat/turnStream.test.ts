import { describe, expect, it } from "vitest";

import type { ChatMessage, Turn } from "../../shared";
import { reduceMessage, readTurnEvent, thinking, turnFromExchange } from "./turnStream";
import type { TurnEvent } from "./turnStream";

const turn = (over: Partial<Turn> = {}): Turn => ({
  emotion: "happy",
  animation: "happy",
  text: "¡Hola! ¿Me has traído tortilla?",
  proposed_actions: [],
  mode: "normal",
  fallback: false,
  ...over,
});

const sse = (event: string, data: unknown) => ({ event, data: JSON.stringify(data) });

describe("reading the events of a turn", () => {
  it("reads the mood, the text and the end", () => {
    expect(readTurnEvent(sse("estado", { emotion: "sad", animation: "sad" }))).toEqual({
      kind: "state",
      emotion: "sad",
      animation: "sad",
    });
    expect(readTurnEvent(sse("texto", { text: "Hola" }))).toEqual({ kind: "text", text: "Hola" });
    expect(readTurnEvent(sse("fin", turn()))).toEqual({ kind: "end", turn: turn() });
  });

  it("reads the replacement as a turn of its own, the fixed phrase", () => {
    const fixed = turn({ text: "Uy, ¿me lo repites?", fallback: true, animation: "surprised", emotion: "surprised" });

    expect(readTurnEvent(sse("reemplazo", fixed))).toEqual({ kind: "replace", turn: fixed });
  });

  it("keeps the buttons of the end as they come", () => {
    const asks = turn({ proposed_actions: [{ action: "feed", item_key: "tortilla" }] });

    expect(readTurnEvent(sse("fin", asks))).toEqual({ kind: "end", turn: asks });
  });

  it("is deaf to what it does not know or what is malformed, so a bad event never breaks the turn", () => {
    expect(readTurnEvent(sse("futuro", { x: 1 }))).toBeNull();
    expect(readTurnEvent({ event: "texto", data: "no es json" })).toBeNull();
    expect(readTurnEvent(sse("texto", { text: 3 }))).toBeNull();
    expect(readTurnEvent(sse("estado", { emotion: "furious", animation: "happy" }))).toBeNull();
    expect(readTurnEvent(sse("estado", { emotion: "happy", animation: "dance" }))).toBeNull();
    expect(readTurnEvent(sse("fin", { text: "falta todo lo demás" }))).toBeNull();
    expect(readTurnEvent(sse("fin", turn({ proposed_actions: "no" as never })))).toBeNull();
    expect(readTurnEvent(sse("fin", null))).toBeNull();
  });
});

const play = (...events: TurnEvent[]) => events.reduce(reduceMessage, thinking);

describe("the message while it is being written", () => {
  it("starts thinking, with nothing to show", () => {
    expect(thinking).toEqual({ phase: "thinking", state: null, text: "", turn: null, replaced: false });
  });

  it("takes the mood first, then the text as it grows", () => {
    const moody = play({ kind: "state", emotion: "happy", animation: "happy" });
    const speaking = reduceMessage(moody, { kind: "text", text: "¡Hola!" });
    const more = reduceMessage(speaking, { kind: "text", text: "¡Hola! ¿Me has" });

    expect(moody).toMatchObject({ phase: "speaking", state: { emotion: "happy", animation: "happy" }, text: "" });
    expect(speaking.text).toBe("¡Hola!");
    expect(more).toMatchObject({ phase: "speaking", text: "¡Hola! ¿Me has", turn: null });
  });

  it("speaks even if its emotion and clip never came", () => {
    expect(play({ kind: "text", text: "Hola" })).toMatchObject({ phase: "speaking", state: null, text: "Hola" });
  });

  it("never goes back: a shorter or different text than what is shown is ignored", () => {
    const shown = play({ kind: "text", text: "¡Hola! ¿Me has" });

    expect(reduceMessage(shown, { kind: "text", text: "¡Hola!" })).toBe(shown);
    expect(reduceMessage(shown, { kind: "text", text: "Otra cosa distinta" })).toBe(shown);
    expect(reduceMessage(shown, { kind: "text", text: "¡Hola! ¿Me has" })).toBe(shown);
  });

  it("is settled by the end, whose text is the whole one and brings the turn", () => {
    const done = play(
      { kind: "state", emotion: "happy", animation: "happy" },
      { kind: "text", text: "¡Hola!" },
      { kind: "end", turn: turn() },
    );

    expect(done).toMatchObject({ phase: "done", text: turn().text, turn: turn(), replaced: false });
  });

  it("is settled by a replacement that takes the place of what was shown, and says so", () => {
    const fixed = turn({ text: "Uy, ¿me lo repites?", fallback: true, emotion: "surprised", animation: "surprised" });
    const done = play(
      { kind: "state", emotion: "happy", animation: "happy" },
      { kind: "text", text: "¡Hola! ¿Me has" },
      { kind: "replace", turn: fixed },
    );

    expect(done).toMatchObject({
      phase: "done",
      text: fixed.text,
      turn: fixed,
      replaced: true,
      state: { emotion: "surprised", animation: "surprised" },
    });
  });

  it("can be replaced before it ever said anything", () => {
    const fixed = turn({ text: "Uy", fallback: true });

    expect(play({ kind: "replace", turn: fixed })).toMatchObject({ phase: "done", text: "Uy", replaced: true });
  });

  it("ignores everything once settled", () => {
    const done = play({ kind: "end", turn: turn() });

    expect(reduceMessage(done, { kind: "text", text: "tarde" })).toBe(done);
    expect(reduceMessage(done, { kind: "replace", turn: turn({ text: "otro" }) })).toBe(done);
    expect(reduceMessage(done, { kind: "state", emotion: "sad", animation: "sad" })).toBe(done);
  });
});

const message = (over: Partial<ChatMessage>): ChatMessage => ({
  id: 1,
  role: "pet",
  text: "¡Hola!",
  status: null,
  emotion: "happy",
  animation: "happy",
  feedback: null,
  proposed_actions: [],
  created_at: "2026-11-28T12:00:00Z",
  ...over,
});

describe("the turn recovered by the key of its message", () => {
  it("is the pet's answer as the history keeps it, with no buttons", () => {
    const sent = message({ id: 1, role: "user", text: "Hola", status: "done", emotion: null, animation: null });

    expect(turnFromExchange({ message: sent, reply: message({}) })).toEqual({
      emotion: "happy",
      animation: "happy",
      text: "¡Hola!",
      proposed_actions: [],
      mode: "normal",
      fallback: false,
    });
  });

  it("is a fixed phrase when the message it answers failed", () => {
    const failed = message({ role: "user", status: "failed", emotion: null, animation: null });

    expect(turnFromExchange({ message: failed, reply: message({ text: "Uy" }) })?.fallback).toBe(true);
  });

  it("plays a calm pet when the answer kept no mood", () => {
    const sent = message({ role: "user", status: "done", emotion: null, animation: null });

    expect(turnFromExchange({ message: sent, reply: message({ emotion: null, animation: null }) })).toMatchObject({
      emotion: "calm",
      animation: "idle",
    });
  });

  it("is nothing yet while the pet has not answered", () => {
    const pending = message({ role: "user", status: "pending", emotion: null, animation: null });

    expect(turnFromExchange({ message: pending, reply: null })).toBeNull();
  });
});
