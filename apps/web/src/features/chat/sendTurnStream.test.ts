import { describe, expect, it } from "vitest";

import { ApiError, createApi, NetworkError } from "../../shared";
import type { ChatMessage, Turn } from "../../shared";
import { sendTurn } from "./chat";
import type { TurnEvent } from "./turnStream";

const body = { client_message_id: "a-key", text: "Hola" };

const turn = (over: Partial<Turn> = {}): Turn => ({
  emotion: "happy",
  animation: "happy",
  text: "¡Hola! ¿Me has traído tortilla?",
  proposed_actions: [{ action: "feed", item_key: "tortilla" }],
  mode: "normal",
  fallback: false,
  ...over,
});

const frame = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

const STATE = frame("estado", { emotion: "happy", animation: "happy" });
const TEXT = frame("texto", { text: "¡Hola! ¿Me has" });
const END = frame("fin", turn());

const encoder = new TextEncoder();

/** A response whose body the test feeds by hand: `push` sends a chunk, `end` closes it. */
function liveStream() {
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  const stream = new ReadableStream<Uint8Array>({
    start(c) {
      controller = c;
    },
  });
  return {
    response: () => new Response(stream, { status: 200, headers: { "content-type": "text/event-stream" } }),
    push: (text: string) => {
      controller.enqueue(encoder.encode(text));
    },
    end: () => {
      controller.close();
    },
    cut: () => {
      controller.error(new TypeError("network error"));
    },
  };
}

function streamOf(...chunks: string[]): Response {
  return new Response(
    new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
        controller.close();
      },
    }),
    { status: 200, headers: { "content-type": "text/event-stream" } },
  );
}

const exchange = (reply: Partial<ChatMessage> | null, status: ChatMessage["status"] = "done") => ({
  message: {
    id: 1,
    role: "user",
    text: "Hola",
    status,
    emotion: null,
    animation: null,
    feedback: null,
    created_at: "2026-11-28T12:00:00Z",
  },
  reply:
    reply === null
      ? null
      : {
          id: 2,
          role: "pet",
          text: "¡Hola! ¿Me has traído tortilla?",
          status: null,
          emotion: "happy",
          animation: "happy",
          feedback: null,
          created_at: "2026-11-28T12:00:01Z",
          ...reply,
        },
});

const json = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), { status, headers: { "content-type": "application/json" } });

interface Seen {
  turns: Request[];
  recoveries: string[];
}

/** The API: `turnResponse` answers the POST, and each GET of the message takes the next of `recoveries`. */
function apiWith(turnResponse: () => Response | Promise<Response>, recoveries: (() => Response)[] = []) {
  const seen: Seen = { turns: [], recoveries: [] };
  const api = createApi(() => Promise.resolve("jwt-1"), {
    baseUrl: "http://localhost",
    baseFetch: async (request) => {
      const url = new URL(request.url);
      if (request.method === "POST") {
        seen.turns.push(request);
        return await turnResponse();
      }
      seen.recoveries.push(url.pathname);
      const next = recoveries.shift();
      if (next === undefined) throw new Error(`Nobody answers ${url.pathname}`);
      return next();
    },
  });
  return { api, seen };
}

const NO_WAIT = { recoverDelaysMs: [0, 0, 0] };

describe("sending a turn by events", () => {
  it("asks for a stream and gives each event as it is read, then the turn of the end", async () => {
    const { api, seen } = apiWith(() => streamOf(": open\n\n", STATE, TEXT, END));
    const events: TurnEvent[] = [];

    const result = await sendTurn(api, "a-pet", body, undefined, {
      onEvent: (event) => events.push(event),
    });

    expect(result).toEqual(turn());
    expect(events.map((event) => event.kind)).toEqual(["state", "text", "end"]);
    expect(seen.turns[0]?.headers.get("accept")).toContain("text/event-stream");
    expect(seen.turns[0]?.headers.get("x-twochi-auth")).toBe("jwt-1");
    expect(await seen.turns[0]?.clone().json()).toEqual(body);
  });

  it("reads events cut in pieces by the network, a letter of the text split in two", async () => {
    const whole = encoder.encode(STATE + TEXT + END);
    const { api } = apiWith(
      () =>
        new Response(
          new ReadableStream<Uint8Array>({
            start(controller) {
              // One byte at a time: every multi-byte letter is cut in half.
              for (const byte of whole) controller.enqueue(Uint8Array.of(byte));
              controller.close();
            },
          }),
          { status: 200, headers: { "content-type": "text/event-stream" } },
        ),
    );
    const texts: string[] = [];

    const result = await sendTurn(api, "a-pet", body, undefined, {
      onEvent: (event) => {
        if (event.kind === "text") texts.push(event.text);
      },
    });

    expect(texts).toEqual(["¡Hola! ¿Me has"]);
    expect(result).toEqual(turn());
  });

  it("is settled by a replacement, the fixed phrase", async () => {
    const fixed = turn({ text: "Uy, ¿me lo repites?", fallback: true, proposed_actions: [] });
    const { api } = apiWith(() => streamOf(STATE, TEXT, frame("reemplazo", fixed)));
    const events: TurnEvent[] = [];

    const result = await sendTurn(api, "a-pet", body, undefined, { onEvent: (event) => events.push(event) });

    expect(result).toEqual(fixed);
    expect(events.at(-1)).toEqual({ kind: "replace", turn: fixed });
  });

  it("still takes a turn the API answers in JSON", async () => {
    const { api } = apiWith(() => json(turn({ proposed_actions: [] })));
    const events: TurnEvent[] = [];

    const result = await sendTurn(api, "a-pet", body, undefined, { onEvent: (event) => events.push(event) });

    expect(result).toEqual(turn({ proposed_actions: [] }));
    expect(events).toEqual([]);
  });

  it("refuses as before when the API refuses before the stream", async () => {
    const { api } = apiWith(
      () =>
        new Response(JSON.stringify({ code: "turn_in_progress" }), {
          status: 409,
          headers: { "content-type": "application/problem+json" },
        }),
    );

    await expect(sendTurn(api, "a-pet", body)).rejects.toMatchObject({ status: 409, code: "turn_in_progress" });
  });
});

describe("a turn cut half-way", () => {
  it("asks for the message by its key and takes the answer the pet gave", async () => {
    const { api, seen } = apiWith(
      () => streamOf(STATE, TEXT),
      [() => json(exchange({}))],
    );
    const events: TurnEvent[] = [];

    const result = await sendTurn(api, "a-pet", body, undefined, {
      onEvent: (event) => events.push(event),
      ...NO_WAIT,
    });

    expect(seen.recoveries).toEqual(["/api/pets/a-pet/messages/a-key"]);
    expect(result).toMatchObject({ text: "¡Hola! ¿Me has traído tortilla?", animation: "happy", fallback: false });
    // The buttons are not kept with the answer: they only come with the turn itself.
    expect(result.proposed_actions).toEqual([]);
    expect(events.map((event) => event.kind)).toEqual(["state", "text"]);
  });

  it("does the same when the connection breaks while it is being read", async () => {
    const live = liveStream();
    const { api, seen } = apiWith(() => live.response(), [() => json(exchange({}))]);

    const sent = sendTurn(api, "a-pet", body, undefined, NO_WAIT);
    live.push(STATE);
    live.push(TEXT);
    live.cut();

    await expect(sent).resolves.toMatchObject({ text: "¡Hola! ¿Me has traído tortilla?" });
    expect(seen.recoveries).toHaveLength(1);
  });

  it("keeps asking while the pet is still answering, and takes the answer when it lands", async () => {
    const pending = () => json(exchange(null, "pending"));
    const { api, seen } = apiWith(
      () => streamOf(STATE),
      [pending, pending, () => json(exchange({}))],
    );

    const result = await sendTurn(api, "a-pet", body, undefined, NO_WAIT);

    expect(result.text).toBe("¡Hola! ¿Me has traído tortilla?");
    expect(seen.recoveries).toHaveLength(3);
  });

  it("says the server is slow when the pet never answers in the time given", async () => {
    const pending = () => json(exchange(null, "pending"));
    const { api, seen } = apiWith(
      () => streamOf(STATE),
      [pending, pending, pending, pending],
    );

    await expect(sendTurn(api, "a-pet", body, undefined, NO_WAIT)).rejects.toMatchObject({
      kind: "server",
      timedOut: true,
    });
    expect(seen.recoveries).toHaveLength(3);
  });

  it("sees a message that never arrived as a lost connection, so it is sent again with its key", async () => {
    const { api } = apiWith(
      () => streamOf(),
      [() => json({ code: "not_found" }, 404)],
    );

    const failed = await sendTurn(api, "a-pet", body, undefined, NO_WAIT).catch((error: unknown) => error);

    expect(failed).toBeInstanceOf(NetworkError);
    expect(failed).toMatchObject({ kind: "server", timedOut: false });
  });

  it("passes on the other failures of the API as they are", async () => {
    const { api } = apiWith(
      () => streamOf(STATE),
      [() => json({ code: "internal_error" }, 500)],
    );

    await expect(sendTurn(api, "a-pet", body, undefined, NO_WAIT)).rejects.toBeInstanceOf(ApiError);
  });

  it("takes a stream gone quiet as cut, and asks for the answer", async () => {
    const live = liveStream();
    const { api, seen } = apiWith(() => live.response(), [() => json(exchange({}))]);

    const sent = sendTurn(api, "a-pet", body, undefined, { idleMs: 60, ...NO_WAIT });
    live.push(STATE);

    await expect(sent).resolves.toMatchObject({ text: "¡Hola! ¿Me has traído tortilla?" });
    expect(seen.recoveries).toHaveLength(1);
  });

  it("is kept alive by the heartbeat: a quiet stream that pings is not cut", async () => {
    const live = liveStream();
    const { api, seen } = apiWith(() => live.response());

    const sent = sendTurn(api, "a-pet", body, undefined, { idleMs: 60, ...NO_WAIT });
    live.push(STATE);
    for (let ping = 0; ping < 5; ping += 1) {
      await new Promise((resolve) => setTimeout(resolve, 30));
      live.push(": ping\n\n");
    }
    live.push(END);
    live.end();

    await expect(sent).resolves.toEqual(turn());
    expect(seen.recoveries).toEqual([]);
  });
});
