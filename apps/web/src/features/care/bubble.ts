import { needValueAt, phrases, texts } from "../../shared";
import type { CareAction, CareActionResult, Home, Mood, Need, Pet } from "../../shared";
import { lowestNeed, mostUrgent } from "./needBars";
import type { NeedBar } from "./needBars";
import { seeStreak } from "./streakMoment";
import type { StreakMoment, StreakSeen } from "./streakMoment";
import { trayFor } from "./tray";
import { quietDuringTickles } from "./touch";

/** How long the pet talks about what just happened before its state takes the bubble back. */
export const BUBBLE_MS = 4000;

// Under this a need is lacking enough for a soft request, and the affection low enough for
// a petting that raised nothing to be remembered as the hour's limit (above it, nobody asks
// for mimos anyway). It is the line of a happy pet, so a pet that is not happy always has
// something to ask for. The API gives no such value: it is a hint on screen, as the 30 of
// the rings (needBars.ts).
const SOFT_ASK_BELOW = 70;

// The 30 of the rings (needBars.ts): asleep and sick, with every need from here up it is
// well enough to say it feels better.
const WELL_FROM = 30;

// From this energy up a pet can still play: a play leaves it at 10 or more, so the engine
// does not refuse it (a hint on screen, not the engine's rule).
const PLAY_FROM_ENERGY = 15;

/**
 * How long the hour's limit is taken to last after a petting that raised nothing. The
 * engine counts the effective pettings of the last hour, so it ends within it, and the
 * front cannot tell when: no mimos for the whole hour is the safe side.
 */
const SPENT_PETTINGS_MS = 3_600_000;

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
  /** The couple has not cared yet (`isFirstVisit`, and no care given since): it introduces the house. */
  firstVisit?: boolean | undefined;
  /** The streak's last moment, which holds the bubble for a few seconds (`seeingStreak`). */
  saying?: StreakSaying | undefined;
}

/**
 * What the pet says of the streak, and when it begins saying it: today has just counted, the
 * record was just beaten, or the streak ended yesterday (with the days it lasted). `readAt`
 * is when Casa read it, or when the last care it had to wait for came; `at`, when the pet
 * begins to say it, is the moment Casa shows or, if a care's words are still on screen, when
 * they end (`seeingStreak`, `waitingFor`).
 */
export interface StreakSaying {
  kind: NonNullable<StreakMoment> | "ended";
  days: number;
  at: number;
  readAt: number;
}

/**
 * What a read of the streak has besides the streak: `after`, when the words of the care in
 * course end, which the streak waits for; `clock`, the time Casa is showing, which ticks
 * once a second, so it may be a moment behind the read; and `alreadySaid`, whether a moment
 * was said already (before Casa mounted again), which is not said twice.
 */
export interface StreakReading {
  after?: number | undefined;
  clock?: number | undefined;
  alreadySaid?: ((kind: StreakSaying["kind"]) => boolean) | undefined;
}

/** What Casa knows of the streak: the one it last saw (with its moments counted) and what the pet last said of it. */
export interface StreakTold {
  seen: StreakSeen | null;
  saying: StreakSaying | null;
}

// The ended streak is said the first time Casa reads it, or when it changes, while no
// other is going: the day after it broke, and then not again until it does.
function endedSaying(before: StreakSeen | null, { streak }: StreakSeen, readAt: number, at: number): StreakSaying | null {
  const isNew = before === null || before.streak.ended !== streak.ended;
  return isNew && streak.ended > 0 && streak.current === 0 ? { kind: "ended", days: streak.ended, at, readAt } : null;
}

// Casa's clock ticks each second, so what it shows is at most this far behind a read. Further
// behind it is a page that was not ticking (a hidden tab): the clock is not to be trusted.
const CLOCK_SLACK_MS = 1000;

// When a moment with no care to wait for begins: at the time Casa shows, which is the first
// thing the person sees, even when that is a moment before the read; not before the slack.
function beginsAt(readAt: number, clock: number | undefined): number {
  return Math.max(readAt - CLOCK_SLACK_MS, Math.min(readAt, clock ?? readAt));
}

/**
 * What Casa knows after reading the streak at `at`: the streak seen by `seeStreak`, the very
 * function the badge pulses with, so a moment is the same moment for both and counts once,
 * and what the pet says of it, which keeps the last thing it said until a new moment comes.
 * The same read again changes nothing. The pet begins to say a moment once the care in course
 * has had its say (`after`), and not at all if it said it already (`alreadySaid`).
 */
export function seeingStreak(
  told: StreakTold,
  streak: Home["streak"],
  readAt: number,
  { after, clock, alreadySaid }: StreakReading = {},
): StreakTold {
  const seen = seeStreak(told.seen, streak);
  if (seen === told.seen) return told;
  const moment = seen.moment;
  const at = after === undefined ? beginsAt(readAt, clock) : Math.max(readAt, after);
  const saying: StreakSaying | null =
    moment === null ? endedSaying(told.seen, seen, readAt, at) : { kind: moment, days: streak.current, at, readAt };
  return { seen, saying: saying !== null && alreadySaid?.(saying.kind) !== true ? saying : told.saying };
}

/**
 * `told` once `outcome` (a care's, or tickles) has come: a saying still to be said, or being
 * said, waits for its words and then has its 4 seconds whole (and gives the bubble up to it
 * meanwhile: `readAt` moves to the outcome). One whose time is over is not said again.
 */
export function waitingFor(told: StreakTold, outcome: LastOutcome): StreakTold {
  const { saying } = told;
  if (saying === null || outcome.at >= saying.at + BUBBLE_MS) return told;
  return {
    ...told,
    saying: { ...saying, at: Math.max(saying.at, outcome.at + BUBBLE_MS), readAt: Math.max(saying.readAt, outcome.at) },
  };
}

/**
 * Whether the pet says the streak's `saying` at `now`: for its 4 seconds from the moment it
 * begins, which is after the care it came from (the streak is read after the care that made
 * it, so that care says its words first). A sleeping pet does not say it.
 */
export function sayingDue(saying: StreakSaying, now: number, asleep: boolean): boolean {
  return !asleep && now >= saying.at && now < saying.at + BUBBLE_MS;
}

// The streak's saying while the pet holds the bubble with it: when it is due, and it gives
// way to a care that came after it was read.
function currentSaying(state: BubbleState, outcome: LastOutcome | null): StreakSaying | null {
  const { saying, now } = state;
  if (saying === undefined || !sayingDue(saying, now, state.pet.asleep)) return null;
  return outcome === null || saying.readAt >= outcome.at ? saying : null;
}

/**
 * The streak's saying that the bubble is showing at `state.now`, as `chooseBubble` decides
 * it, or null. It is the moment a saying counts as said, so one that never reaches the
 * bubble (the pet asleep, a failed care's error in the way, a care that came after it, or
 * left before it began) is said another time.
 */
export function streakShown(state: BubbleState, last: LastOutcome | null): StreakSaying | null {
  if (state.careFailed && !state.pet.asleep) return null;
  return currentSaying(state, currentOutcome(last, state.now));
}

/**
 * Whether this is the person's first visit (GLOSSARY.md, «Primera visita»): no taste
 * discovered, never a streak (best 0) and they have not cared today, whether or not the
 * partner has (`both_missing` or `you_missing`), which is all `GET /home` says of it: a
 * petting or a bath leaves no taste and no streak, but it moves `today`. Right after a care
 * Casa also stops introducing without waiting for that read (`givenCare`).
 */
export function isFirstVisit(
  pet: Pick<NonNullable<Home["pet"]>, "discovered">,
  streak: Pick<Home["streak"], "best" | "today">,
): boolean {
  const notCaredYet = streak.today === "both_missing" || streak.today === "you_missing";
  return Object.keys(pet.discovered).length === 0 && streak.best === 0 && notCaredYet;
}

/** Whether a care has been given by now: the engine applied this one, or one was before. */
export function givenCare(before: boolean, result: Pick<CareActionResult, "applied">): boolean {
  return before || result.applied;
}

/** The part of the day at the device's local time. */
export type DayPart = "morning" | "afternoon" | "night";

/** Morning from 6 hours, afternoon from 12 and night from 20, in the device's local time. */
export function dayPart(now: number): DayPart {
  const hour = new Date(now).getHours();
  if (hour >= 6 && hour < 12) return "morning";
  return hour >= 12 && hour < 20 ? "afternoon" : "night";
}

// From 21 hours to 5 it is time to go to bed: awake with nothing urgent, it invites to it.
function lateAtNight(now: number): boolean {
  const hour = new Date(now).getHours();
  return hour >= 21 || hour < 5;
}

// Whether a tray (feeding or playing) still has something the caretaker never gave.
function somethingUntried({ discovered }: BubbleState["pet"]): boolean {
  return [...trayFor("feed", discovered), ...trayFor("play", discovered)].some((item) => item.seen === null);
}

/**
 * What just happened to the pet: the last care action the engine applied or refused, and
 * when it came back, or tickles (GLOSSARY.md, «Cosquillas»), which only happen on screen.
 */
type Said = { action: CareAction; result: CareActionResult; at: number } | { action: "tickle"; at: number };

/**
 * What the bubble remembers besides the outcome: `pettingsSpentUntil`, when the hour's
 * limit on pettings is taken to end (see `heard`). Missing when it is not known to be on.
 */
export type LastOutcome = Said & { pettingsSpentUntil?: number };

// The outcome with what the bubble remembers of the pettings.
function remembering(said: Said, spentUntil: number | undefined): LastOutcome {
  return spentUntil === undefined ? said : { ...said, pettingsSpentUntil: spentUntil };
}

// Whether the pettings are taken to be spent at `now`.
function pettingsSpent(last: LastOutcome | null, now: number): boolean {
  return last?.pettingsSpentUntil !== undefined && now < last.pettingsSpentUntil;
}

// What the bubble remembers of the pettings once `action` was answered at `at`: a petting
// that raised nothing while the affection is low is the hour's limit; one that raised it
// says the limit is off; anything else changes nothing.
function spentUntilAfter(
  last: LastOutcome | null,
  action: CareAction,
  result: CareActionResult,
  at: number,
): number | undefined {
  const before = last?.pettingsSpentUntil;
  if (action !== "pet" || !result.applied) return before;
  if (rose(result, "affection")) return undefined;
  // With the affection high nobody asks for mimos, so there is nothing to remember.
  return needValueAt(result.pet.needs.affection, new Date(at)) < SOFT_ASK_BELOW ? at + SPENT_PETTINGS_MS : before;
}

/** The last outcome while the pet still talks about it, or null once it is over. */
export function currentOutcome(last: LastOutcome | null, now: number): LastOutcome | null {
  return last !== null && now < last.at + BUBBLE_MS ? last : null;
}

/** Whether two outcomes are the same event: only what the bubble remembers may differ. */
export function sameOutcome(before: LastOutcome | null, after: LastOutcome | null): boolean {
  return before !== null && after !== null && before.at === after.at && before.action === after.action;
}

/**
 * The outcome after a tickle at `at`: the giggle in course while the fit goes on, so the
 * bubble keeps its words and is not announced on every touch; a new one otherwise.
 */
export function tickled(last: LastOutcome | null, at: number): LastOutcome {
  const outcome = currentOutcome(last, at);
  return outcome?.action === "tickle" ? outcome : remembering({ action: "tickle", at }, last?.pettingsSpentUntil);
}

/**
 * The outcome after the engine answered `action` at `at`: the giggle in course when the
 * answer adds nothing to it (quietDuringTickles), the answer otherwise. Either way it
 * learns whether the hour's pettings are spent: a petting that raised nothing while the
 * affection is low says so, one that raised it says they are not, and the rest go on.
 */
export function heard(last: LastOutcome | null, action: CareAction, result: CareActionResult, at: number): LastOutcome {
  const spentUntil = spentUntilAfter(last, action, result, at);
  const outcome = currentOutcome(last, at);
  if (outcome?.action === "tickle" && quietDuringTickles(action, result)) {
    return spentUntil === outcome.pettingsSpentUntil
      ? outcome
      : remembering({ action: "tickle", at: outcome.at }, spentUntil);
  }
  return remembering({ action, result, at }, spentUntil);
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

// The phrase of `list` for this `round`, in the list's order, starting over at its end.
function inOrder<T>(list: readonly [T, ...T[]], round: number): T {
  return list[round % list.length] ?? list[0];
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

// What the bubble hints at: a need, or, when it lacks only affection and the hour's
// pettings are spent, just something it loves («loved»).
type Hint = Need | "loved";

// The bars it can be given something for: with the pettings spent, not the affection.
function givable(bars: readonly NeedBar[], spent: boolean): readonly NeedBar[] {
  return spent ? bars.filter((bar) => bar.need !== "affection") : bars;
}

/**
 * The need the bubble hints at for `need`: the same, except fun when the energy asks for
 * rest too (playing costs energy, and a pet with none cannot play: the engine refuses, so
 * sleeping is what lets it play again), and the bed goes last: when it would be sleep and
 * hunger, hygiene or affection ask too, the one it lacks most comes first; then fun, if
 * it asks and the energy still lets it play; then the bed.
 */
function hintFor(need: Need, bars: readonly NeedBar[], spent: boolean): Need {
  const tired = bars.some((bar) => bar.need === "energy" && bar.asks);
  const hinted = need === "fun" && tired ? "energy" : need;
  if (hinted !== "energy") return hinted;
  const open = givable(bars, spent);
  const first = mostUrgent(open.filter((bar) => bar.need !== "energy" && bar.need !== "fun"));
  if (first !== null) return first;
  const canPlay = bars.some((bar) => bar.need === "energy" && bar.value >= PLAY_FROM_ENERGY);
  return canPlay && open.some((bar) => bar.need === "fun" && bar.asks) ? "fun" : hinted;
}

// What it asks for awake: the most urgent need under 30 it can be given something for,
// the bed last; or something it loves when only affection asks and the pettings are spent.
function askedHint(bars: readonly NeedBar[], spent: boolean): Hint | null {
  const urgent = mostUrgent(givable(bars, spent));
  if (urgent !== null) return hintFor(urgent, bars, spent);
  return spent && bars.some((bar) => bar.need === "affection" && bar.asks) ? "loved" : null;
}

// What a sick pet hints at: what it lacks most, as asked above; affection being that and
// the pettings spent, the next need that asks, or else something it loves.
function sickHint(bars: readonly NeedBar[], spent: boolean): Hint {
  const lowest = lowestNeed(bars);
  if (spent && lowest === "affection") return askedHint(bars, true) ?? "loved";
  return hintFor(lowest, bars, spent);
}

// The need it is softly lacking, when nothing asks and it is not happy: the lowest under 70.
function softNeed(state: BubbleState, spent: boolean): Need | null {
  if (state.pet.mood === "happy") return null;
  const open = givable(state.bars, spent);
  const lowest = lowestNeed(open);
  const value = open.find((bar) => bar.need === lowest)?.value ?? 100;
  return value < SOFT_ASK_BELOW ? lowest : null;
}

// Whether the pet still lacks affection: it is under the 70 of the soft request, as the
// hour's limit is remembered from there. A petting that raised nothing then is «later»,
// not «enough», even when the ring does not ask yet (30 and up).
function lacksAffection({ bars }: BubbleState): boolean {
  return bars.some((bar) => bar.need === "affection" && bar.value < SOFT_ASK_BELOW);
}

// The kind of item a care action gives: activities when playing, foods otherwise.
function itemKind(action: CareAction): "activity" | "food" {
  return action === "play" ? "activity" : "food";
}

function outcomePhrase(outcome: LastOutcome, state: BubbleState, random: () => number): string {
  if (outcome.action === "tickle") return pick(phrases.tickles, random);
  const { action, result } = outcome;
  if (result.sickness === "healed") return pick(phrases.healed, random);
  // Touched or petted asleep, it grumbles and goes on sleeping.
  if (action === "pet" && result.rejection === "asleep") return pick(phrases.grumble, random);
  if (result.rejection !== null) return pick(phrases.rejections[result.rejection], random);
  // Applied but it raised nothing: the need was already full, and it says so, together with
  // what it thinks of what it was given when that is not neutral, so the taste is not
  // found out in silence.
  if (raisesANeed(action) && !rose(result, RAISES[action])) {
    const { reaction } = result;
    if (reaction === null || reaction.affinity === 0) return pick(phrases.full[action], random);
    return pick(phrases.fullTaste[itemKind(action)][reaction.affinity], random)(texts.care.items[reaction.item_key]);
  }
  // What it was given goes before falling sick: the sick look already shows, and the
  // sick bubble comes once this one is over.
  if (result.reaction !== null) {
    const phrase = pick(phrases.reactions[itemKind(action)][result.reaction.affinity], random);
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

// Nothing urgent: when it is not happy, the first phrase (round 0: on opening Casa and after
// each care) is the soft request for what it lacks most, and at night, with none to make,
// the invitation to go to bed; from there its mood, and sometimes, when it fits, a soft
// request, a suggestion to go to bed or an invitation to try something new among the phrases.
function moodPhrase(mood: Exclude<Mood, "sick">, state: BubbleState, spent: boolean, luck: number): string {
  const soft = softNeed(state, spent);
  if (soft !== null && state.round === 0) return rotated(phrases.soft[soft], 0, luck);
  if (soft === null && state.round === 0 && lateAtNight(state.now)) return rotated(phrases.bedtime, 0, luck);
  const pool = [
    ...phrases.moods[mood],
    ...(soft === null ? [] : phrases.soft[soft]),
    ...(lateAtNight(state.now) ? phrases.bedtime : []),
    ...(somethingUntried(state.pet) ? phrases.tryNew : []),
  ] as const;
  return rotated(pool, state.round, luck);
}

// Whether every need is well enough for a sick pet to feel better asleep.
function feelsBetter(bars: readonly NeedBar[]): boolean {
  return bars.every((bar) => bar.value >= WELL_FROM);
}

// What it says asleep: the time of day's dreams; with malestar, whether it already feels better.
function asleepPhrases(state: BubbleState): readonly [string, ...string[]] {
  if (state.pet.mood !== "sick") return phrases.asleep[dayPart(state.now)];
  return feelsBetter(state.bars) ? phrases.asleepSick.better : phrases.asleepSick.unwell;
}

function statePhrase(state: BubbleState, spent: boolean, luck: number): string {
  const { pet, bars } = state;
  if (pet.asleep) return rotated(asleepPhrases(state), state.round, luck);
  if (pet.mood === "sick") return rotated(phrases.sick[sickHint(bars, spent)], state.round, luck);
  const asked = askedHint(bars, spent);
  if (asked !== null) return rotated(phrases.asks[asked], state.round, luck);
  if (state.firstVisit === true) return inOrder(phrases.intro, state.round);
  return moodPhrase(pet.mood, state, spent, luck);
}

/**
 * The need Casa highlights on its rings (and reads out as «es lo que más pide» when several ask): the one the
 * bubble hints at, so the ring and the words agree, whenever that need asks (is under 30);
 * otherwise the one that asks most, or none.
 */
export function hintedNeed(state: BubbleState, last: LastOutcome | null): Need | null {
  const { pet, bars } = state;
  if (!pet.asleep) {
    const spent = pettingsSpent(last, state.now);
    const hint = pet.mood === "sick" ? sickHint(bars, spent) : askedHint(bars, spent);
    if (hint !== null && hint !== "loved" && bars.some((bar) => bar.need === hint && bar.asks)) return hint;
  }
  return mostUrgent(bars);
}

/**
 * What the pet says (GLOSSARY.md, «Bocadillo»), in order: something neutral while a care
 * action has failed (unless it sleeps), the last outcome (tickles included) for a few
 * seconds (a moment of the streak, read after the care that made it, goes after it),
 * asleep (with its own words when it has malestar), sick with a hint of what it
 * lacks most, the most urgent request under 30 (the bed last but after fun, and no mimos
 * once the hour's pettings are spent), on the first visit an introduction of the house, in
 * order, and its mood, with a soft request first when it is not happy, else at night the
 * invitation to bed, and among its phrases afterwards. `random` picks among the phrases of
 * that situation; at rest, the state's
 * `round` moves it on to another one.
 */
export function chooseBubble(state: BubbleState, last: LastOutcome | null, random: () => number): string {
  if (state.careFailed && !state.pet.asleep) return rotated(phrases.careTrouble, state.round, random());
  const outcome = currentOutcome(last, state.now);
  const saying = currentSaying(state, outcome);
  if (saying !== null) return sayingPhrase(saying, random);
  return outcome !== null
    ? outcomePhrase(outcome, state, random)
    : statePhrase(state, pettingsSpent(last, state.now), random());
}

// What the pet says of a moment of the streak, with its days as the badge writes them.
function sayingPhrase({ kind, days }: StreakSaying, random: () => number): string {
  if (kind === "ended") return pick(phrases.streak.ended, random);
  return pick(phrases.streak[kind], random)(texts.care.streakDays(days));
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
  const saying = currentSaying(state, outcome);
  if (saying !== null) return `streak:${saying.kind}:${String(saying.at)}`;
  if (outcome !== null) return `outcome:${String(outcome.at)}`;
  if (pet.asleep) return pet.mood === "sick" ? `asleep:${feelsBetter(bars) ? "better" : "unwell"}` : "asleep";
  const spent = pettingsSpent(last, state.now);
  if (pet.mood === "sick") return `sick:${sickHint(bars, spent)}`;
  const asked = askedHint(bars, spent);
  if (asked !== null) return `asks:${asked}`;
  // Each phrase of the introduction says something new, so a screen reader hears each one.
  return state.firstVisit === true ? `intro:${String(state.round)}` : `mood:${pet.mood}`;
}

/** What a screen reader was last told about the bubble, and what it was about. */
export interface Spoken {
  situation: string;
  text: string;
}

// The streak's moments the badge already announces from its own status region (today
// counts, the record): telling them from the bubble as well would say each one twice.
const TOLD_BY_THE_BADGE = /^streak:(counted|record):/;

/**
 * What a screen reader is told after `before`: the phrase when it is about something new,
 * what it was told when only the phrase moved on by itself (the rounds), which would be
 * chatter nobody asked for, or when the badge tells it already.
 */
export function spoken(before: Spoken | null, situation: string, text: string): Spoken {
  if (before?.situation === situation) return before;
  return before !== null && TOLD_BY_THE_BADGE.test(situation) ? before : { situation, text };
}

/**
 * What the bubble is keyed by (`bubbleKey`), except that a moment of the streak is one key
 * for as long as the pet says it, however the care it came after runs out meanwhile, so it
 * pops in once, and the chat's sheet does not hide it as it hides the state's.
 */
export function bubbleId(state: BubbleState, last: LastOutcome | null): string {
  const saying = currentSaying(state, currentOutcome(last, state.now));
  return saying === null ? bubbleKey(last, state.now) : `streak:${String(saying.at)}`;
}
