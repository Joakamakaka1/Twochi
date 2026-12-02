import { errorKind, isAuthFailure } from "../api";
import { texts } from "./texts";

/**
 * What a failed request says, by the kind of failure (`errorKind`): no connection, the server
 * down or slow, or the API's own error. Nothing after an auth failure, as the gate takes over,
 * nor when there is no failure.
 */
export function failureText(error: unknown): string | null {
  if (error === null || error === undefined || isAuthFailure(error)) return null;
  return texts.errors[errorKind(error)];
}
