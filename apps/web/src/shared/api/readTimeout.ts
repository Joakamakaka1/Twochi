import type { FetchLike } from "./signedFetch";

// How long a read may wait for the API. A read is a query on the database, so it answers in
// well under a second, a cold start included; ten seconds without an answer is a server that
// is not answering, and the person is better off told than left on «Cargando…». The chat's
// turn has its own, longer wait (the pet is thinking), and no other write has one.
export const READ_TIMEOUT_MS = 10_000;

function isRead(request: Request): boolean {
  return request.method === "GET" || request.method === "HEAD";
}

/**
 * The fetch, except that a read that gets no answer in `timeoutMs` is aborted and fails with
 * a TimeoutError, which the client tells the front as «the server took too long». A timer of
 * our own rather than AbortSignal.timeout, which Safari before 16.4 lacks. It aborts the
 * request and also rejects by itself: a Request made from another one follows its signal only
 * weakly in Node, so the abort alone cannot be counted on to reach a request in flight.
 */
export function withReadTimeout(baseFetch: FetchLike, timeoutMs: number = READ_TIMEOUT_MS): FetchLike {
  return async (request) => {
    if (!isRead(request)) return baseFetch(request);
    const wait = new AbortController();
    // The caller's own abort is still followed.
    const callerAborted = () => {
      wait.abort(request.signal.reason);
    };
    if (request.signal.aborted) callerAborted();
    request.signal.addEventListener("abort", callerAborted);
    let timer: ReturnType<typeof setTimeout> | undefined;
    const expired = new Promise<never>((_resolve, reject) => {
      timer = setTimeout(() => {
        const timeout = new DOMException("The read got no answer in time", "TimeoutError");
        wait.abort(timeout);
        reject(timeout);
      }, timeoutMs);
    });
    try {
      return await Promise.race([baseFetch(new Request(request, { signal: wait.signal })), expired]);
    } finally {
      clearTimeout(timer);
      request.signal.removeEventListener("abort", callerAborted);
    }
  };
}
