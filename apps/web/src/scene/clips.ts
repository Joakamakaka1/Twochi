import type { Animation } from "../shared";

export type { Animation } from "../shared";

// The pet's clips, named as the rigged GLB will name them. The list itself is the
// engine's (the contract's `Animation`): a record of every one of them makes tsc fail
// when the engine adds a clip the scene does not know, or the scene keeps one it dropped.
const CLIPS: Record<Animation, true> = {
  idle: true,
  happy: true,
  sad: true,
  eat: true,
  sleep: true,
  angry: true,
  surprised: true,
};

/** Every clip the scene can play, in the engine's order. */
export const ANIMATIONS = Object.keys(CLIPS) as readonly Animation[];

/** The clip on stage and when play() started it, on performance.now()'s clock. */
export interface Playing {
  animation: Animation;
  startedAt: number;
}
