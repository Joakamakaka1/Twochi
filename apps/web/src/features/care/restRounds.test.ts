import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { restDelayMs, startRestRounds } from "./restRounds";

describe("restDelayMs", () => {
  it("is between 20 and 30 seconds", () => {
    expect(restDelayMs(() => 0)).toBe(20_000);
    expect(restDelayMs(() => 0.5)).toBe(25_000);
    expect(restDelayMs(() => 0.999_999)).toBeLessThan(30_000);
    expect(restDelayMs(() => 0.999_999)).toBeGreaterThan(29_990);
  });
});

describe("startRestRounds", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("calls back once per round, each after its own delay of 20 to 30 seconds", () => {
    const onRound = vi.fn();
    const draws = [0, 0.5, 0.999];
    let next = 0;
    startRestRounds(onRound, () => draws[next++ % draws.length] ?? 0);

    vi.advanceTimersByTime(19_999);
    expect(onRound).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(onRound).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(24_999);
    expect(onRound).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(1);
    expect(onRound).toHaveBeenCalledTimes(2);
    vi.advanceTimersByTime(30_000);
    expect(onRound).toHaveBeenCalledTimes(3);
  });

  it("goes round between four and six times in two minutes", () => {
    const onRound = vi.fn();
    startRestRounds(onRound, Math.random);

    vi.advanceTimersByTime(120_000);

    expect(onRound.mock.calls.length).toBeGreaterThanOrEqual(4);
    expect(onRound.mock.calls.length).toBeLessThanOrEqual(6);
  });

  it("stops calling back once stopped", () => {
    const onRound = vi.fn();
    const stop = startRestRounds(onRound, () => 0);

    vi.advanceTimersByTime(20_000);
    stop();
    vi.advanceTimersByTime(120_000);

    expect(onRound).toHaveBeenCalledTimes(1);
  });
});
