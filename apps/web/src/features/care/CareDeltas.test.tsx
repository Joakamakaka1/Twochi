import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { CareDeltas } from "./CareDeltas";

const shown = (deltas: Record<string, number> | null) =>
  renderToStaticMarkup(<CareDeltas care={deltas === null ? null : { deltas, at: 1 }} />);

describe("CareDeltas", () => {
  it("shows a +N with the icon of each need that rose, and the heart for the affection", () => {
    const html = shown({ hunger: 45, affection: 10 });

    expect(html).toContain("+45");
    expect(html).toContain("🍗");
    expect(html).toContain("+10");
    expect(html).toContain("💗");
  });

  it("hides the drawing from screen readers and announces the change once, in words", () => {
    const html = shown({ hunger: 45, affection: 10 });

    expect(html).toMatch(/<[^>]*aria-hidden="true"[^>]*>(?:(?!<\/div>).)*\+45/);
    expect(html).toContain('aria-live="polite"');
    expect(html.match(/Hambre \+45/g)).toHaveLength(1);
    expect(html).toContain("Cariño +10");
  });

  it("shows nothing, and announces nothing, when no need rose", () => {
    const html = shown({ hunger: 0, energy: -4 });

    expect(html).not.toContain("+");
    expect(html).not.toContain("aria-hidden");
    expect(html).toContain('aria-live="polite"');
  });

  it("keeps its live region when there was no care yet, so the first one is announced", () => {
    const html = shown(null);

    expect(html).toContain('aria-live="polite"');
    expect(html).not.toContain("+");
  });
});
