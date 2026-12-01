import type { Assurance, AuthPort } from "./authPort";

// Where the person stands on the way in. Only `ready` (aal2) shows the app.
export type Gate =
  // sessionExpired: the person had a session and lost it without signing out.
  | { step: "sign_in"; sessionExpired?: true }
  | { step: "enroll_totp" }
  | { step: "verify_totp"; factorId: string }
  | { step: "ready"; userId: string };

// The person gets the «sesión caducada» notice when the session is gone and they did not
// end it. Whoever signed out, or never signed in, is told nothing.
export function isSessionExpired(assurance: Assurance | null, endedWithoutSignOut: boolean): boolean {
  return assurance === null && endedWithoutSignOut;
}

// The API and RLS enforce aal2 on their own; this only decides which screen to show.
export async function resolveGate(auth: AuthPort): Promise<Gate> {
  const assurance = await auth.assurance();
  if (isSessionExpired(assurance, auth.endedWithoutSignOut())) return { step: "sign_in", sessionExpired: true };
  if (assurance === null) return { step: "sign_in" };
  if (assurance.level === "aal2") return { step: "ready", userId: assurance.userId };
  if (assurance.totpFactorId === null) return { step: "enroll_totp" };
  return { step: "verify_totp", factorId: assurance.totpFactorId };
}
