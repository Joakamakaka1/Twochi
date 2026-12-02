import { MutationObserver, QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";

import { createApi } from "../../shared";
import type { ChatMessage, Turn } from "../../shared";
import { chatLines, turnMutation } from "./chat";
import type { TurnEvent } from "./turnStream";

const body = { client_message_id: "a-key", text: "Hola" };

const turn = (over: Partial<Turn> = {}): Turn => ({
  emotion: "happy",
  animation: "happy",
  text: "¡Hola! ¿Me has traído tortilla?",
  proposed_actions: [],
  mode: "normal",
  fallback: false,
  ...over,
});

const frame = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

function sent(...frames: string[]) {
  const queryClient = new QueryClient();
  const api = createApi(() => Promise.resolve(null), {
    baseUrl: "http://localhost",
    baseFetch: () =>
      Promise.resolve(
        new Response(frames.join(""), { status: 200, headers: { "content-type": "text/event-stream" } }),
      ),
  });
  const onTurn = vi.fn<(turn: Turn) => void>();
  const onStream = vi.fn<(event: TurnEvent | null) => void>();
  const observer = new MutationObserver(queryClient, turnMutation(api, "a-pet", queryClient, onTurn, onStream));
  return { run: () => observer.mutate(body), onTurn, onStream };
}

describe("the clip of a turn that arrives by events", () => {
  it("is played when the pet starts to answer, and not again when its turn ends the same", async () => {
    const { run, onTurn } = sent(
      frame("estado", { emotion: "happy", animation: "happy" }),
      frame("texto", { text: "¡Hola!" }),
      frame("fin", turn()),
    );

    await run();

    expect(onTurn).toHaveBeenCalledTimes(1);
    expect(onTurn).toHaveBeenCalledWith(expect.objectContaining({ animation: "happy", emotion: "happy" }));
  });

  it("is played again when the turn that ends it is another clip", async () => {
    const { run, onTurn } = sent(
      frame("estado", { emotion: "happy", animation: "happy" }),
      frame("fin", turn({ animation: "eat" })),
    );

    await run();

    expect(onTurn.mock.calls.map(([played]) => played.animation)).toEqual(["happy", "eat"]);
  });

  it("is the fixed phrase's when it replaces what was shown, once", async () => {
    const fixed = turn({ text: "Uy, ¿me lo repites?", fallback: true, emotion: "surprised", animation: "surprised" });
    const { run, onTurn } = sent(
      frame("estado", { emotion: "happy", animation: "happy" }),
      frame("reemplazo", fixed),
    );

    await run();

    expect(onTurn.mock.calls.map(([played]) => played.animation)).toEqual(["happy", "surprised"]);
  });

  it("is played at the end when the turn came with no events at all", async () => {
    const queryClient = new QueryClient();
    const api = createApi(() => Promise.resolve(null), {
      baseUrl: "http://localhost",
      baseFetch: () =>
        Promise.resolve(new Response(JSON.stringify(turn()), { status: 200, headers: { "content-type": "application/json" } })),
    });
    const played = vi.fn<(turn: Turn) => void>();
    const observer = new MutationObserver(queryClient, turnMutation(api, "a-pet", queryClient, played));

    await observer.mutate(body);

    expect(played).toHaveBeenCalledOnce();
    expect(played).toHaveBeenCalledWith(turn());
  });

  it("tells the sheet each event, after a new attempt that starts from nothing", async () => {
    const { run, onStream } = sent(
      frame("estado", { emotion: "happy", animation: "happy" }),
      frame("texto", { text: "¡Hola!" }),
      frame("fin", turn()),
    );

    await run();

    expect(onStream.mock.calls.map(([event]) => event?.kind ?? null)).toEqual([null, "state", "text", "end"]);
  });
});

const message = (over: Partial<ChatMessage>): ChatMessage => ({
  id: 1,
  role: "user",
  text: "Hola",
  status: "done",
  emotion: null,
  animation: null,
  feedback: null,
  proposed_actions: [],
  created_at: "2026-11-28T12:00:00Z",
  ...over,
});

describe("the line of the pet that is still writing", () => {
  it("comes after the message on its way, with what the pet has said so far", () => {
    const lines = chatLines([], body, "¡Hola! ¿Me has");

    expect(lines).toEqual([
      { key: "pending-a-key", from: "me", text: "Hola", note: null },
      { key: "writing-a-key", from: "pet", text: "¡Hola! ¿Me has", note: null, writing: true },
    ]);
  });

  it("is no line while the pet has said nothing, or when nothing is being sent", () => {
    expect(chatLines([], body, "")).toHaveLength(1);
    expect(chatLines([], body, null)).toHaveLength(1);
    expect(chatLines([], null, "¡Hola!")).toEqual([]);
  });

  it("gives way to the answer once the history brings it, so it is never shown twice", () => {
    const history = [
      message({ id: 1 }),
      message({ id: 2, role: "pet", text: "¡Hola! ¿Me has traído tortilla?", status: null }),
    ];

    const lines = chatLines(history, body, "¡Hola! ¿Me has traído tortilla?");

    expect(lines.filter((line) => line.from === "pet").map((line) => line.key)).toEqual(["2"]);
  });

  it("is not an answer to mark", () => {
    const lines = chatLines([], body, "¡Hola!");

    expect(lines.map((line) => line.answer)).toEqual([undefined, undefined]);
  });
});
