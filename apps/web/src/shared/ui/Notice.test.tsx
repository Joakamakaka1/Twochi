import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { NoticeProvider, useNotice } from "./Notice";

describe("the notice of what was saved", () => {
  // A live region announces what is put into it, so it has to be in the page, empty, before.
  it("is in the page from the first paint, empty, and has no room of its own to push anything", () => {
    const html = renderToStaticMarkup(
      <NoticeProvider>
        <p>The screen</p>
      </NoticeProvider>,
    );

    expect(html).toContain("<p>The screen</p>");
    expect(html).toMatch(/<p[^>]*role="status"[^>]*><\/p>/);
    expect(html.match(/role="status"/g)).toHaveLength(1);
  });

  it("says nothing, and does not fail, for a feature drawn without it", () => {
    function Saver() {
      const say = useNotice();
      say("Guardado");
      return <p>Drawn</p>;
    }

    expect(renderToStaticMarkup(<Saver />)).toBe("<p>Drawn</p>");
  });
});
