import { describe, expect, it } from "vitest";

import type { Assurance } from "./authPort";
import { isSessionExpired, resolveGate } from "./gate";
import { FakeAuth } from "./testing";

const ALICE = "00000000-0000-4000-8000-00000000a11c";

const SESSION: Assurance = { userId: ALICE, level: "aal1", totpFactorId: null };

describe("isSessionExpired", () => {
  it("is true when the session ended and the person did not end it", () => {
    expect(isSessionExpired(null, true)).toBe(true);
  });

  it("is false for whoever never had a session, or ended it themselves", () => {
    expect(isSessionExpired(null, false)).toBe(false);
  });

  it("is false while there is a session, whatever happened to an earlier one", () => {
    expect(isSessionExpired(SESSION, true)).toBe(false);
  });
});

describe("resolveGate when the session is lost", () => {
  it("tells the sign-in step that the session expired when Auth dropped it", async () => {
    const auth = new FakeAuth();
    const factorId = auth.giveVerifiedTotp(ALICE);
    auth.arrive(ALICE);
    await auth.verifyTotp(factorId, FakeAuth.CODE);

    auth.loseSessionUnnoticed();

    expect(await resolveGate(auth)).toEqual({ step: "sign_in", sessionExpired: true });
  });

  it("does not say it when the person signed out", async () => {
    const auth = new FakeAuth();
    auth.arrive(ALICE);

    await auth.signOut();

    expect(await resolveGate(auth)).toEqual({ step: "sign_in" });
  });

  it("does not say it to whoever opens the app for the first time", async () => {
    expect(await resolveGate(new FakeAuth())).toEqual({ step: "sign_in" });
  });

  it("forgets it once the person signs in again, and says it again only if that session is lost too", async () => {
    const auth = new FakeAuth();
    auth.arrive(ALICE);
    auth.loseSessionUnnoticed();
    auth.arrive(ALICE);
    expect(await resolveGate(auth)).toEqual({ step: "enroll_totp" });

    await auth.signOut();

    expect(await resolveGate(auth)).toEqual({ step: "sign_in" });
  });
});
