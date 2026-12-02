import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { texts } from "../../shared";
import type { Need } from "../../shared";
import { NEEDS } from "./needBars";
import type { NeedBar } from "./needBars";
import { NeedRings } from "./NeedRings";

// TWO-128: the highlighted ring is the one the bubble asks for, not the lowest.
const bars = (values: Partial<Record<Need, number>>): NeedBar[] =>
  NEEDS.map((need) => {
    const value = values[need] ?? 80;
    return { need, value, asks: value < 30 };
  });

const items = (html: string) => html.split("<li").slice(1);
const highlighted = (html: string) => items(html).filter((item) => item.includes("data-urgent"));

describe("NeedRings", () => {
  const asking = bars({ hunger: 20, energy: 20, fun: 15 });

  it("highlights the ring it is told, even when another one is lower", () => {
    const html = renderToStaticMarkup(<NeedRings bars={asking} hinted="hunger" />);

    expect(highlighted(html)).toHaveLength(1);
    expect(highlighted(html)[0]).toContain(texts.care.needs.hunger);
  });

  it("reads out «la que más pide» for that ring only", () => {
    const html = renderToStaticMarkup(<NeedRings bars={asking} hinted="fun" />);

    expect(html.split(texts.care.asksForMost)).toHaveLength(2);
    expect(highlighted(html)[0]).toContain(texts.care.asksForMost);
    expect(highlighted(html)[0]).toContain(texts.care.needs.fun);
  });

  it("highlights nothing when it is told none", () => {
    const html = renderToStaticMarkup(<NeedRings bars={asking} hinted={null} />);

    expect(highlighted(html)).toHaveLength(0);
    expect(html).not.toContain(texts.care.asksForMost);
  });

  // TWO-131: the value is interpolated every second, and a screen reader reads what the meter holds.
  it("gives each meter a whole number, not the interpolated fraction", () => {
    const html = renderToStaticMarkup(<NeedRings bars={bars({ hunger: 79.74567851500001, fun: 12.2 })} hinted={null} />);

    expect(html).toContain('value="80"');
    expect(html).toContain('value="12"');
    expect(html).not.toContain("79.7");
  });

  it("still marks «la pide» on every ring under 30", () => {
    const html = renderToStaticMarkup(<NeedRings bars={asking} hinted="fun" />);

    expect(html.split(`>${texts.care.asksFor}<`)).toHaveLength(4);
  });
});
