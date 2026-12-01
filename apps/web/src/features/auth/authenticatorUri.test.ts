import { describe, expect, it } from "vitest";

import { authenticatorUri } from "./totp";

describe("authenticatorUri", () => {
  it("passes on the otpauth URI Supabase gives, as it is", () => {
    const uri = "otpauth://totp/Twochi:ana%40example.test?secret=ABCDEF234567&issuer=Twochi";

    expect(authenticatorUri(uri)).toBe(uri);
  });

  it.each(["", "javascript:alert(1)", "https://example.test/otpauth://totp/x", "otpauth://hotp/x?secret=A", " otpauth://totp/x?secret=A"])(
    "offers no link for %j, which is not a TOTP otpauth URI",
    (uri) => {
      expect(authenticatorUri(uri)).toBeNull();
    },
  );
});
