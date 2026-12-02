import { describe, expect, it } from "vitest";

import type { ChatMessage } from "../../shared";
import { askedAfterHistory } from "./proposals";

const user = (id: number): ChatMessage => ({
  id,
  role: "user",
  text: "Hola",
  status: "done",
  emotion: null,
  animation: null,
  feedback: null,
  proposed_actions: [],
  created_at: "2026-12-02T12:00:00Z",
});

const pet = (id: number, proposed: ChatMessage["proposed_actions"] = []): ChatMessage => ({
  id,
  role: "pet",
  text: "¿Me haces tortilla?",
  status: null,
  emotion: "happy",
  animation: "happy",
  feedback: null,
  proposed_actions: proposed,
  created_at: "2026-12-02T12:00:01Z",
});

const tortilla = { action: "feed", item_key: "tortilla", done: false } as const;
const ball = { action: "play", item_key: "ball", done: true } as const;

describe("the buttons shown when the chat is read again", () => {
  it("are those the history brings on the pet's last answer, the used ones marked", () => {
    const asked = askedAfterHistory([user(1), pet(2), user(3), pet(4, [tortilla, ball])]);

    expect(asked).toEqual({ turnKey: "4", proposals: [tortilla, ball] });
  });

  it("are none when the last answer brought none", () => {
    expect(askedAfterHistory([user(1), pet(2, [tortilla]), user(3), pet(4)])).toBeNull();
  });

  it("are none while the last message is the person's, as the pet's answer is not there", () => {
    expect(askedAfterHistory([user(1), pet(2, [tortilla]), user(3)])).toBeNull();
  });

  it("are none for an empty history", () => {
    expect(askedAfterHistory([])).toBeNull();
  });

  it("never come from an earlier answer", () => {
    // The API gives buttons only to the newest message, but a client that is handed
    // them on an earlier one shows none of them.
    expect(askedAfterHistory([user(1), pet(2, [tortilla]), user(3), pet(4)])).toBeNull();
    expect(askedAfterHistory([user(1), pet(2, [tortilla]), user(3), user(5)])).toBeNull();
  });
});
