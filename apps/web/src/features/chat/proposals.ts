import { texts } from "../../shared";
import type { CareAction, CareActionResult, ChatMessage, ItemKey, Need, Turn } from "../../shared";

/** What the pet asks for in a turn: the care route's body, without the key of the tap. */
export type Proposal = Turn["proposed_actions"][number];

/** A button as the chat shows it: `done` when the caretaker already gave that care. */
export type Offer = Proposal & { done?: boolean };

/** The buttons under the pet's last answer, and which answer they are for. */
export interface Asked {
  /** Names that answer, so a button tapped for one is never shown tapped for another. */
  turnKey: string;
  proposals: readonly Offer[];
}

/**
 * The buttons the chat shows, from the history: only those of the pet's answer when it is the
 * newest message (the API judges them against the pet as it is now, and marks the ones already
 * used), and none from an earlier answer, nor once the person has written after it.
 */
export function askedAfterHistory(messages: readonly ChatMessage[]): Asked | null {
  const last = messages.at(-1);
  if (last?.role !== "pet" || last.proposed_actions.length === 0) return null;
  return { turnKey: String(last.id), proposals: last.proposed_actions };
}

/** One tap on a proposed action, as the care route takes it. */
export interface ProposalTap {
  action: CareAction;
  idempotency_key: string;
  item_key?: ItemKey;
}

/** Sends a tap to the care route, the one Casa's buttons use: it answers applied or refused. */
export type SendCare = (tap: ProposalTap) => Promise<CareActionResult>;

/** What names a proposal among the turn's: its action and its item. */
export function proposalId(proposal: Proposal): string {
  return `${proposal.action}:${proposal.item_key ?? ""}`;
}

/** The button's words: what the pet asks the caretaker to do. */
export function proposalLabel({ action, item_key }: Proposal): string {
  const words = texts.chat.proposals;
  const item = item_key === null ? null : texts.care.items[item_key].toLowerCase();
  switch (action) {
    case "feed":
      return item === null ? texts.care.actions.feed : words.feed(item);
    case "play":
      return item === null ? texts.care.actions.play : words.play(item);
    case "pet":
      return words.pet;
    case "bathe":
      return words.bathe;
    case "sleep":
      return words.sleep;
    case "wake":
      return words.wake;
  }
}

function proposalTap({ action, item_key }: Proposal, key: string): ProposalTap {
  const tap = { action, idempotency_key: key };
  return item_key === null ? tap : { ...tap, item_key };
}

/** The tap on a button: sends it under a key of its own and gives the engine's answer. */
export interface ProposalTaps {
  /** The answer once it comes, or undefined, with nothing sent, while another tap is in flight. */
  tap: (proposal: Proposal) => Promise<CareActionResult> | undefined;
}

/**
 * The taps of one turn's buttons. A tap takes a fresh key, kept while it has no answer:
 * a tap that failed and is made again sends the same key, so the care applies once. One
 * tap in flight at a time, as in Casa.
 */
export function proposalTaps(send: SendCare, newKey: () => string = () => crypto.randomUUID()): ProposalTaps {
  const keys = new Map<string, string>();
  let inFlight = false;
  const run = async (proposal: Proposal) => {
    const id = proposalId(proposal);
    const key = keys.get(id) ?? newKey();
    keys.set(id, key);
    try {
      const result = await send(proposalTap(proposal, key));
      keys.delete(id);
      return result;
    } finally {
      inFlight = false;
    }
  };
  return {
    tap: (proposal) => {
      if (inFlight) return undefined;
      inFlight = true;
      return run(proposal);
    },
  };
}

/** A need a button's care raised, with the whole number Casa shows after its «+». */
export interface Raise {
  need: Need;
  amount: number;
}

// The needs in the order Casa draws them.
const NEEDS: readonly Need[] = ["hunger", "energy", "hygiene", "fun", "affection"];

/** The needs a care raised, from the deltas the engine answered with: what dropped or rounds to nothing is left out. */
export function raisesOf(deltas: CareActionResult["deltas"]): Raise[] {
  return NEEDS.flatMap((need) => {
    const amount = Math.round(deltas[need] ?? 0);
    return amount > 0 ? [{ need, amount }] : [];
  });
}

/**
 * What a tapped button says: it is done, and what it raised. Casa shows that over the pet as
 * a «+N», but on a small phone the sheet covers the pet, so the button says it too.
 */
export function proposalDone(label: string, raises: readonly Raise[]): string {
  const done = texts.chat.proposals.done(label);
  if (raises.length === 0) return done;
  const raised = raises.map(({ need, amount }) => texts.care.raisedNeed(texts.care.needs[need], amount));
  return `${done} · ${texts.care.raisedNeeds(raised.join(", "))}`;
}
