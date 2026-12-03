import { describe, expect, it } from "vitest";

import { texts } from "../../shared";
import { mirrorPetName, sheetWords } from "./mirror";

describe("sheetWords", () => {
  it("names the caretaker's chat after the pet", () => {
    const words = sheetWords(false, "Bruno");
    expect(words.title).toBe(texts.chat.title("Bruno"));
    expect(words.placeholder).toBe(texts.chat.placeholder("Bruno"));
    expect(words.marks.verdicts.not_me).toBe("Eso no lo diría");
  });

  it("speaks of «tu mascota» in the mirror, whatever name it is given", () => {
    const words = sheetWords(true, "Bruno");
    expect(JSON.stringify(words)).not.toContain("Bruno");
    expect(words.title).toBe(texts.mirror.title);
    expect(words.thinking).toContain(mirrorPetName);
  });

  it("offers «eso no lo diría yo» on every answer of the mirror", () => {
    expect(sheetWords(true, mirrorPetName).marks.verdicts.not_me).toBe("Eso no lo diría yo");
  });
});
