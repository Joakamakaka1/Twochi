import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ProposalButtons } from "./ProposalButtons";
import type { Proposal } from "./proposals";

const send = () => Promise.reject(new Error("not tapped"));

const markup = (proposals: readonly Proposal[]) =>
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
});
