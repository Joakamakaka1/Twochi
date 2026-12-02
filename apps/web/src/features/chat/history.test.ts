import { describe, expect, it } from "vitest";

import type { ChatMessage, ChatMessages } from "../../shared";
import { historyMessages, olderPageParam, scrollTopAfter } from "./history";

const message = (id: number): ChatMessage => ({
  id,
  role: id % 2 === 1 ? "user" : "pet",
  text: `mensaje ${String(id)}`,
  status: id % 2 === 1 ? "done" : null,
  emotion: null,
  animation: null,
  feedback: null,
  proposed_actions: [],
  created_at: "2026-12-01T12:00:00Z",
});

const page = (ids: number[], nextBefore: number | null): ChatMessages => ({
  messages: ids.map(message),
  next_before: nextBefore,
  message_max_length: 1000,
  note_max_length: 500,
});

describe("the pages of the history", () => {
  it("read oldest first although the newest page is fetched first", () => {
    const pages = [page([5, 6], 5), page([3, 4], 3), page([1, 2], null)];

    expect(historyMessages(pages).map((m) => m.id)).toEqual([1, 2, 3, 4, 5, 6]);
  });

  it("are none until the first one arrives", () => {
    expect(historyMessages(undefined)).toEqual([]);
    expect(historyMessages([])).toEqual([]);
  });

  it("ask for the page before the oldest message while there is one", () => {
    expect(olderPageParam(page([5, 6], 5))).toBe(5);
    expect(olderPageParam(page([1, 2], null))).toBeUndefined();
  });
});

describe("where the list scrolls when its lines change", () => {
  const before = { firstKey: "3", lastKey: "6", scrollTop: 40, scrollHeight: 600 };

  it("goes to the newest line when the list is first filled and when a line arrives", () => {
    const empty = { firstKey: null, lastKey: null, scrollTop: 0, scrollHeight: 100 };

    expect(scrollTopAfter(empty, { firstKey: "1", lastKey: "2", scrollHeight: 500 })).toBe(500);
    expect(scrollTopAfter(before, { firstKey: "3", lastKey: "8", scrollHeight: 700 })).toBe(700);
  });

  it("keeps the line in sight when older ones are added above it", () => {
    expect(scrollTopAfter(before, { firstKey: "1", lastKey: "6", scrollHeight: 900 })).toBe(340);
  });

  it("leaves it alone when the lines are the same", () => {
    expect(scrollTopAfter(before, { firstKey: "3", lastKey: "6", scrollHeight: 600 })).toBeNull();
  });
});
