/** What happens to the message being written: it goes, it fails, or the pet answers it. */
export type BoxEvent = { kind: "sent" } | { kind: "answered" } | { kind: "failed"; sent: string };

/**
 * What the message box holds after `event`, given what it holds now. It is emptied the moment
 * the message goes (the sending, which can take as long as the pet thinks, is not the box's
 * business), and the answer leaves it alone: whatever was written meanwhile is the next message.
 * A failure gives the message back, ahead of whatever was written since: nothing typed is ever
 * overwritten, and nothing sent is lost.
 */
export function boxAfter(current: string, event: BoxEvent): string {
  switch (event.kind) {
    case "sent":
      return "";
    case "answered":
      return current;
    case "failed":
      return current.trim() === "" ? event.sent : `${event.sent}\n${current}`;
  }
}
