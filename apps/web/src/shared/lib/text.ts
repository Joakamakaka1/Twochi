// The one rule for what a person writes, as the API applies it (apps/api, text.py). Hidden
// are the controls, the format characters and the line and paragraph separators (but
// what each use keeps: a message its line breaks, a sample the joiner inside emoji); the
// variation selectors (but one emoji or text selector right after a base); the combining
// grapheme joiner; more than MAX_MARKS combining marks on a base, or one with no base;
// tag characters, but a whole subdivision flag; and the unassigned code points no
// Unicode will ever draw. The front drops what is hidden, so a
// pasted text never ends in a 422. Something to read is a letter, digit, punctuation mark
// or symbol other than the fillers that look blank, or a code point this side's Unicode
// does not know yet, as the API counts it: the two sides may run different Unicodes.

export const LINE_BREAK = "\n";
export const JOINER = "\u200d";

const MAX_MARKS = 4;

const HIDDEN = /^[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]$/u;
const MARK = /^[\p{Mn}\p{Me}]$/u;
const READABLE = /^[\p{L}\p{N}\p{P}\p{S}\p{Cn}]$/u;
const FILLERS = new Set(["\u115f", "\u1160", "\u3164", "\uffa0", "\u2800"]);
const EMOJI_SELECTORS = new Set(["\ufe0e", "\ufe0f"]);
const GRAPHEME_JOINER = "\u034f";
const BLACK_FLAG = "\u{1f3f4}";
const CANCEL_TAG = "\u{e007f}";

const codeOf = (character: string) => character.codePointAt(0) ?? 0;
const isTagSpec = (character: string | undefined) =>
  character !== undefined && codeOf(character) >= 0xe0020 && codeOf(character) <= 0xe007e;
const isTag = (character: string) => codeOf(character) >= 0xe0000 && codeOf(character) <= 0xe007f;
// Unassigned code points no Unicode will ever draw: the unassigned default ignorables
// (U+2065, U+FFF0 to U+FFF8, the rest of U+E0000 to U+E0FFF) and the noncharacters.
const neverShows = (character: string) => {
  const code = codeOf(character);
  return (
    code === 0x2065 ||
    (code >= 0xfff0 && code <= 0xfff8) ||
    (code >= 0xe0000 && code <= 0xe0fff) ||
    (code >= 0xfdd0 && code <= 0xfdef) ||
    (code & 0xfffe) === 0xfffe
  );
};
const isVariationSelector = (character: string) => {
  const code = codeOf(character);
  return (code >= 0xfe00 && code <= 0xfe0f) || (code >= 0xe0100 && code <= 0xe01ef);
};

type After = "start" | "base" | "selector" | "mark" | "other";

/** `text` without what it hides, but what `keep` names. */
export function dropInvisible(text: string, keep = ""): string {
  const characters = Array.from(text);
  const kept: string[] = [];
  let after: After = "start";
  let marks = 0;
  for (let i = 0; i < characters.length; i++) {
    const character = characters[i] ?? "";
    if (character === BLACK_FLAG) {
      let end = i + 1;
      while (isTagSpec(characters[end])) end++;
      // A whole flag stays; a flag cut short keeps only its black flag.
      if (end > i + 1 && characters[end] === CANCEL_TAG) kept.push(...characters.slice(i, end + 1));
      else kept.push(character);
      i = end > i + 1 && characters[end] === CANCEL_TAG ? end : end - 1;
      after = "base";
      marks = 0;
    } else if (keep.includes(character)) {
      kept.push(character);
      after = "other";
      marks = 0;
    } else if (isTag(character)) {
      continue;
    } else if (EMOJI_SELECTORS.has(character)) {
      if (after !== "base") continue;
      kept.push(character);
      after = "selector";
    } else if (
      isVariationSelector(character) ||
      character === GRAPHEME_JOINER ||
      neverShows(character) ||
      HIDDEN.test(character)
    ) {
      continue;
    } else if (MARK.test(character)) {
      if (after === "start" || after === "other" || marks === MAX_MARKS) continue;
      kept.push(character);
      after = "mark";
      marks++;
    } else {
      kept.push(character);
      after = "base";
      marks = 0;
    }
  }
  return kept.join("");
}

/** Whether `text` has something to read, as the API counts it. */
export function hasSomethingToRead(text: string): boolean {
  return Array.from(text).some((character) => !FILLERS.has(character) && READABLE.test(character));
}
