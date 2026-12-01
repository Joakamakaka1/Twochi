// What went wrong with a request, as the front tells it apart: the network never carried it
// (offline, or the server unreachable or too slow), or the API answered and refused or failed.

// The API refused or failed. Only the status and the problem's stable `code`: the rest
// of a problem body is never kept or shown.
export class ApiError extends Error {
  readonly status: number;
  readonly code: string | null;

  constructor(status: number, code: string | null = null) {
    super(`The API answered ${String(status)}`);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

const PROBLEM_CODE = /^[a-z_]{1,64}$/;

// From a response the generated client could not read as data: its status and, when the
// body is one of the API's problems (application/problem+json), its `code`.
export function apiError(status: number, body: unknown): ApiError {
  const code = typeof body === "object" && body !== null && "code" in body ? body.code : null;
  return new ApiError(status, typeof code === "string" && PROBLEM_CODE.test(code) ? code : null);
}

// The API did not accept the token: nobody is signed in (401) or this session lacks
// the second factor (403 mfa_required). The gate resolves again on it.
export function isAuthFailure(error: unknown): boolean {
  if (!(error instanceof ApiError)) return false;
  return error.status === 401 || (error.status === 403 && error.code === "mfa_required");
}

type NetworkKind = "offline" | "server";

// The request never got an answer: the device has no network, or the server could not be
// reached or took too long (`timedOut`: the wait itself ran out).
export class NetworkError extends Error {
  readonly kind: NetworkKind;
  readonly timedOut: boolean;

  constructor(kind: NetworkKind, timedOut = false) {
    super(kind === "offline" ? "The device is offline" : timedOut ? "The server took too long" : "The server is unreachable");
    this.name = "NetworkError";
    this.kind = kind;
    this.timedOut = timedOut;
  }
}

function isTimeout(cause: unknown): boolean {
  return cause instanceof DOMException && cause.name === "TimeoutError";
}

/**
 * What fetch threw, as the network's failure: a TypeError is how fetch says it could not
 * reach the server; a TimeoutError, that the wait set for it ran out. With no network it
 * is the device's, otherwise the server's. Anything else (a caller's own abort, a bug)
 * comes back as it is.
 */
export function toNetworkError(cause: unknown, online: boolean): unknown {
  if (!(cause instanceof TypeError) && !isTimeout(cause)) return cause;
  return online ? new NetworkError("server", isTimeout(cause)) : new NetworkError("offline");
}

export type ErrorKind = NetworkKind | "api";

/**
 * Which kind of failure this is, to pick its text: the network's (no connection, or the
 * server down or slow, which includes a gateway answering for a dead server, without a
 * problem body) or the API's own error. Anything unknown is the API's, so there is always
 * a text.
 */
export function errorKind(error: unknown): ErrorKind {
  if (error instanceof NetworkError) return error.kind;
  if (error instanceof ApiError && error.status >= 500 && error.code === null) return "server";
  return "api";
}
