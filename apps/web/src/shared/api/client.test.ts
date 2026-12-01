import { onlineManager } from "@tanstack/react-query";
import { afterEach, describe, expect, it } from "vitest";

import { createApi, retryApiRead } from "./client";
import { ApiError, NetworkError } from "./errors";

afterEach(() => {
  onlineManager.setOnline(true);
});

const refuses = (cause: unknown) => createApi(() => Promise.resolve(null), {
  baseUrl: "http://localhost",
  baseFetch: () => Promise.reject(cause),
});

describe("the API client when the network fails", () => {
  it("fails with the server's network error while the device is online", async () => {
    onlineManager.setOnline(true);

    await expect(refuses(new TypeError("Failed to fetch")).GET("/api/homes/me")).rejects.toMatchObject({
      name: "NetworkError",
      kind: "server",
    });
  });

  it("fails with an offline error while the device is offline", async () => {
    onlineManager.setOnline(false);

    await expect(refuses(new TypeError("Failed to fetch")).GET("/api/homes/me")).rejects.toBeInstanceOf(NetworkError);
    await expect(refuses(new TypeError("Failed to fetch")).GET("/api/homes/me")).rejects.toMatchObject({
      kind: "offline",
    });
  });

  it("lets what is not the network's through as it is", async () => {
    const bug = new RangeError("nope");

    await expect(refuses(bug).GET("/api/homes/me")).rejects.toBe(bug);
  });
});

describe("reading again after a failure", () => {
  it("tries again on the server's failures, three times at most", () => {
    expect(retryApiRead(0, new NetworkError("server"))).toBe(true);
    expect(retryApiRead(0, new ApiError(500))).toBe(true);
    expect(retryApiRead(2, new ApiError(500))).toBe(true);
    expect(retryApiRead(3, new ApiError(500))).toBe(false);
  });

  it("does not try again after an auth failure", () => {
    expect(retryApiRead(0, new ApiError(401))).toBe(false);
    expect(retryApiRead(0, new ApiError(403, "mfa_required"))).toBe(false);
  });
});
