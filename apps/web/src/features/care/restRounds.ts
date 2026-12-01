/** How long the pet keeps a phrase at rest before it says another, in milliseconds. */
export function restDelayMs(random: () => number): number {
  return 20_000 + random() * 10_000;
}

/**
 * Calls `onRound` every 20 to 30 seconds, each after a delay of its own, until stopped:
 * each round is a new phrase for the bubble at rest. Returns how to stop.
 */
export function startRestRounds(onRound: () => void, random: () => number): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const wait = () => {
    timer = setTimeout(() => {
      onRound();
      wait();
    }, restDelayMs(random));
  };
  wait();
  return () => {
    clearTimeout(timer);
  };
}
