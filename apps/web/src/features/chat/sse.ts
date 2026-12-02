// Server-Sent Events, read by hand: the browser's EventSource cannot send a POST with its own
// headers, so the turn is read from a fetch body and cut into events here. Pure: the network's
// chunks go in, in any size, and the events come out.

/** One event of the stream: its name (`message` when it has none) and its data lines joined. */
export interface SseEvent {
  event: string;
  data: string;
}

export interface SseParse {
  events: SseEvent[];
  /** What is not an event yet: give it back with the next chunk. */
  rest: string;
}

const LINE_ENDINGS = /\r\n?/g;

/**
 * The events in `buffered` plus `chunk`, and what is left over. An event ends with a blank line;
 * the three line endings (LF, CRLF, CR) are all taken. Comments (lines that start with a colon)
 * are no event: they only keep the line alive. A field it does not know is ignored.
 */
export function parseSse(buffered: string, chunk: string): SseParse {
  let text = buffered + chunk;
  // A CR at the very end may be the first half of a CRLF: it waits for the next chunk.
  const held = text.endsWith("\r") ? "\r" : "";
  if (held !== "") text = text.slice(0, -1);
  const blocks = text.replace(LINE_ENDINGS, "\n").split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: SseEvent[] = [];
  for (const block of blocks) {
    const event = readBlock(block);
    if (event !== null) events.push(event);
  }
  return { events, rest: rest + held };
}

function readBlock(block: string): SseEvent | null {
  let event = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    let value = colon < 0 ? "" : line.slice(colon + 1);
    // One space after the colon is part of the syntax, not of the value.
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
  }
  return data.length === 0 ? null : { event, data: data.join("\n") };
}
