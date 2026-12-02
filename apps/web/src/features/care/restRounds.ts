/**
 * How long the pet keeps a phrase at rest before it says another, in milliseconds: 20 to 30
 * seconds, and 7 to 9 while it introduces the house (`intro`), so the six phrases can be
 * read whole before the first care ends the introduction.
 */
export function restDelayMs(random: () => number, intro = false): number {
  return intro ? 7000 + random() * 2000 : 20_000 + random() * 10_000;
}

/**
 * Calls `onRound` every 20 to 30 seconds (7 to 9 with `intro`), each after a delay of its
 * own, until stopped: each round is a new phrase for the bubble at rest. Returns how to stop.
 */
export function startRestRounds(onRound: () => void, random: () => number, intro = false): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const wait = () => {
    timer = setTimeout(() => {
      onRound();
      wait();
    }, restDelayMs(random, intro));
  };
  wait();
  return () => {
    clearTimeout(timer);
  };
}
