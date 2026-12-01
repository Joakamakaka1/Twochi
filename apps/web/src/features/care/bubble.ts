import { phrases, texts } from "../../shared";
import type { CareAction, CareActionResult, Home, Mood, Need, Pet } from "../../shared";
import { lowestNeed, mostUrgent } from "./needBars";
import type { NeedBar } from "./needBars";
import { trayFor } from "./tray";
import { quietDuringTickles } from "./touch";

/** How long the pet talks about what just happened before its state takes the bubble back. */
export const BUBBLE_MS = 4000;

/**
 * The pet as Casa shows it at `now` (milliseconds since the epoch). `round` is how many
 * times the bubble at rest has moved on to another phrase since its luck was drawn, and
 * `careFailed` that a care action failed and its error is still on screen.
 */
export interface BubbleState {
  pet: Pick<Pet, "mood" | "asleep"> & Pick<NonNullable<Home["pet"]>, "discovered">;
  bars: readonly NeedBar[];
  now: number;
  round: number;
  careFailed: boolean;
}

/** The part of the day at the device's local time. */
export type DayPart = "morning" | "afternoon" | "night";

/** Morning from 6 hours, afternoon from 12 and night from 20, in the device's local time. */
export function dayPart(now: number): DayPart {
  const hour = new Date(now).getHours();
  if (hour >= 6 && hour < 12) return "morning";
  return hour >= 12 && hour < 20 ? "afternoon" : "night";
}

// Awake from 22 hours to 5 with nothing urgent, it sometimes asks to go to bed.
function lateAtNight(now: number): boolean {
  const hour = new Date(now).getHours();
  return hour >= 22 || hour < 5;
}

// Whether a tray (feeding or playing) still has something the caretaker never gave.
function somethingUntried({ discovered }: BubbleState["pet"]): boolean {
  return [...trayFor("feed", discovered), ...trayFor("play", discovered)].some((item) => item.seen === null);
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

function gcd(a: number, b: number): number {
  return b === 0 ? a : gcd(b, a % b);
}

// The phrase of `list` for this `round` of the bubble at rest. The luck (in [0, 1), as
// Math.random) sets where it starts and how many it skips each round, a step that is
// coprime with the list so every phrase comes up, and never the one just said.
function rotated<T>(list: readonly [T, ...T[]], round: number, luck: number): T {
  const size = list.length;
  const scaled = Math.min(luck, 0.999_999_999) * size;
  const start = Math.floor(scaled);
  const steps = Array.from({ length: size - 1 }, (_, index) => index + 1).filter((step) => gcd(step, size) === 1);
  const step = steps[Math.floor((scaled - start) * steps.length)] ?? 1;
  return list[(start + round * step) % size] ?? list[0];
}

// The need each of these care actions raises: what a reply of «lleno» is about.
const RAISES = { feed: "hunger", play: "fun", bathe: "hygiene" } as const satisfies Partial<Record<CareAction, Need>>;

function raisesANeed(action: CareAction): action is keyof typeof RAISES {
  return action in RAISES;
}

// Whether the API's deltas say `need` rose. Needs drift down all the time, so a full one
// is a hair under 100 and its delta a hair over 0: a rise that rounds to 0 is no rise.
function rose(result: CareActionResult, need: Need): boolean {
  return Math.round(result.deltas[need] ?? 0) > 0;
}

/**
 * The need the bubble hints at for `need`: the same, except fun when the energy asks for
 * rest too. Playing costs energy, and a pet with none cannot play (the engine refuses),
 * so sleeping is what lets it play again.
 */
function hintFor(need: Need, bars: readonly NeedBar[]): Need {
  const tired = bars.some((bar) => bar.need === "energy" && bar.asks);
  return need === "fun" && tired ? "energy" : need;
}

// Whether the pet still lacks affection: it asks for it, or it is sick and it is what it
// lacks most (the sick bubble then asks for it).
function lacksAffection({ pet, bars }: BubbleState): boolean {
  const asks = bars.some((bar) => bar.need === "affection" && bar.asks);
  return asks || (pet.mood === "sick" && lowestNeed(bars) === "affection");
}

function outcomePhrase(outcome: LastOutcome, state: BubbleState, random: () => number): string {
  if (outcome.action === "tickle") return pick(phrases.tickles, random);
  const { action, result } = outcome;
  if (result.sickness === "healed") return pick(phrases.healed, random);
  // Touched or petted asleep, it grumbles and goes on sleeping.
  if (action === "pet" && result.rejection === "asleep") return pick(phrases.grumble, random);
  if (result.rejection !== null) return pick(phrases.rejections[result.rejection], random);
  // Applied but it raised nothing: the need was already full, and it says so instead of
  // reacting to what it was given.
  if (raisesANeed(action) && !rose(result, RAISES[action])) return pick(phrases.full[action], random);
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
  if (action === "pet" && !rose(result, "affection")) {
    return pick(lacksAffection(state) ? phrases.petLater : phrases.enough, random);
  }
  // Waking and sleeping greet the time of day.
  if (action === "wake") return pick(phrases.woke[dayPart(state.now)], random);
  if (action === "sleep") return pick(phrases.slept[dayPart(state.now)], random);
  return pick(phrases.applied[action], random);
}

// Nothing urgent: its mood, and sometimes, when it fits, a suggestion to go to bed or an
// invitation to try something new among the phrases.
function moodPhrase(mood: Exclude<Mood, "sick">, state: BubbleState, luck: number): string {
  const pool = [
    ...phrases.moods[mood],
    ...(lateAtNight(state.now) ? phrases.bedtime : []),
    ...(somethingUntried(state.pet) ? phrases.tryNew : []),
  ] as const;
  return rotated(pool, state.round, luck);
}

function statePhrase(state: BubbleState, luck: number): string {
  const { pet, bars } = state;
  if (pet.asleep) return rotated(phrases.asleep[dayPart(state.now)], state.round, luck);
  if (pet.mood === "sick") return rotated(phrases.sick[hintFor(lowestNeed(bars), bars)], state.round, luck);
  const urgent: Need | null = mostUrgent(bars);
  if (urgent !== null) return rotated(phrases.asks[hintFor(urgent, bars)], state.round, luck);
  return moodPhrase(pet.mood, state, luck);
}

/**
 * What the pet says (GLOSSARY.md, «Bocadillo»), in order: something neutral while a care
 * action has failed (unless it sleeps), the last outcome (tickles included) for a few
 * seconds, asleep, sick with a hint of what it lacks most, the most urgent request under
 * 30, and its mood. `random` picks among the phrases of that situation; at rest, the
 * state's `round` moves it on to another one.
 */
export function chooseBubble(state: BubbleState, last: LastOutcome | null, random: () => number): string {
  if (state.careFailed && !state.pet.asleep) return rotated(phrases.careTrouble, state.round, random());
  const outcome = currentOutcome(last, state.now);
  return outcome !== null ? outcomePhrase(outcome, state, random) : statePhrase(state, random());
}

/**
 * What the bubble is about, whichever phrase of it comes up: each outcome, the failure of
 * a care action, or the state (asleep, what it lacks when sick, what it asks for, its
 * mood). It stays the same while only the round or the clock moves the phrase on.
 */
export function bubbleSituation(state: BubbleState, last: LastOutcome | null): string {
  const { pet, bars } = state;
  if (state.careFailed && !pet.asleep) return "failure";
  const outcome = currentOutcome(last, state.now);
  if (outcome !== null) return `outcome:${String(outcome.at)}`;
  if (pet.asleep) return "asleep";
  if (pet.mood === "sick") return `sick:${hintFor(lowestNeed(bars), bars)}`;
  const urgent: Need | null = mostUrgent(bars);
  return urgent !== null ? `asks:${hintFor(urgent, bars)}` : `mood:${pet.mood}`;
}

/** What a screen reader was last told about the bubble, and what it was about. */
export interface Spoken {
  situation: string;
  text: string;
}

/**
 * What a screen reader is told after `before`: the phrase when it is about something new,
 * what it was told when only the phrase moved on by itself (the rounds), which would be
 * chatter nobody asked for.
 */
export function spoken(before: Spoken | null, situation: string, text: string): Spoken {
  return before?.situation === situation ? before : { situation, text };
}
