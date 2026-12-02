import { onlineManager } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, createApi, LeftBehindError, NetworkError, texts } from "../../shared";
import type { ChatMessage } from "../../shared";
import {
  chatFailureText,
  chatLines,
  cleanMessageText,
  draftOf,
  mayHaveArrived,
  retryTurn,
  retryTurnDelay,
  sendTurn,
  turnRequest,
} from "./chat";

afterEach(() => {
  onlineManager.setOnline(true);
});

const MAX = 1000;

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

describe("a draft to the pet", () => {
  it("counts characters once trimmed, a whole emoji as one", () => {
    expect(draftOf("  hola  ", MAX)).toEqual({ count: 4, over: false, canSend: true });
    expect(draftOf("🦊🦊", MAX).count).toBe(2);
  });

  it("cannot be sent empty or past the limit, and says when it is too long", () => {
    expect(draftOf("   ", MAX)).toEqual({ count: 0, over: false, canSend: false });
    expect(draftOf("a".repeat(MAX), MAX).canSend).toBe(true);
    expect(draftOf("a".repeat(MAX + 1), MAX)).toEqual({ count: MAX + 1, over: true, canSend: false });
  });
});

describe("a turn request", () => {
  it("sends the trimmed text under a key of its own that fits the API", () => {
    const first = turnRequest("  ¿Qué tal?  ");
    const second = turnRequest("¿Qué tal?");

    expect(first.text).toBe("¿Qué tal?");
    expect(first.client_message_id).toMatch(/^[A-Za-z0-9_-]{1,64}$/);
    expect(second.client_message_id).not.toBe(first.client_message_id);
  });
});

// How long the chat waits, in total, before it gives up on a turn that keeps failing the same way.
function secondsUntilGivingUp(error: unknown): number {
  let waited = 0;
  for (let failures = 0; retryTurn(failures, error); failures += 1) waited += retryTurnDelay(failures, error);
  return waited / 1000;
}

describe("retrying a turn", () => {
  it("sends it again on a failure of the server's side, a 5xx or a lost connection", () => {
    expect(retryTurn(0, new NetworkError("server"))).toBe(true);
    expect(retryTurn(0, new ApiError(503))).toBe(true);
    expect(retryTurn(1, new ApiError(500, "internal_error"))).toBe(true);
  });

  it("gives up on those after two more attempts", () => {
    expect(retryTurn(1, new NetworkError("server"))).toBe(true);
    expect(retryTurn(2, new NetworkError("server"))).toBe(false);
    expect(retryTurn(2, new ApiError(502))).toBe(false);
  });

  it("does not send it again with no network, or after waiting out the whole attempt", () => {
    expect(retryTurn(0, new NetworkError("offline"))).toBe(false);
    expect(retryTurn(0, new NetworkError("server", true))).toBe(false);
  });

  it("keeps waiting for a pet still answering the first sending (409)", () => {
    expect(retryTurn(0, new ApiError(409, "turn_in_progress"))).toBe(true);
    expect(retryTurn(7, new ApiError(409, "turn_in_progress"))).toBe(true);
    expect(retryTurn(8, new ApiError(409, "turn_in_progress"))).toBe(false);
  });

  it("never sends it again after a refusal, when its person left, or for an error it does not know", () => {
    expect(retryTurn(0, new ApiError(422, "message_too_long"))).toBe(false);
    expect(retryTurn(0, new ApiError(404, "not_found"))).toBe(false);
    expect(retryTurn(0, new ApiError(409, "idempotency_key_reused"))).toBe(false);
    expect(retryTurn(0, new ApiError(503, "chat_unavailable"))).toBe(false);
    expect(retryTurn(0, new LeftBehindError())).toBe(false);
    expect(retryTurn(0, new Error("boom"))).toBe(false);
  });

  it("makes the person wait a few seconds, not a minute, when the network fails", () => {
    expect(secondsUntilGivingUp(new NetworkError("server"))).toBeLessThanOrEqual(5);
    expect(secondsUntilGivingUp(new ApiError(502))).toBeLessThanOrEqual(5);
    expect(secondsUntilGivingUp(new NetworkError("offline"))).toBe(0);
  });

  it("waits for a pet still answering until the API's claim on the message goes stale (60 s)", () => {
    expect(secondsUntilGivingUp(new ApiError(409, "turn_in_progress"))).toBeGreaterThanOrEqual(60);
    expect(secondsUntilGivingUp(new ApiError(409, "turn_in_progress"))).toBeLessThanOrEqual(70);
  });
});

describe("sending a turn", () => {
  const body = { client_message_id: "a-key", text: "Hola" };

  it("stops waiting for an attempt that gets no answer, and says the server is slow", async () => {
    // A connection gone quiet: the request never settles by itself, whatever its signal does.
    // It is held, as a real fetch holds the request it has in flight.
    const inFlight: Request[] = [];
    const quiet = createApi(() => Promise.resolve(null), {
      baseUrl: "http://localhost",
      baseFetch: (request) => {
        inFlight.push(request);
        return new Promise<Response>(() => undefined);
      },
    });

    const outcome = expect(sendTurn(quiet, "a-pet", body, 50)).rejects.toMatchObject({ kind: "server", timedOut: true });
    await vi.waitFor(() => {
      expect(inFlight).toHaveLength(1);
    });
    await outcome;
    expect(inFlight[0]?.signal.aborted).toBe(true);
  }, 2000);

  it("sends the same key in every attempt", async () => {
    const seen: string[] = [];
    const api = createApi(() => Promise.resolve(null), {
      baseUrl: "http://localhost",
      baseFetch: async (request) => {
        seen.push(((await request.clone().json()) as typeof body).client_message_id);
        return new Response("{}", { status: 503, headers: { "content-type": "application/problem+json" } });
      },
    });

    await expect(sendTurn(api, "a-pet", body)).rejects.toBeInstanceOf(ApiError);
    await expect(sendTurn(api, "a-pet", body)).rejects.toBeInstanceOf(ApiError);
    expect(seen).toEqual(["a-key", "a-key"]);
  });
});

describe("a message that failed", () => {
  it("may have arrived when the wait ran out or the API failed with it in hand", () => {
    expect(mayHaveArrived(new NetworkError("server", true))).toBe(true);
    expect(mayHaveArrived(new ApiError(504))).toBe(true);
  });

  it("cannot have arrived with no network, a refused connection or a refusal", () => {
    expect(mayHaveArrived(new NetworkError("offline"))).toBe(false);
    expect(mayHaveArrived(new NetworkError("server"))).toBe(false);
    expect(mayHaveArrived(new ApiError(422, "message_too_long"))).toBe(false);
  });
});

describe("what the chat says when a turn fails", () => {
  it("names the cases the person can act on, and stays quiet after an auth failure", () => {
    expect(chatFailureText(null)).toBeNull();
    expect(chatFailureText(new ApiError(422, "message_too_long"))).toBe(texts.chat.tooLong);
    expect(chatFailureText(new ApiError(503, "chat_unavailable"))).toBe(texts.chat.unavailable);
    expect(chatFailureText(new ApiError(500, "internal_error"))).toBe(texts.failure);
    expect(chatFailureText(new ApiError(401))).toBeNull();
  });

  it("says when there is no network, and that the message has not gone", () => {
    expect(chatFailureText(new NetworkError("offline"))).toBe(texts.chat.errors.offline);
  });

  it("says when the server is down or slow, and that the message may have arrived", () => {
    expect(chatFailureText(new NetworkError("server"))).toBe(texts.chat.errors.server);
    expect(chatFailureText(new NetworkError("server", true))).toBe(texts.chat.errors.server);
    expect(chatFailureText(new ApiError(502))).toBe(texts.chat.errors.server);
  });
});

describe("the lines of the chat", () => {
  it("shows the open conversation in order, a message the pet never answered with its note", () => {
    const lines = chatLines(
      [
        message({ id: 1, text: "Hola" }),
        message({ id: 2, role: "pet", text: "¡Hola!", status: null, animation: "happy" }),
        message({ id: 3, text: "¿Sigues?", status: "failed" }),
        message({ id: 4, role: "pet", text: "Uy, ¿me lo repites?", status: null }),
        message({ id: 5, text: "¿Hola?", status: "failed" }),
        message({ id: 6, text: "¿Me oyes?", status: "pending" }),
      ],
      null,
    );

    expect(lines).toEqual([
      { key: "1", from: "me", text: "Hola", note: null },
      { key: "2", from: "pet", text: "¡Hola!", note: null, answer: { id: 2, feedback: null } },
      { key: "3", from: "me", text: "¿Sigues?", note: null },
      { key: "4", from: "pet", text: "Uy, ¿me lo repites?", note: null, answer: { id: 4, feedback: null } },
      { key: "5", from: "me", text: "¿Hola?", note: texts.chat.unanswered },
      { key: "6", from: "me", text: "¿Me oyes?", note: texts.chat.waiting },
    ]);
  });

  it("adds the message on its way, unless the conversation already brings it", () => {
    const sending = chatLines([], { client_message_id: "k", text: "Hola" });
    const listed = chatLines([message({ id: 7, text: "Hola", status: "pending" })], {
      client_message_id: "k",
      text: "Hola",
    });

    expect(sending).toEqual([{ key: "pending-k", from: "me", text: "Hola", note: null }]);
    expect(listed).toEqual([{ key: "7", from: "me", text: "Hola", note: texts.chat.waiting }]);
  });
});

describe("the answers of the pet", () => {
  it("carry their id and the mark their person gave them, to mark or change it", () => {
    const marked = { verdict: "not_me", note: "No suena a ella" } as const;

    const lines = chatLines([message({ id: 2, role: "pet", status: null, feedback: marked })], null);

    expect(lines[0]?.answer).toEqual({ id: 2, feedback: marked });
  });

  it("are the only lines to mark: not the person's own, nor the message on its way", () => {
    const lines = chatLines([message({ id: 1 })], { client_message_id: "k", text: "Otra" });

    expect(lines.map((line) => line.answer)).toEqual([undefined, undefined]);
  });
});

describe("cleaning a message", () => {
  it("drops what the API refuses, as for the traits, and keeps its lines", () => {
    expect(cleanMessageText("Ho\u200bla\u202e\x1b\x85\nqué tal\x00")).toBe("Hola\nqué tal");
  });
});

describe("the one rule for written text, in a message", () => {
  it("drops every format character and keeps the lines", () => {
    expect(cleanMessageText("a\u2060\nb\ufeff\u{e0041}")).toBe("a\nb");
  });

  it("cannot be sent with nothing to read", () => {
    expect(draftOf("\ufe0f", MAX).canSend).toBe(false);
  });
});
