import { describe, expect, it } from "vitest";

import { parseSse } from "./sse";
import type { SseEvent } from "./sse";

// Feeds the chunks one after another, as the network brings them.
function parseAll(...chunks: string[]): { events: SseEvent[]; rest: string } {
  const events: SseEvent[] = [];
  let rest = "";
  for (const chunk of chunks) {
    const parsed = parseSse(rest, chunk);
    events.push(...parsed.events);
    rest = parsed.rest;
  }
  return { events, rest };
}

describe("reading a stream of events", () => {
  it("reads an event with its name and its data", () => {
    expect(parseAll('event: estado\ndata: {"emotion":"happy"}\n\n')).toEqual({
      events: [{ event: "estado", data: '{"emotion":"happy"}' }],
      rest: "",
    });
  });

  it("reads several events in one chunk, in order", () => {
    const { events } = parseAll("event: a\ndata: 1\n\nevent: b\ndata: 2\n\n");

    expect(events.map((e) => [e.event, e.data])).toEqual([
      ["a", "1"],
      ["b", "2"],
    ]);
  });

  it("waits for the rest of an event cut anywhere, even inside a word", () => {
    const whole = "event: texto\ndata: Hola, ¿qué tal?\n\n";
    for (let cut = 1; cut < whole.length; cut += 1) {
      const { events, rest } = parseAll(whole.slice(0, cut), whole.slice(cut));
      expect(events, `cut at ${String(cut)}`).toEqual([{ event: "texto", data: "Hola, ¿qué tal?" }]);
      expect(rest).toBe("");
    }
  });

  it("keeps what is not an event yet", () => {
    const { events, rest } = parseAll("event: texto\ndata: Ho");

    expect(events).toEqual([]);
    expect(rest).toBe("event: texto\ndata: Ho");
  });

  it("takes the three line endings, even when CR and LF come in separate chunks", () => {
    expect(parseAll("event: a\r\ndata: 1\r\n\r\n").events).toEqual([{ event: "a", data: "1" }]);
    // A CR at the very end may still be the first half of a CRLF: it waits for what follows.
    expect(parseAll("event: a\rdata: 1\r\revent: b\r").events).toEqual([{ event: "a", data: "1" }]);
    expect(parseAll("event: a\r", "\ndata: 1\r", "\n\r", "\n").events).toEqual([{ event: "a", data: "1" }]);
  });

  it("ignores comments, which keep the line alive and are no event", () => {
    const { events, rest } = parseAll(": open\n\n", ": ping\n\n", "event: a\n: in the middle\ndata: 1\n\n");

    expect(events).toEqual([{ event: "a", data: "1" }]);
    expect(rest).toBe("");
  });

  it("joins the lines of the data with a line break", () => {
    expect(parseAll("event: a\ndata: uno\ndata: dos\ndata:\ndata: tres\n\n").events).toEqual([
      { event: "a", data: "uno\ndos\n\ntres" },
    ]);
  });

  it("takes one space after the colon, and no more", () => {
    expect(parseAll("event:a\ndata:  dos espacios\n\n").events).toEqual([{ event: "a", data: " dos espacios" }]);
  });

  it("calls an event with no name a message, and ignores fields it does not know", () => {
    expect(parseAll("id: 7\nretry: 1000\nwhatever: x\ndata: 1\n\n").events).toEqual([{ event: "message", data: "1" }]);
  });

  it("sends no event that has no data", () => {
    expect(parseAll("event: a\n\n").events).toEqual([]);
    expect(parseAll("event: a\n\nevent: b\ndata: 1\n\n").events).toEqual([{ event: "b", data: "1" }]);
  });
});
