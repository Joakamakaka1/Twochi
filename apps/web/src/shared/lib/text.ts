// The one rule for what a person writes, as the API applies it (apps/api, text.py): no
// controls (Cc), format characters (Cf) or line and paragraph separators (Zl, Zp), but
// what each use keeps (a message its line breaks, a sample the joiner inside emoji), and
// something to read: a letter, a digit, a punctuation mark or a symbol.
const INVISIBLE = /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu;
const READABLE = /[\p{L}\p{N}\p{P}\p{S}]/u;

export const LINE_BREAK = "\n";
export const JOINER = "\u200d";

/** `text` without its invisible characters, but those in `keep`. */
export function dropInvisible(text: string, keep = ""): string {
  return text.replace(INVISIBLE, (character) => (keep.includes(character) ? character : ""));
}

/** Whether `text` has something to read: a letter, digit, punctuation mark or symbol. */
export function hasSomethingToRead(text: string): boolean {
  return READABLE.test(text);
}
