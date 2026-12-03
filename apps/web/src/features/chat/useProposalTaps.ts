import { useMemo, useState } from "react";

import { failureText } from "../../shared";
import type { CareAction, CareActionResult } from "../../shared";
import { proposalId, proposalTaps, raisesOf } from "./proposals";
import type { Proposal, Raise, SendCare } from "./proposals";

/**
 * What a button shows after a tap: waiting for the engine, failed (with why, tap again, same
 * key), or answered, applied (with what it raised) or refused. No entry, or idle: not tapped.
 */
export type Tapped =
  | { state: "idle" }
  | { state: "pending" }
  | { state: "failed"; text: string }
  | { state: "answered"; applied: boolean; raises: readonly Raise[] };

const IDLE: Tapped = { state: "idle" };

/**
 * A tap that failed: it says which failure it was, as every other screen does, or nothing
 * after an auth failure, as the gate takes over.
 */
export function tapAfterError(error: unknown): Tapped {
  const text = failureText(error);
  return text === null ? IDLE : { state: "failed", text };
}

/**
 * The taps on one turn's buttons: how each stands, whether a care is in flight (the others
 * wait for its answer, as in Casa) and how to tap one. `onCare` hears each answer the engine
 * gives, for Casa to react to it.
 */
export function useProposalTaps(send: SendCare, onCare: (action: CareAction, result: CareActionResult) => void) {
  const taps = useMemo(() => proposalTaps(send), [send]);
  const [tapped, setTapped] = useState<Readonly<Record<string, Tapped>>>({});
  const mark = (id: string, to: Tapped) => {
    setTapped((now) => ({ ...now, [id]: to }));
  };
  const busy = Object.values(tapped).some((each) => each.state === "pending");

  const tap = (proposal: Proposal) => {
    const flight = taps.tap(proposal);
    // Another tap is in flight, perhaps in this same task, before a render disables the buttons.
    if (flight === undefined) return;
    const id = proposalId(proposal);
    mark(id, { state: "pending" });
    flight.then(
      (result) => {
        onCare(proposal.action, result);
        mark(id, { state: "answered", applied: result.applied, raises: raisesOf(result.deltas) });
      },
      (error: unknown) => {
        mark(id, tapAfterError(error));
      },
    );
  };

  return { tapped, busy, tap };
}
