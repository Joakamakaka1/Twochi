import { describe, expect, it } from "vitest";

import { feedbackBody, noteDraft } from "./feedback";

const MAX = 500;

describe("a note on an answer", () => {
  it("counts characters once trimmed, a whole emoji as one", () => {
    expect(noteDraft("  muy ella  ", MAX)).toEqual({ count: 8, over: false, canSave: true });
    expect(noteDraft("🦊🦊", MAX).count).toBe(2);
  });

  it("may be empty, and cannot go past the limit", () => {
    expect(noteDraft("   ", MAX)).toEqual({ count: 0, over: false, canSave: true });
    expect(noteDraft("a".repeat(MAX), MAX).canSave).toBe(true);
    expect(noteDraft("a".repeat(MAX + 1), MAX)).toEqual({ count: MAX + 1, over: true, canSave: false });
  });
});

describe("the mark as the API takes it", () => {
  it("carries the verdict and the note trimmed, with its lines kept and what the API refuses dropped", () => {
    expect(feedbackBody("not_me", "  Ella no\r\ndiría eso\u200b  ")).toEqual({
      verdict: "not_me",
      note: "Ella no\ndiría eso",
    });
  });

  it("leaves the note out when there is nothing to read in it", () => {
    expect(feedbackBody("love_it", "   ")).toEqual({ verdict: "love_it" });
    expect(feedbackBody("love_it", "\ufe0f")).toEqual({ verdict: "love_it" });
  });
});
