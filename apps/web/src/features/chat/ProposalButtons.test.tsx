import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ProposalButtons } from "./ProposalButtons";
import type { Offer } from "./proposals";

const send = () => Promise.reject(new Error("not tapped"));

const markup = (proposals: readonly Offer[]) =>
  renderToStaticMarkup(<ProposalButtons proposals={proposals} send={send} onCare={() => undefined} />);

describe("the pet's proposed actions under its answer", () => {
  it("shows one button for each, named as the pet asks", () => {
    const html = markup([
      { action: "feed", item_key: "tortilla" },
      { action: "sleep", item_key: null },
    ]);

    expect(html.match(/<button/g)).toHaveLength(2);
    expect(html).toContain("Darle tortilla");
    expect(html).toContain("A dormir");
  });

  it("shows nothing when the pet asked for nothing, or for nothing the engine would take", () => {
    expect(markup([])).toBe("");
  });

  it("reads «hecho» for one the history says was already given, with no button for it", () => {
    const html = markup([
      { action: "feed", item_key: "tortilla", done: true },
      { action: "play", item_key: "ball", done: false },
    ]);

    expect(html.match(/<button/g)).toHaveLength(1);
    expect(html).toContain("Jugar: pelota");
    expect(html).toContain("Darle tortilla: hecho");
  });
});
