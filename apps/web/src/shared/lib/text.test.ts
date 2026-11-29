import { describe, expect, it } from "vitest";

import { dropInvisible, hasSomethingToRead, JOINER, LINE_BREAK } from "./text";

describe("dropInvisible", () => {
  it("keeps one emoji variation selector after a base and drops any other", () => {
    expect(dropInvisible("\u2764\ufe0f")).toBe("\u2764\ufe0f");
    expect(dropInvisible("\u2764\ufe0f\ufe0f")).toBe("\u2764\ufe0f");
    expect(dropInvisible("\ufe0fa")).toBe("a");
    expect(dropInvisible("a\ufe00b")).toBe("ab");
  });

  it("drops the supplementary variation selectors and the grapheme joiner", () => {
    expect(dropInvisible("a" + "\u{e0100}".repeat(50))).toBe("a");
    expect(dropInvisible("a\u034fb")).toBe("ab");
  });

  it("keeps at most four combining marks on a base, and none without one", () => {
    expect(dropInvisible("a" + "\u0301".repeat(6))).toBe("a" + "\u0301".repeat(4));
    expect(dropInvisible("Tie\u0302\u0301ng")).toBe("Tie\u0302\u0301ng");
    expect(dropInvisible("\u0301a")).toBe("a");
  });

  it("keeps a keycap and a skin tone", () => {
    expect(dropInvisible("1\ufe0f\u20e3")).toBe("1\ufe0f\u20e3");
    expect(dropInvisible("\u{1f44d}\u{1f3fd}")).toBe("\u{1f44d}\u{1f3fd}");
  });

  it("keeps a subdivision flag only as a whole sequence", () => {
    const england = "\u{1f3f4}\u{e0067}\u{e0062}\u{e0065}\u{e006e}\u{e0067}\u{e007f}";
    expect(dropInvisible(england)).toBe(england);
    expect(dropInvisible("\u{1f3f4}\u{e0067}\u{e0062}")).toBe("\u{1f3f4}");
    expect(dropInvisible("a\u{e0067}\u{e007f}")).toBe("a");
  });

  it("keeps only what each use keeps", () => {
    expect(dropInvisible("a\u200db", JOINER)).toBe("a\u200db");
    expect(dropInvisible("a\u200db")).toBe("ab");
    expect(dropInvisible("a\nb", LINE_BREAK)).toBe("a\nb");
  });
});

describe("hasSomethingToRead", () => {
  it("does not count the fillers that look blank", () => {
    for (const filler of ["\u3164", "\uffa0", "\u115f\u1160", "\u2800"]) {
      expect(hasSomethingToRead(filler)).toBe(false);
    }
  });

  it("counts a character newer than the Unicode of either side as text", () => {
    expect(hasSomethingToRead("\u{1f6d8}")).toBe(true);
    expect(hasSomethingToRead("\u{3fffd}")).toBe(true);
  });
});

describe("unassigned code points that never show", () => {
  it("drops the unassigned ignorables and the noncharacters, which nothing will ever draw", () => {
    expect(dropInvisible("a\u2065\ufff0\u{e0080}\u{e01f0}\uffff\ufdd0\u{1fffe}b")).toBe("ab");
    expect(hasSomethingToRead(dropInvisible("\u2065\ufff8\u{e0080}"))).toBe(false);
  });

  it("still counts the other unassigned code points as text", () => {
    expect(dropInvisible("\u{3fffd}")).toBe("\u{3fffd}");
  });
});
