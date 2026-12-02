import { describe, expect, it, vi } from "vitest";

import { openAtTop } from "./openAtTop";

describe("openAtTop", () => {
  it("takes a page that was left scrolled back to its top", () => {
    const scrollTo = vi.fn();

    openAtTop({ scrollY: 189, scrollTo });

    expect(scrollTo).toHaveBeenCalledExactlyOnceWith(0, 0);
  });

  it("leaves a page that is already at its top alone", () => {
    const scrollTo = vi.fn();

    openAtTop({ scrollY: 0, scrollTo });

    expect(scrollTo).not.toHaveBeenCalled();
  });
});
