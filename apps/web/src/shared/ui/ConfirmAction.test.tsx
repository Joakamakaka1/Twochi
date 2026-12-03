import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ConfirmAction } from "./ConfirmAction";
import { texts } from "./texts";

function markup(busy = false) {
  return renderToStaticMarkup(
    <ConfirmAction
      label={texts.persona.delete}
      name={texts.persona.deleting("Odia el cilantro")}
      question={texts.persona.deleteQuestion("Odia el cilantro")}
      keep={texts.persona.keep}
      confirm={texts.persona.confirmDelete}
      busy={busy}
      onConfirm={() => undefined}
    />,
  );
}

describe("ConfirmAction", () => {
  it("is only its button until it is tapped: the question comes in the button's own place", () => {
    const html = markup();

    expect(html.match(/<button/g)).toHaveLength(1);
    expect(html).toContain('aria-label="Borrar «Odia el cilantro»"');
    expect(html).toContain(">Borrar<");
    expect(html).not.toContain("¿Borrar");
    expect(html).not.toContain('role="group"');
  });
});

// TWO-132: borrar un rasgo, olvidar un recuerdo y cerrar sesión ask the same way.
describe("the three confirmations", () => {
  it("answer with «Sí, …» to a question in the form «¿…?», and keep the other way out under one word each", () => {
    const confirms = [texts.persona.confirmDelete, texts.memories.confirmForget, texts.auth.signOutConfirm];
    const questions = [texts.persona.deleteQuestion("x"), texts.memories.forgetQuestion("x"), texts.auth.signOutAsk];

    for (const confirm of confirms) expect(confirm).toMatch(/^Sí, \S+/);
    for (const question of questions) expect(question).toMatch(/^¿.+\?$/);
    expect(texts.persona.keep).toBe(texts.memories.keep);
    expect(texts.auth.signOutKeep).toMatch(/^\S+$/);
  });
});
