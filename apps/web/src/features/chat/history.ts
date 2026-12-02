import type { ChatMessage, ChatMessages } from "../../shared";

/**
 * The history's pages as one list, oldest first. The query keeps the pages in the order
 * they were fetched, the newest first, and each page reads oldest first.
 */
export function historyMessages(pages: readonly ChatMessages[] | undefined): ChatMessage[] {
  return [...(pages ?? [])].reverse().flatMap((page) => page.messages);
}

/** The message to ask the page before this one for, or undefined on the first of the history. */
export function olderPageParam(page: ChatMessages): number | undefined {
  return page.next_before ?? undefined;
}

/** The list as it was before its lines changed, and as it is after. */
export interface Viewport {
  firstKey: string | null;
  lastKey: string | null;
  scrollTop: number;
  scrollHeight: number;
}

/** The newest line's place in the list: its top from the list's own top, and its height. */
export interface LastLine {
  top: number;
  height: number;
}

/**
 * Whether an element of the sheet has a height to measure. The sheet is a dialog: until it is open
 * nothing in it has one, and anything measured then says nothing about the lines.
 */
export function isLaidOut(list: { clientHeight: number }): boolean {
  return list.clientHeight > 0;
}

/**
 * Where the list scrolls once its lines changed, or null to leave it where it is: to the
 * newest line when it is first filled or a line arrives, and by what the older lines
 * added when they come above, so the line being read stays in sight. A newest line taller
 * than the list (a pet's answer with its marks, in a small sheet) is read from its start:
 * what is at its end is a pair of buttons, not the text. A list not laid out is left alone.
 */
export function scrollTopAfter(
  before: Viewport,
  after: Pick<Viewport, "firstKey" | "lastKey" | "scrollHeight"> & { clientHeight?: number; last?: LastLine },
): number | null {
  if (after.clientHeight === 0) return null;
  if (before.firstKey === null || after.lastKey !== before.lastKey) {
    const tall = after.clientHeight !== undefined && after.last !== undefined && after.last.height > after.clientHeight;
    return tall ? (after.last?.top ?? after.scrollHeight) : after.scrollHeight;
  }
  if (after.firstKey !== before.firstKey) return before.scrollTop + after.scrollHeight - before.scrollHeight;
  return null;
}
