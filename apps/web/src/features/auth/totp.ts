import type { AuthPort } from "./authPort";

// Why a code did not verify; the person can always try again.
export type CodeProblem = "malformed" | "wrong_code";

export const CODE_LENGTH = 6;
const CODE = new RegExp(`^[0-9]{${String(CODE_LENGTH)}}$`);
// What Supabase gives for a TOTP factor: a link that opens the person's authenticator app.
const AUTHENTICATOR_URI = /^otpauth:\/\/totp\//;

// Authenticator apps show the code as "123 456": the space is not part of it.
export function normalizeCode(input: string): string {
  return input.replace(/\s/g, "");
}

// What is not six digits never reaches Auth, so a slip of the finger does not count
// against its rate limit.
export async function submitTotpCode(auth: AuthPort, factorId: string, input: string): Promise<"verified" | CodeProblem> {
  const code = normalizeCode(input);
  if (!CODE.test(code)) return "malformed";
  return auth.verifyTotp(factorId, code);
}

// What «Abrir en la app de autenticación» links to, or null when the URI is not a TOTP one:
// an href never gets anything but the scheme the authenticator apps register.
export function authenticatorUri(uri: string): string | null {
  return AUTHENTICATOR_URI.test(uri) ? uri : null;
}
