import { onlineManager } from "@tanstack/react-query";
import { AuthApiError, AuthRetryableFetchError } from "@supabase/supabase-js";
import { afterEach, describe, expect, it } from "vitest";

import { errorKind, NetworkError } from "../../shared";
import { networkFailure } from "./supabaseAuth";

afterEach(() => {
  onlineManager.setOnline(true);
});

describe("what Supabase Auth's failures say to the screens", () => {
  it("makes a request that did not get through the server's network error while online", () => {
    const failure = networkFailure(new AuthRetryableFetchError("Failed to fetch", 0));

    expect(failure).toBeInstanceOf(NetworkError);
    expect(errorKind(failure)).toBe("server");
  });

  it("makes it the device's network error while offline", () => {
    onlineManager.setOnline(false);

    expect(errorKind(networkFailure(new AuthRetryableFetchError("Failed to fetch", 0)))).toBe("offline");
  });

  it("makes a gateway failure of Auth the server's, as Supabase marks those retryable too", () => {
    expect(errorKind(networkFailure(new AuthRetryableFetchError("Bad gateway", 502)))).toBe("server");
  });

  it("leaves Auth's own answers and bugs as they are", () => {
    const refusal = new AuthApiError("Invalid login", 400, "invalid_credentials");
    const bug = new RangeError("nope");

    expect(networkFailure(refusal)).toBe(refusal);
    expect(networkFailure(bug)).toBe(bug);
  });
});
