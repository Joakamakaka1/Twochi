import { describe, expect, it } from "vitest";

import { ApiError, NetworkError } from "../api";
import { failureText } from "./failureText";
import { texts } from "./texts";

describe("what a failure says", () => {
  it("says there is no connection when the device is offline", () => {
    expect(failureText(new NetworkError("offline"))).toBe(texts.errors.offline);
  });

  it("says the server is down or slow when it was unreachable or took too long", () => {
    expect(failureText(new NetworkError("server"))).toBe(texts.errors.server);
    expect(failureText(new NetworkError("server", true))).toBe(texts.errors.server);
  });

  it("says the same for a gateway that answers for a dead server", () => {
    expect(failureText(new ApiError(502))).toBe(texts.errors.server);
  });

  it("says the usual failure for the API's own refusals and anything unknown", () => {
    expect(failureText(new ApiError(500, "chat_unavailable"))).toBe(texts.errors.api);
    expect(failureText(new ApiError(404, "not_found"))).toBe(texts.errors.api);
    expect(failureText(new Error("who knows"))).toBe(texts.errors.api);
  });

  it("says nothing after an auth failure, as the gate takes over, nor without a failure", () => {
    expect(failureText(new ApiError(401))).toBeNull();
    expect(failureText(new ApiError(403, "mfa_required"))).toBeNull();
    expect(failureText(null)).toBeNull();
    expect(failureText(undefined)).toBeNull();
  });

  it("does not take every 403 for an auth failure", () => {
    expect(failureText(new ApiError(403, "forbidden"))).toBe(texts.errors.api);
  });
});
