import type { Animation } from "./clips";

/** Where the placeholder figure is at one instant, relative to standing still on the floor. */
export interface Pose {
  /** Body scale on x, y and z; squash and stretch keeps the volume. */
  scale: readonly [number, number, number];
  /** How high the body is off the floor (a hop). */
  lift: number;
  /** Sideways offset (a tremble). */
  sway: number;
  /** Sideways tilt in radians (a head tilt, lying down). */
  tilt: number;
  /** Forward lean in radians (drooping, leaning to the food). */
  lean: number;
  /** How open the eyes are: 0 closed, 1 open, more is wide open. */
  eyes: number;
}

// What each clip does, before the squash every clip starts with: `height` is the body's
// squash (< 1) or stretch (> 1) on y.
interface Motion {
  height: number;
  lift: number;
  sway: number;
  tilt: number;
  lean: number;
  eyes: number;
}

const TAU = Math.PI * 2;
const STILL: Motion = { height: 1, lift: 0, sway: 0, tilt: 0, lean: 0, eyes: 1 };

// Every clip starts with a quick squash and rebound, so each play() reads as a reaction.
const START_SECONDS = 0.3;
const START_SQUASH = 0.18;

function wave(t: number, period: number): number {
  return Math.sin((TAU * t) / period);
}

function breath(t: number, period: number, depth: number): number {
  return 1 + depth * wave(t, period);
}

// A hop of `height` that lasts `duration`, every `every` seconds from `delay` on.
function hop(t: number, every: number, duration: number, height: number, delay: number): number {
  if (t < delay) return 0;
  const progress = ((t - delay) % every) / duration;
  return progress < 1 ? height * Math.sin(Math.PI * progress) : 0;
}

// Stretched while in the air, as cartoons do.
function hopping(breathing: number, lift: number): Pick<Motion, "height" | "lift"> {
  return { height: breathing * (1 + 0.6 * lift), lift };
}

const MOTIONS: Record<Animation, (t: number) => Motion> = {
  idle: (t) => ({ ...STILL, ...hopping(breath(t, 3, 0.03), hop(t, 4, 0.35, 0.08, 1.5)) }),
  happy: (t) => ({
    ...STILL,
    ...hopping(breath(t, 2, 0.04), hop(t, 1.2, 0.4, 0.22, 0.4)),
    tilt: 0.08 * wave(t, 2.4),
  }),
  sad: (t) => ({ ...STILL, height: 0.95 * breath(t, 4.5, 0.02), lean: 0.25, eyes: 0.6 }),
  sleep: (t) => ({ ...STILL, height: 0.85 * breath(t, 5, 0.05), tilt: 0.5, eyes: 0 }),
  eat: (t) => ({ ...STILL, height: 1 + 0.1 * wave(t, 0.25), lean: 0.2 }),
  angry: (t) => ({ ...STILL, height: 0.92, sway: 0.05 * wave(t, 0.1), lean: -0.05, eyes: 0.7 }),
  surprised: (t) => ({
    ...STILL,
    height: 1 + 0.15 * Math.min(t / 0.4, 1),
    lift: t < 0.45 ? 0.3 * Math.sin((Math.PI * t) / 0.45) : 0,
    eyes: 1.4,
  }),
};

/** The pose of `animation` `elapsed` seconds after it started playing. */
export function proceduralPose(animation: Animation, elapsed: number): Pose {
  const t = Math.max(elapsed, 0);
  const motion = MOTIONS[animation](t);
  const start = t < START_SECONDS ? 1 - START_SQUASH * Math.sin((Math.PI * t) / START_SECONDS) : 1;
  const height = motion.height * start;
  const side = 1 / Math.sqrt(height);
  return {
    scale: [side, height, side],
    lift: motion.lift,
    sway: motion.sway,
    tilt: motion.tilt,
    lean: motion.lean,
    eyes: motion.eyes,
  };
}

// A sick pet shivers; for whoever asks the system for less motion, it only sways a little.
const SHIVER = { amplitude: 0.025, period: 0.1 };
const CALM_SWAY = { amplitude: 0.006, period: 1.5 };

/** The sideways offset a sick pet adds to its pose at `seconds` on a running clock. */
export function sickTremble(seconds: number, reducedMotion: boolean): number {
  const { amplitude, period } = reducedMotion ? CALM_SWAY : SHIVER;
  return amplitude * wave(Math.max(seconds, 0), period);
}

// How long a blink lasts, and the seconds between the start of one and the next.
const BLINK_SECONDS = 0.18;
const BLINK_EVERY = { least: 3, most: 6 };
// A glance to one side: how long it lasts, and the seconds between the start of one and the next.
const GLANCE_SECONDS = { least: 1, most: 2 };
const GLANCE_EVERY = { least: 4, most: 10 };

/** What the eyes do at one instant on top of the pose: the lids and where they look. */
export interface EyeLook {
  /** How much the lids let the eyes open: 1 open, 0 closed in the middle of a blink. */
  lid: number;
  /** Where the eyes look, from -1 (to one side) to 1 (to the other); 0 ahead. */
  gaze: number;
}

/** The eyes of a figure at rest: they blink every few seconds and sometimes glance aside. */
export interface EyeLife {
  /** The eyes `seconds` on a running clock, which only goes forward. Reduced motion keeps the blinks and drops the glances. */
  look: (seconds: number, reducedMotion: boolean) => EyeLook;
}

// A moment that comes `least` to `most` seconds after `from`, or after `now` when `from`
// is already past (a frame that took long, a tab that was hidden).
function after(from: number, now: number, range: { least: number; most: number }, random: () => number): number {
  const next = from + range.least + random() * (range.most - range.least);
  return next > now ? next : now + range.least + random() * (range.most - range.least);
}

/** A figure's eyes: `random` (as Math.random) draws when it blinks and where it looks. */
export function createEyeLife(random: () => number): EyeLife {
  let blinkAt: number | null = null;
  let glance: { at: number; seconds: number; side: 1 | -1 } | null = null;

  const blink = (t: number): number => {
    blinkAt ??= after(t, t, BLINK_EVERY, random);
    if (t < blinkAt) return 1;
    const progress = (t - blinkAt) / BLINK_SECONDS;
    if (progress < 1) return 1 - Math.sin(Math.PI * progress);
    blinkAt = after(blinkAt, t, BLINK_EVERY, random);
    return 1;
  };

  const glanceAside = (t: number): number => {
    const draw = (at: number) => ({
      at,
      seconds: GLANCE_SECONDS.least + random() * (GLANCE_SECONDS.most - GLANCE_SECONDS.least),
      side: random() < 0.5 ? (-1 as const) : (1 as const),
    });
    glance ??= draw(after(t, t, GLANCE_EVERY, random));
    if (t < glance.at) return 0;
    const progress = (t - glance.at) / glance.seconds;
    // Quick to the side, held, quick back.
    if (progress < 1) return glance.side * Math.min(1, 2.5 * Math.sin(Math.PI * progress));
    glance = draw(after(glance.at, t, GLANCE_EVERY, random));
    return 0;
  };

  return {
    look: (seconds, reducedMotion) => {
      const t = Math.max(seconds, 0);
      return { lid: blink(t), gaze: reducedMotion ? 0 : glanceAside(t) };
    },
  };
}

// Where the eyes sit on the face: out from the body's vertical axis by the same distance
// whichever way they look.
const EYE_X = 0.2;
const EYE_Z = 0.53;
const EYE_RADIUS = Math.hypot(EYE_X, EYE_Z);
// How far round the face the eyes slide at full gaze, in radians.
const MAX_GLANCE = 0.45;

/**
 * Where an eye sits on the face looking at `gaze` (-1 to 1; 0 ahead): `side` -1 for the
 * left eye and 1 for the right, `x` sideways and `z` forward of the body's centre.
 */
export function eyePlace(side: -1 | 1, gaze: number): { x: number; z: number } {
  const angle = Math.atan2(side * EYE_X, EYE_Z) + gaze * MAX_GLANCE;
  return { x: EYE_RADIUS * Math.sin(angle), z: EYE_RADIUS * Math.cos(angle) };
}
