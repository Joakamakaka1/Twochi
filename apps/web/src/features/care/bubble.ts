import { phrases, texts } from "../../shared";
import type { CareAction, CareActionResult, Mood, Need, Pet } from "../../shared";
import { lowestNeed, mostUrgent } from "./needBars";
import type { NeedBar } from "./needBars";
import { quietDuringTickles } from "./touch";

/** How long the pet talks about what just happened before its state takes the bubble back. */
export const BUBBLE_MS = 4000;

/** The pet as Casa shows it at `now` (milliseconds since the epoch). */
export interface BubbleState {
  pet: Pick<Pet, "mood" | "asleep">;
  bars: readonly NeedBar[];
  now: number;
}

/**
 * What just happened to the pet: the last care action the engine applied or refused, and
 * when it came back, or tickles (GLOSSARY.md, «Cosquillas»), which only happen on screen.
 */
export type LastOutcome = { action: CareAction; result: CareActionResult; at: number } | { action: "tickle"; at: number };

/** The last outcome while the pet still talks about it, or null once it is over. */
export function currentOutcome(last: LastOutcome | null, now: number): LastOutcome | null {
  return last !== null && now < last.at + BUBBLE_MS ? last : null;
}

/**
 * The outcome after a tickle at `at`: the giggle in course while the fit goes on, so the
 * bubble keeps its words and is not announced on every touch; a new one otherwise.
 */
export function tickled(last: LastOutcome | null, at: number): LastOutcome {
  const outcome = currentOutcome(last, at);
  return outcome?.action === "tickle" ? outcome : { action: "tickle", at };
}

/**
 * The outcome after the engine answered `action` at `at`: the giggle in course when the
 * answer adds nothing to it (quietDuringTickles), the answer otherwise.
 */
export function heard(last: LastOutcome | null, action: CareAction, result: CareActionResult, at: number): LastOutcome {
  const outcome = currentOutcome(last, at);
  if (outcome?.action === "tickle" && quietDuringTickles(action, result)) return outcome;
  return { action, result, at };
}

/** Whether the pet is still talking about having healed: it celebrates meanwhile. */
export function celebrating(last: LastOutcome | null, now: number): boolean {
  const outcome = currentOutcome(last, now);
  return outcome !== null && outcome.action !== "tickle" && outcome.result.sickness === "healed";
}

/**
 * Names what the bubble says: each outcome its own, so the same phrase after a second
 * outcome is said again; the state's once the outcome is over.
 */
export function bubbleKey(last: LastOutcome | null, now: number): string {
  const outcome = currentOutcome(last, now);
  return outcome === null ? "state" : `outcome:${String(outcome.at)}`;
}

// One of several phrases; `random` is in [0, 1), as Math.random.
function pick<T>(list: readonly [T, ...T[]], random: () => number): T {
  const index = Math.min(Math.floor(random() * list.length), list.length - 1);
  return list[index] ?? list[0];
}

// Below this energy the pet cannot play. The engine's number (MIN_PLAY_ENERGY): the API
// does not send it, and a hint that sends the pet to play it cannot do would be a loop.
const MIN_PLAY_ENERGY = 10;

// The need each of these care actions raises: what a reply of «lleno» is about.
const RAISES = { feed: "hunger", play: "fun", bathe: "hygiene" } as const satisfies Partial<Record<CareAction, Need>>;

/**
 * The need the bubble hints at for `need`: the same, except fun when there is no energy
 * to play, as sleeping is what lets it play again.
 */
function hintFor(need: Need, bars: readonly NeedBar[]): Need {
  const energy = bars.find((bar) => bar.need === "energy");
  return need === "fun" && energy !== undefined && energy.value < MIN_PLAY_ENERGY ? "energy" : need;
}

// Whether the state's bubble asks for affection: sick, when it is what it lacks most, and
// otherwise when it is under 30 (the same threshold as every request).
function asksForAffection({ pet, bars }: BubbleState): boolean {
  if (pet.mood === "sick") return lowestNeed(bars) === "affection";
  return bars.some((bar) => bar.need === "affection" && bar.asks);
}

function outcomePhrase(outcome: LastOutcome, state: BubbleState, random: () => number): string {
  if (outcome.action === "tickle") return pick(phrases.tickles, random);
  const { action, result } = outcome;
  if (result.sickness === "healed") return pick(phrases.healed, random);
  // Touched or petted asleep, it grumbles and goes on sleeping.
  if (action === "pet" && result.rejection === "asleep") return pick(phrases.grumble, random);
  if (result.rejection !== null) return pick(phrases.rejections[result.rejection], random);
  // The action was applied but raised nothing, as the API's deltas say: the need was
  // already full, and it says so instead of reacting to what it was given. Needs drift
  // down all the time, so a full one is a hair under 100 and the delta a hair over 0: a
  // rise that rounds to 0 is no rise.
  if (
    (action === "feed" || action === "play" || action === "bathe") &&
    Math.round(result.deltas[RAISES[action]] ?? 0) <= 0
  ) {
    return pick(phrases.full[action], random);
  }
  // What it was given goes before falling sick: the sick look already shows, and the
  // sick bubble comes once this one is over.
  if (result.reaction !== null) {
    const kind = action === "play" ? "activity" : "food";
    const phrase = pick(phrases.reactions[kind][result.reaction.affinity], random);
    return phrase(texts.care.items[result.reaction.item_key]);
  }
  if (result.sickness === "fell_sick") return pick(phrases.fellSick, random);
  // The API's deltas say whether the petting raised the affection; the engine decides.
  // When it did not and the pet still lacks affection, it is the hour's limit: later.
  if (action === "pet" && (result.deltas.affection ?? 0) <= 0) {
    return pick(asksForAffection(state) ? phrases.petLater : phrases.enough, random);
  }
  return pick(phrases.applied[action], random);
}

function moodPhrase(mood: Exclude<Mood, "sick">, random: () => number): string {
  return pick(phrases.moods[mood], random);
}

function statePhrase(state: BubbleState, random: () => number): string {
  const { pet, bars } = state;
  if (pet.asleep) return pick(phrases.asleep, random);
  if (pet.mood === "sick") return pick(phrases.sick[hintFor(lowestNeed(bars), bars)], random);
  const urgent: Need | null = mostUrgent(bars);
  if (urgent !== null) return pick(phrases.asks[hintFor(urgent, bars)], random);
  return moodPhrase(pet.mood, random);
}

/**
 * What the pet says (GLOSSARY.md, «Bocadillo»), in order: the last outcome (tickles
 * included) for a few seconds, asleep, sick with a hint of what it lacks most, the most
 * urgent request under 30, and its mood. `random` picks among the phrases of that situation.
 */
export function chooseBubble(state: BubbleState, last: LastOutcome | null, random: () => number): string {
  const outcome = currentOutcome(last, state.now);
  return outcome !== null ? outcomePhrase(outcome, state, random) : statePhrase(state, random);
}
