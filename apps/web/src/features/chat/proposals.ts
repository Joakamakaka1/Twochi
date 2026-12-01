import { phrases, texts } from "../../shared";
import type { CareAction, CareActionResult, ItemKey, Turn } from "../../shared";

/** What the pet asks for in a turn: the care route's body, without the key of the tap. */
export type Proposal = Turn["proposed_actions"][number];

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

// One of several phrases; `random` is in [0, 1), as Math.random.
function pick<T>(list: readonly [T, ...T[]], random: () => number): T {
  const index = Math.min(Math.floor(random() * list.length), list.length - 1);
  return list[index] ?? list[0];
}

// Morning from 6 hours, afternoon from 12 and night from 20, in the device's local time: the
// parts of the day that Casa's bubble says going to bed and waking up by.
function partOfDay(now: Date): "morning" | "afternoon" | "night" {
  const hour = now.getHours();
  if (hour >= 6 && hour < 12) return "morning";
  return hour >= 12 && hour < 20 ? "afternoon" : "night";
}

/**
 * What the pet says once the engine answered the tap, in the words of its bubble in Casa:
 * why it did not, how it took what it was given, or a thanks.
 */
export function outcomePhrase(
  result: CareActionResult,
  proposal: Proposal,
  random: () => number,
  now: Date = new Date(),
): string {
  if (result.rejection !== null) return pick(phrases.rejections[result.rejection], random);
  if (result.reaction !== null) {
    const kind = proposal.action === "play" ? "activity" : "food";
    const phrase = pick(phrases.reactions[kind][result.reaction.affinity], random);
    return phrase(texts.care.items[result.reaction.item_key]);
  }
  if (proposal.action === "sleep") return pick(phrases.slept[partOfDay(now)], random);
  if (proposal.action === "wake") return pick(phrases.woke[partOfDay(now)], random);
  return pick(phrases.applied[proposal.action], random);
}
