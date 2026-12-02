import { describe, expect, it } from "vitest";

import { ApiError, NetworkError, texts } from "../../shared";
import { tapAfterError } from "./useProposalTaps";

describe("a button whose tap failed", () => {
  it("says which failure it was, as every other screen does", () => {
    expect(tapAfterError(new NetworkError("offline"))).toEqual({ state: "failed", text: texts.errors.offline });
    expect(tapAfterError(new NetworkError("server", true))).toEqual({ state: "failed", text: texts.errors.server });
    expect(tapAfterError(new ApiError(502))).toEqual({ state: "failed", text: texts.errors.server });
  });

  it("says the usual failure for the API's own errors", () => {
    expect(tapAfterError(new ApiError(404, "not_found"))).toEqual({ state: "failed", text: texts.errors.api });
  });

  it("says nothing after an auth failure: the gate takes over", () => {
    expect(tapAfterError(new ApiError(401))).toEqual({ state: "idle" });
  });
});
