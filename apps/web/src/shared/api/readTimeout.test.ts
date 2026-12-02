import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { READ_TIMEOUT_MS, withReadTimeout } from "./readTimeout";
import type { FetchLike } from "./signedFetch";

const read = (method = "GET", signal?: AbortSignal) => new Request("http://localhost/api/homes/me", { method, signal });
const write = () => new Request("http://localhost/api/pets/1/turns", { method: "POST", body: "{}" });
const hangs: FetchLike = () => new Promise<Response>(() => undefined);

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the wait for a read", () => {
  it("is ten seconds: a read is a database query, so a longer wait is a server that is not answering", () => {
    expect(READ_TIMEOUT_MS).toBe(10_000);
  });

  it("ends in a TimeoutError once the time runs out, and not before", async () => {
    let outcome: unknown = "pending";
    const settled = withReadTimeout(hangs, 1000)(read()).catch((error: unknown) => {
      outcome = error;
    });

    await vi.advanceTimersByTimeAsync(999);
    expect(outcome).toBe("pending");
    await vi.advanceTimersByTimeAsync(1);
    await settled;

    expect(outcome).toMatchObject({ name: "TimeoutError" });
  });

  it("aborts the request that is still in flight", async () => {
    let sent: Request | undefined;
    const spy: FetchLike = (request) => {
      sent = request;
      return hangs(request);
    };
    const settled = withReadTimeout(spy, 1000)(read()).catch(() => undefined);

    await vi.advanceTimersByTimeAsync(1000);
    await settled;

    expect(sent?.signal.aborted).toBe(true);
  });

  it("gives an answer that comes in time as it is, and stops the clock", async () => {
    const answer = new Response("{}");

    const received = await withReadTimeout(() => Promise.resolve(answer), 1000)(read());

    expect(received).toBe(answer);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("applies to every kind of read, and fails with the network's own error as it came", async () => {
    const refused = new TypeError("Failed to fetch");

    await expect(withReadTimeout(() => Promise.reject(refused), 1000)(read("HEAD"))).rejects.toBe(refused);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("leaves a write without a wait of its own: it has its own rules", async () => {
    let outcome = "pending";
    void withReadTimeout(hangs, 1000)(write()).then(
      () => (outcome = "answered"),
      () => (outcome = "failed"),
    );

    await vi.advanceTimersByTimeAsync(10 * READ_TIMEOUT_MS);

    expect(outcome).toBe("pending");
  });

  it("still follows an abort of the caller's own", async () => {
    let sent: Request | undefined;
    const spy: FetchLike = (request) => {
      sent = request;
      return hangs(request);
    };
    const caller = new AbortController();
    void withReadTimeout(spy, 1000)(read("GET", caller.signal)).catch(() => undefined);
    await vi.advanceTimersByTimeAsync(10);

    caller.abort();

    expect(sent?.signal.aborted).toBe(true);
  });
});
