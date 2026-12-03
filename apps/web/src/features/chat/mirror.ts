import { texts } from "../../shared";
import type { MarkWords } from "./AnswerMarks";

/** What the pet is called in the mirror: the Ficha does not carry its name. */
export const mirrorPetName = texts.mirror.petName;

export interface SheetWords {
  title: string;
  empty: string;
  placeholder: string;
  thinking: string;
  marks: MarkWords;
}

/**
 * The words of the chat sheet: the caretaker's talk with the pet, or the mirror, where the person
 * a pet represents tries how it sounds (ADR 0031). The sheet is the same; only these change.
 */
export function sheetWords(mirror: boolean, petName: string): SheetWords {
  if (mirror) {
    return {
      title: texts.mirror.title,
      empty: texts.mirror.empty,
      placeholder: texts.mirror.placeholder,
      thinking: texts.mirror.thinking,
      marks: texts.mirror.marks,
    };
  }
  return {
    title: texts.chat.title(petName),
    empty: texts.chat.empty(petName),
    placeholder: texts.chat.placeholder(petName),
    thinking: texts.chat.thinking(petName),
    marks: { group: texts.chat.marks.group(petName), verdicts: texts.chat.marks.verdicts },
  };
}
