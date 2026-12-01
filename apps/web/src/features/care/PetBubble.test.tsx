import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { PetBubble } from "./PetBubble";

const render = (text: string | null) => renderToStaticMarkup(<PetBubble text={text} id="state" situation="mood:happy" />);

describe("PetBubble", () => {
  it("shows the phrase in a bubble that screen readers skip", () => {
    const html = render("¡Qué bien!");

    expect(html).toMatch(/<p[^>]*aria-hidden="true"[^>]*>¡Qué bien!<\/p>/);
  });

  it("tells screen readers the phrase from a live region that holds nothing but it", () => {
    const html = render("¡Qué bien!");

    expect(html).toMatch(/<div[^>]*role="status"[^>]*><span>¡Qué bien!<\/span><\/div>/);
  });

  it("has the live region even with nothing to say", () => {
    expect(render(null)).toMatch(/<div[^>]*role="status"[^>]*><\/div>/);
  });
});
