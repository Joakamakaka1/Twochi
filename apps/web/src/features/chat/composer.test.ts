import { describe, expect, it } from "vitest";

import { boxAfter } from "./composer";

describe("what the message box holds", () => {
  it("is emptied the moment the message goes, so it never looks unsent", () => {
    expect(boxAfter("Hola, Bru", { kind: "sent" })).toBe("");
  });

  it("is left alone when the pet has answered: what was written meanwhile is the next message", () => {
    expect(boxAfter("y por cierto", { kind: "answered" })).toBe("y por cierto");
    expect(boxAfter("", { kind: "answered" })).toBe("");
  });

  it("gets the message back when it failed and nothing was written since", () => {
    expect(boxAfter("", { kind: "failed", sent: "Hola, Bru" })).toBe("Hola, Bru");
    expect(boxAfter("  \n", { kind: "failed", sent: "Hola, Bru" })).toBe("Hola, Bru");
  });

  it("keeps what was written since when the message failed, with the lost one ahead of it", () => {
    expect(boxAfter("y por cierto", { kind: "failed", sent: "Hola, Bru" })).toBe("Hola, Bru\ny por cierto");
  });

  it("follows the whole of a sending that fails: typing meanwhile is never lost", () => {
    const sent = "Hola, Bru";
    const emptied = boxAfter(sent, { kind: "sent" });
    const written = `${emptied}otra cosa`;

    expect(boxAfter(written, { kind: "failed", sent })).toBe("Hola, Bru\notra cosa");
  });
});
