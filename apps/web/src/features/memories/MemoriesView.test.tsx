import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Memories, Memory } from "../../shared";
import type { MemoriesState } from "./memories";
import { MemoriesView } from "./MemoriesView";

const FIRST = "00000000-0000-4000-8000-000000000a01";
const SECOND = "00000000-0000-4000-8000-000000000a02";
const THIRD = "00000000-0000-4000-8000-000000000a03";

function memory(id: string, content: string, visibility: Memory["visibility"] = "speaker"): Memory {
  return { id, content, visibility, created_at: "2026-12-02T10:00:00Z" };
}

const memories: Memories = {
  mine: [memory(FIRST, "Tiene un perro."), memory(SECOND, "Es alérgico al polen.", "couple")],
  shared_with_my_pet: [memory(THIRD, "Odia el cilantro.", "couple")],
};

function markup(
  state: MemoriesState,
  extra: { saving?: string | null; failure?: string | null; petName?: string | null } = {},
) {
  return renderToStaticMarkup(
    <MemoriesView
      state={state}
      petName={extra.petName ?? null}
      saving={extra.saving ?? null}
      failure={extra.failure ?? null}
      onToggle={() => undefined}
      onForget={() => undefined}
      onRetry={() => undefined}
    />,
  );
}

const ready: MemoriesState = { kind: "ready", memories };

describe("the Recuerdos screen", () => {
  it("has its heading, so focus has somewhere to land", () => {
    for (const state of [{ kind: "loading" }, ready] as const) {
      const html = markup(state);

      expect(html).toContain("<h1");
      expect(html).toContain("Recuerdos");
    }
  });

  it("says it is loading, with nothing to press", () => {
    const html = markup({ kind: "loading" });

    expect(html).toContain("Cargando…");
    expect(html).not.toContain("<button");
    expect(html).not.toContain("<h2");
  });

  it("says why it failed, as an alert, with a way to try again", () => {
    const html = markup({ kind: "failed", message: "Sin conexión. En cuanto vuelva la red, se recupera sola.", retrying: false });

    expect(html).toMatch(/role="alert"[^>]*>Sin conexión/);
    expect(html).toContain("Reintentar");
    expect(html).not.toContain("<h2");
  });

  it("does not let a second retry go while one is in flight, and keeps the button for focus", () => {
    const html = markup({ kind: "failed", message: "Algo ha fallado. Inténtalo de nuevo.", retrying: true });

    expect(html).toMatch(/<button[^>]*aria-disabled="true"[^>]*>Reintentar/);
  });

  it("shows the two lists, each under its own heading, the first with the name of the pet they care for", () => {
    const html = markup(ready, { petName: "Bru" });

    expect(html).toContain("Lo que le has contado a Bru");
    expect(html).toContain("Lo que tu pareja ha compartido con tu mascota");
    expect(html.indexOf("Lo que le has contado a Bru")).toBeLessThan(
      html.indexOf("Lo que tu pareja ha compartido con tu mascota"),
    );
    expect(html.match(/<h2/g)).toHaveLength(2);
    expect(html).toContain("Tiene un perro.");
    expect(html).toContain("Es alérgico al polen.");
    expect(html).toContain("Odia el cilantro.");
  });

  it("gives each of the person's own memories a button to share it and one to forget it, named for the memory", () => {
    const html = markup(ready);

    expect(html.match(/<button/g)).toHaveLength(4);
    expect(html).toContain('aria-label="Compartir «Tiene un perro.» con tu pareja"');
    expect(html).toContain('aria-label="Dejar de compartir «Es alérgico al polen.»"');
    expect(html).toContain('aria-label="Olvidar «Tiene un perro.»"');
    expect(html).toContain('aria-label="Olvidar «Es alérgico al polen.»"');
    expect(html.match(/>Olvida esto</g)).toHaveLength(2);
    expect(html).toContain("Solo tú");
    expect(html).toContain("Compartido con tu pareja");
  });

  it("shows what the partner shared as read only: no button next to it", () => {
    const html = markup({
      kind: "ready",
      memories: { mine: [], shared_with_my_pet: [memory(THIRD, "Odia el cilantro.", "couple")] },
    });

    expect(html).toContain("Odia el cilantro.");
    expect(html).not.toContain("<button");
  });

  it("explains an empty list instead of leaving a blank", () => {
    const html = markup({ kind: "ready", memories: { mine: [], shared_with_my_pet: [] } }, { petName: "Bru" });

    expect(html).toContain("Bru todavía no recuerda nada de lo que le has contado. Cuando charles con Bru");
    expect(html).toContain("Tu pareja aún no ha compartido nada con tu mascota.");
    expect(html.match(/<h2/g)).toHaveLength(2);
  });

  it("asks nothing yet: the question comes only when a memory is asked to be forgotten", () => {
    const html = markup(ready);

    expect(html).not.toContain("¿Olvidar");
    expect(html).not.toContain("Conservar");
    expect(html).not.toContain('role="group"');
  });

  it("holds every button while a change is in flight, and marks the one being saved as busy", () => {
    const html = markup(ready, { saving: FIRST });

    expect(html.match(/aria-disabled="true"/g)).toHaveLength(4);
    expect(html.match(/aria-busy="true"/g)).toHaveLength(1);
    expect(html).toMatch(/aria-label="Compartir «Tiene un perro\.» con tu pareja"[^>]*aria-busy="true"/);
  });

  it("holds nothing when no change is in flight", () => {
    const html = markup(ready);

    expect(html).not.toContain("aria-disabled");
    expect(html).not.toContain("aria-busy");
  });

  it("shows a failed write as an alert; what was saved is said by the shell's own notice", () => {
    const html = markup(ready, { failure: "Algo ha fallado. Inténtalo de nuevo." });

    expect(html).toMatch(/role="alert"[^>]*>Algo ha fallado/);
    expect(html).not.toContain('role="status"');
  });

  it("does not call a screen of recuerdos «memoria», nor the pet they care for «tu mascota»", () => {
    const html = markup(ready, { petName: "Bru" });

    expect(html).not.toContain("memoria");
    expect(html.match(/tu mascota/g)).toHaveLength(2);
    expect(html).toContain("Bru guarda lo que le has contado");
  });

  it("falls back to the pet they care for while the name is not known", () => {
    const html = markup(ready);

    expect(html).toContain("Lo que le has contado a la mascota que cuidas");
  });
});
