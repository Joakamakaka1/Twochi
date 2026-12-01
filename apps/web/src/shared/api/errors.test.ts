import { describe, expect, it } from "vitest";

import { ApiError, errorKind, NetworkError, toNetworkError } from "./errors";

const timeout = () => new DOMException("The operation timed out", "TimeoutError");

describe("a request that never got an answer", () => {
  it("is offline when the device has no network, whatever the browser says went wrong", () => {
    const failure = toNetworkError(new TypeError("Failed to fetch"), false);

    expect(failure).toBeInstanceOf(NetworkError);
    expect(failure).toMatchObject({ kind: "offline", timedOut: false });
  });

  it("is the server's when the device is online: down, or too slow", () => {
    expect(toNetworkError(new TypeError("Failed to fetch"), true)).toMatchObject({ kind: "server", timedOut: false });
    expect(toNetworkError(timeout(), true)).toMatchObject({ kind: "server", timedOut: true });
  });

  it("says it timed out only when the device is online: offline, the wait was the network's", () => {
    expect(toNetworkError(timeout(), false)).toMatchObject({ kind: "offline", timedOut: false });
  });

  it("leaves alone what is not the network's: the caller's own abort, a bug", () => {
    const abort = new DOMException("Aborted", "AbortError");
    const bug = new RangeError("nope");

    expect(toNetworkError(abort, true)).toBe(abort);
    expect(toNetworkError(bug, false)).toBe(bug);
  });
});

describe("which kind of error is this", () => {
  it("is offline or the server's as the network failure says", () => {
    expect(errorKind(new NetworkError("offline"))).toBe("offline");
    expect(errorKind(new NetworkError("server"))).toBe("server");
    expect(errorKind(new NetworkError("server", true))).toBe("server");
  });

  it("is the server's when a gateway or a dead upstream answers without a problem", () => {
    for (const status of [500, 502, 503, 504]) expect(errorKind(new ApiError(status))).toBe("server");
  });

  it("is the API's when it answers with a problem, whatever the status", () => {
    expect(errorKind(new ApiError(422, "message_too_long"))).toBe("api");
    expect(errorKind(new ApiError(503, "chat_unavailable"))).toBe("api");
    expect(errorKind(new ApiError(500, "internal_error"))).toBe("api");
    expect(errorKind(new ApiError(404))).toBe("api");
    expect(errorKind(new ApiError(401))).toBe("api");
  });

  it("is the API's for anything else that failed, so the person still gets a text", () => {
    expect(errorKind(new Error("boom"))).toBe("api");
    expect(errorKind(null)).toBe("api");
  });
});
